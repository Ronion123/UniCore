"""控制面 → 节点 Agent 的 HTTP 客户端。

批 1 只保留控制面需要的接口（状态 / 镜像检查 / 幂等创建 / 列表 / 停机 / 删除）；
文件、桌面等接口在批 2 随 Agent 一起补齐。

注意：Agent 侧的容器标识就是 UniCore 的 ``instance.id``。批 1 仍沿用 Agent 现有路径
``/v1/sessions/{instance_id}``；批 2 适配 Agent 时再统一改名为 ``/v1/instances``。
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .config import settings


class RuntimeAgentError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _headers(token: str | None = None) -> dict[str, str]:
    return {"X-Runtime-Agent-Token": token or settings.runtime_agent_token}


def _base(endpoint: str | None = None) -> str:
    return (endpoint or settings.runtime_agent_url).rstrip("/")


def _url(path: str, endpoint: str | None = None) -> str:
    return f"{_base(endpoint)}{path}"


def _raise(response: httpx.Response) -> None:
    if response.is_success:
        return
    # Streaming responses are not read until iterated; materialize the error
    # body before reading .text so a 404 from the Agent is reported as 404
    # instead of an unhandled httpx.ResponseNotRead 500.
    if not getattr(response, "is_closed", False):
        try:
            response.read()
        except Exception:  # noqa: BLE001
            pass
    detail: Any = response.text[:500]
    try:
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
            detail = payload["detail"]
    except Exception:  # noqa: BLE001
        pass
    status_code = response.status_code if 400 <= response.status_code < 500 else 502
    raise RuntimeAgentError(f"Runtime Agent 返回 {response.status_code}: {detail}", status_code=status_code)


def agent_status() -> dict[str, Any]:
    try:
        response = httpx.get(_url("/v1/status"), headers=_headers(), timeout=10)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def check_image(image_ref: str) -> dict[str, Any]:
    """检查 Agent 所在节点是否已加载指定镜像。"""
    try:
        response = httpx.get(
            _url("/v1/images/check"),
            headers=_headers(),
            params={"ref": image_ref},
            timeout=15,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def upsert_session(
    metadata: dict[str, Any],
    *,
    endpoint: str | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """幂等创建：PUT /v1/sessions/{instance_id}（实例 ID 作为 Agent 侧容器标识）。

    调度重试、API 超时重发、并发分发都走这里；Agent 侧已存在容器时直接复用。
    """
    instance_id = str(metadata.get("session_id") or "")
    if not instance_id:
        raise RuntimeAgentError("metadata.session_id 缺失", status_code=422)
    try:
        response = httpx.put(
            _url(f"/v1/sessions/{instance_id}", endpoint),
            headers=_headers(token),
            data={"metadata": json.dumps(metadata, ensure_ascii=False)},
            timeout=180,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def resources(endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(_url("/v1/resources", endpoint), headers=_headers(), timeout=30)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def list_sessions(*, endpoint: str | None = None) -> list[dict[str, Any]]:
    try:
        response = httpx.get(_url("/v1/sessions", endpoint), headers=_headers(), timeout=15)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    payload = response.json()
    items = payload.get("items") if isinstance(payload, dict) else None
    return items if isinstance(items, list) else []


def get_session(session_id: str, *, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(_url(f"/v1/sessions/{session_id}", endpoint), headers=_headers(), timeout=15)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def stop_session(session_id: str, *, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.post(_url(f"/v1/sessions/{session_id}/stop", endpoint), headers=_headers(), timeout=30)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def delete_session(
    session_id: str, *, endpoint: str | None = None, purge_workspace: bool = True
) -> None:
    try:
        response = httpx.delete(
            _url(f"/v1/sessions/{session_id}", endpoint),
            headers=_headers(),
            params={"purge_workspace": "true" if purge_workspace else "false"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    if response.status_code == 404:
        return
    _raise(response)
