"""控制面 → 节点 Agent 的 HTTP 客户端。

命名与 UniCore 模型对齐：Agent 侧的容器标识就是 ``instance.id``，路径统一为
``/v1/instances/{instance_id}``（批 2 起）。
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


def check_image(image_ref: str, *, endpoint: str | None = None) -> dict[str, Any]:
    """检查 Agent 所在节点是否已加载指定镜像。"""
    try:
        response = httpx.get(
            _url("/v1/images/check", endpoint),
            headers=_headers(),
            params={"ref": image_ref},
            timeout=15,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def pull_image(image_ref: str, *, ticket=None, task_id=None, endpoint: str | None = None) -> dict[str, Any]:
    """让节点按 ref（可含 digest）拉取镜像（幂等；已在本地则返回 pulled=false）。"""
    try:
        response = httpx.post(
            _url("/v1/images/pull", endpoint),
            headers={**_headers(), **({"X-Image-Grant": ticket} if ticket else {})},
            params={"ref": image_ref, "task_id": str(task_id or "")},
            timeout=settings.registry_pull_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def upsert_instance(
    metadata: dict[str, Any],
    *,
    endpoint: str | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    """幂等创建实例容器：``PUT /v1/instances/{instance_id}``。

    调度重试、API 超时重发、并发分发都走这里；Agent 侧已存在容器时直接复用。
    """
    instance_id = str(metadata.get("instance_id") or "")
    if not instance_id:
        raise RuntimeAgentError("metadata.instance_id 缺失", status_code=422)
    try:
        response = httpx.put(
            _url(f"/v1/instances/{instance_id}", endpoint),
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


def list_instances(*, endpoint: str | None = None) -> list[dict[str, Any]]:
    try:
        response = httpx.get(_url("/v1/instances", endpoint), headers=_headers(), timeout=15)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    payload = response.json()
    items = payload.get("items") if isinstance(payload, dict) else None
    return items if isinstance(items, list) else []


def get_instance(instance_id: str, *, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(_url(f"/v1/instances/{instance_id}", endpoint), headers=_headers(), timeout=15)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def start_instance(instance_id: str, *, ticket=None, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.post(
            _url(f"/v1/instances/{instance_id}/start", endpoint), headers={**_headers(), **({"X-Image-Grant": ticket} if ticket else {})}, timeout=120
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def stop_instance(instance_id: str, *, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.post(
            _url(f"/v1/instances/{instance_id}/stop", endpoint), headers=_headers(), timeout=30
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def restart_instance(instance_id: str, *, ticket=None, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.post(
            _url(f"/v1/instances/{instance_id}/restart", endpoint), headers={**_headers(), **({"X-Image-Grant": ticket} if ticket else {})}, timeout=120
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def delete_instance(
    instance_id: str, *, endpoint: str | None = None, purge_workspace: bool = False
) -> None:
    try:
        response = httpx.delete(
            _url(f"/v1/instances/{instance_id}", endpoint),
            headers=_headers(),
            params={"purge_workspace": "true" if purge_workspace else "false"},
            timeout=30,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    if response.status_code == 404:
        return
    _raise(response)


def read_logs(instance_id: str, *, tail: int = 200, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(
            _url(f"/v1/instances/{instance_id}/logs", endpoint),
            headers=_headers(),
            params={"tail": tail},
            timeout=20,
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def diagnostics(instance_id: str, *, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.get(
            _url(f"/v1/instances/{instance_id}/diagnostics", endpoint), headers=_headers(), timeout=30
        )
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


# ---------------------------------------------------------------------------
# 工作区文件（转发到 Agent 的 9 个文件 API）
# ---------------------------------------------------------------------------


def list_files(instance_id: str, *, path: str = "", endpoint: str | None = None) -> dict[str, Any]:
    response = httpx.get(
        _url(f"/v1/instances/{instance_id}/files", endpoint),
        headers=_headers(),
        params={"path": path},
        timeout=20,
    )
    _raise(response)
    return response.json()


def download_file(instance_id: str, *, path: str, endpoint: str | None = None) -> httpx.Response:
    response = httpx.get(
        _url(f"/v1/instances/{instance_id}/files/download", endpoint),
        headers=_headers(),
        params={"path": path},
        timeout=60,
    )
    _raise(response)
    return response


def upload_file(
    instance_id: str,
    *,
    dir_path: str,
    filename: str,
    data: bytes,
    overwrite: bool = False,
    endpoint: str | None = None,
) -> dict[str, Any]:
    response = httpx.post(
        _url(f"/v1/instances/{instance_id}/files/upload", endpoint),
        headers=_headers(),
        files={"file": (filename, data, "application/octet-stream")},
        data={"dir_path": dir_path, "overwrite": "true" if overwrite else "false"},
        timeout=120,
    )
    _raise(response)
    return response.json()


def assemble_upload(instance_id: str, *, dir_path: str, upload_id: str, filename: str,
                    count: int, size: int, endpoint: str | None = None) -> dict[str, Any]:
    try:
        response = httpx.post(_url(f"/v1/instances/{instance_id}/files/assemble", endpoint),
                              headers=_headers(), data={"dir_path": dir_path, "upload_id": upload_id,
                              "filename": filename, "count": str(count), "size": str(size)}, timeout=600)
    except httpx.HTTPError as exc:
        raise RuntimeAgentError(f"Runtime Agent 不可达：{exc}", status_code=503) from exc
    _raise(response)
    return response.json()


def read_file_content(instance_id: str, *, path: str, endpoint: str | None = None) -> dict[str, Any]:
    response = httpx.get(
        _url(f"/v1/instances/{instance_id}/files/content", endpoint),
        headers=_headers(),
        params={"path": path},
        timeout=20,
    )
    _raise(response)
    return response.json()


def write_file_content(
    instance_id: str,
    *,
    path: str,
    content: str,
    expected_sha256: str | None = None,
    endpoint: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"path": path, "content": content}
    if expected_sha256:
        body["expected_sha256"] = expected_sha256
    response = httpx.put(
        _url(f"/v1/instances/{instance_id}/files/content", endpoint),
        headers=_headers(),
        json=body,
        timeout=30,
    )
    _raise(response)
    return response.json()


def make_directory(instance_id: str, *, path: str, endpoint: str | None = None) -> dict[str, Any]:
    response = httpx.post(
        _url(f"/v1/instances/{instance_id}/files/mkdir", endpoint),
        headers=_headers(),
        json={"path": path},
        timeout=20,
    )
    _raise(response)
    return response.json()


def create_file(instance_id: str, *, path: str, content: str = "", endpoint: str | None = None) -> dict[str, Any]:
    response = httpx.post(
        _url(f"/v1/instances/{instance_id}/files/new", endpoint),
        headers=_headers(),
        json={"path": path, "content": content},
        timeout=20,
    )
    _raise(response)
    return response.json()


def rename_path(
    instance_id: str, *, path: str, new_name: str, endpoint: str | None = None
) -> dict[str, Any]:
    response = httpx.post(
        _url(f"/v1/instances/{instance_id}/files/rename", endpoint),
        headers=_headers(),
        json={"path": path, "new_name": new_name},
        timeout=20,
    )
    _raise(response)
    return response.json()


def delete_path(
    instance_id: str, *, path: str = "", recursive: bool = False, endpoint: str | None = None
) -> None:
    response = httpx.delete(
        _url(f"/v1/instances/{instance_id}/files", endpoint),
        headers=_headers(),
        params={"path": path, "recursive": "true" if recursive else "false"},
        timeout=30,
    )
    if response.status_code == 404:
        return
    _raise(response)
