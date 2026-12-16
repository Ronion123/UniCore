from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .models import RuntimeNode

ONLINE = "online"
OFFLINE = "offline"
DRAINING = "draining"


class NodeError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 500) -> None:
        super().__init__(message)
        self.status_code = status_code


def new_node_token() -> str:
    return secrets.token_urlsafe(32)


def hash_node_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_node_token(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_node_token(token), token_hash)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def register(
    db: Session,
    *,
    name: str,
    endpoint: str,
    labels: dict,
    cpu_total: int,
    memory_mb_total: int,
    disk_gb_total: int,
) -> tuple[RuntimeNode, str]:
    """注册节点并一次性返回明文 token（DB 只存 hash）。"""
    existing = db.scalar(select(RuntimeNode).where(RuntimeNode.name == name))
    if existing is not None:
        raise NodeError(f"节点名已存在：{name}", status_code=409)
    token = new_node_token()
    node = RuntimeNode(
        name=name,
        endpoint=endpoint.rstrip("/"),
        token_hash=hash_node_token(token),
        labels=labels or {},
        cpu_total=cpu_total,
        memory_mb_total=memory_mb_total,
        disk_gb_total=disk_gb_total,
        cpu_allocated=0,
        memory_mb_allocated=0,
        status=ONLINE,
        last_heartbeat_at=_now(),
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    return node, token


def authenticate(db: Session, node_id: uuid.UUID, token: str) -> RuntimeNode:
    node = db.get(RuntimeNode, node_id)
    if node is None:
        raise NodeError("节点不存在", status_code=404)
    if not token or not verify_node_token(token, node.token_hash):
        raise NodeError("节点令牌无效", status_code=401)
    return node


def heartbeat(
    db: Session,
    node: RuntimeNode,
    *,
    cpu_total: int,
    memory_mb_total: int,
    disk_gb_total: int,
    labels: dict | None = None,
) -> RuntimeNode:
    """上报实际容量。分配账由控制面维护，心跳不覆盖。"""
    node.cpu_total = max(1, cpu_total)
    node.memory_mb_total = max(1024, memory_mb_total)
    node.disk_gb_total = max(0, disk_gb_total)
    if labels is not None:
        node.labels = labels
    node.last_heartbeat_at = _now()
    node.last_error = None
    if node.status == OFFLINE:
        node.status = ONLINE
    db.commit()
    db.refresh(node)
    return node


def mark_offline(db: Session, node: RuntimeNode, error: str) -> None:
    node.status = OFFLINE
    node.last_error = error[:2000]
    db.commit()


def set_draining(db: Session, node: RuntimeNode) -> RuntimeNode:
    node.status = DRAINING
    db.commit()
    db.refresh(node)
    return node


def allocate(db: Session, node_id: uuid.UUID, cpu: int, memory_mb: int) -> bool:
    """原子扣减分配账；返回 False 表示该节点放不下（并发安全）。"""
    result = db.execute(
        update(RuntimeNode)
        .where(
            RuntimeNode.id == node_id,
            RuntimeNode.status == ONLINE,
            RuntimeNode.cpu_total - RuntimeNode.cpu_allocated >= cpu,
            RuntimeNode.memory_mb_total - RuntimeNode.memory_mb_allocated >= memory_mb,
        )
        .values(
            cpu_allocated=RuntimeNode.cpu_allocated + cpu,
            memory_mb_allocated=RuntimeNode.memory_mb_allocated + memory_mb,
        )
        .returning(RuntimeNode.id)
    )
    return result.scalar_one_or_none() is not None


def release(db: Session, node_id: uuid.UUID | None, cpu: int, memory_mb: int) -> None:
    """归还分配账；用 greatest(0, ...) 防止重复释放把账做成负数。"""
    if node_id is None:
        return
    db.execute(
        update(RuntimeNode)
        .where(RuntimeNode.id == node_id)
        .values(
            cpu_allocated=func.greatest(0, RuntimeNode.cpu_allocated - max(0, cpu)),
            memory_mb_allocated=func.greatest(0, RuntimeNode.memory_mb_allocated - max(0, memory_mb)),
        )
    )


def list_nodes(db: Session) -> list[RuntimeNode]:
    return list(db.scalars(select(RuntimeNode).order_by(RuntimeNode.name.asc())).all())


def capacity(db: Session) -> dict[str, int]:
    nodes = list(db.scalars(select(RuntimeNode).where(RuntimeNode.status == ONLINE)).all())
    total_cpu = sum(node.cpu_total for node in nodes)
    total_memory = sum(node.memory_mb_total for node in nodes)
    allocated_cpu = sum(node.cpu_allocated for node in nodes)
    allocated_memory = sum(node.memory_mb_allocated for node in nodes)
    return {
        "online_nodes": len(nodes),
        "total_cpu": total_cpu,
        "free_cpu": max(0, total_cpu - allocated_cpu),
        "total_memory_mb": total_memory,
        "free_memory_mb": max(0, total_memory - allocated_memory),
    }
