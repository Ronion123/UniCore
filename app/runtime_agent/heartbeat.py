from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import httpx

from ..config import settings

logger = logging.getLogger("runtime_agent.heartbeat")


def credentials_path() -> Path:
    return Path(settings.runtime_data_dir).expanduser() / "node.json"


def load_credentials(path: Path | None = None) -> dict[str, Any] | None:
    target = path or credentials_path()
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not payload.get("node_id") or not payload.get("token"):
        return None
    return payload


def save_credentials(payload: dict[str, Any], path: Path | None = None) -> None:
    target = path or credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    try:
        target.chmod(0o600)
    except OSError:
        pass


def parse_labels(raw: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        logger.warning("RUNTIME_NODE_LABELS 不是合法 JSON，按空标签处理")
        return {}
    return value if isinstance(value, dict) else {}


def _capacity() -> dict[str, int]:
    """轻量采集：docker info + 数据盘，不遍历容器 stats。"""
    from .service import get_service

    service = get_service()
    info = service.client.info()
    cpu_total = max(1, int(info.get("NCPU") or 1))
    memory_mb_total = max(1024, int(info.get("MemTotal") or 0) // (1024 * 1024))
    try:
        disk_total = shutil.disk_usage(settings.runtime_data_dir).total
    except OSError:
        disk_total = 0
    return {
        "cpu_total": cpu_total,
        "memory_mb_total": memory_mb_total,
        "disk_gb_total": int(disk_total // (1024**3)),
    }


async def _post(client: httpx.AsyncClient, url: str, *, headers: dict[str, str], body: dict) -> dict:
    response = await client.post(url, headers=headers, json=body)
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


async def heartbeat_loop() -> None:
    """向控制面注册本节点并周期性上报容量。

    未配置 `RUNTIME_CONTROL_URL` / `RUNTIME_JOIN_TOKEN` / `RUNTIME_NODE_ENDPOINT`
    时直接返回：单机默认 Agent 不注册节点，行为与现在一致。
    """
    base = settings.runtime_control_url.rstrip("/")
    endpoint = settings.runtime_node_endpoint.strip()
    if not base or not settings.runtime_join_token or not endpoint:
        logger.info("未配置节点注册参数，跳过心跳（单机默认 Agent 模式）")
        return

    headers_join = {"X-Runtime-Join-Token": settings.runtime_join_token}
    creds = load_credentials()
    async with httpx.AsyncClient(timeout=15) as client:
        while creds is None:
            try:
                body = {
                    "name": settings.runtime_node_name or "node",
                    "endpoint": endpoint,
                    "labels": parse_labels(settings.runtime_node_labels),
                    **_capacity(),
                }
                data = await _post(client, f"{base}/runtime/nodes/register", headers=headers_join, body=body)
                creds = {"node_id": str(data["id"]), "token": str(data["token"])}
                save_credentials(creds)
                logger.info("节点已注册：%s (%s)", body["name"], creds["node_id"])
            except Exception:  # noqa: BLE001
                logger.exception("节点注册失败，5s 后重试（检查 JOIN_TOKEN / 节点名是否重复）")
                await asyncio.sleep(5)

        headers = {"X-Runtime-Agent-Token": creds["token"]}
        while True:
            try:
                await _post(
                    client,
                    f"{base}/runtime/nodes/{creds['node_id']}/heartbeat",
                    headers=headers,
                    body={**_capacity(), "labels": parse_labels(settings.runtime_node_labels)},
                )
            except Exception:  # noqa: BLE001
                logger.warning("节点心跳失败，等待下一次重试", exc_info=True)
            await asyncio.sleep(max(2, settings.runtime_node_heartbeat_seconds))
