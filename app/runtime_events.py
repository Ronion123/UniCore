from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import InstanceEvent

# 服务身份：匿名开发态、后台维护/调度、机器 Agent 的动作保持 "local"。
SERVICE_ACTOR = "local"


def record_event(
    db: Session,
    instance_id: uuid.UUID,
    event: str,
    detail: dict[str, Any] | None = None,
    *,
    actor: str = SERVICE_ACTOR,
) -> InstanceEvent:
    """Add an event; caller owns the transaction (commit/rollback).

    detail 只放排障元数据：禁止写入 access token、含 token 的 URL、密码、
    对象存储密钥等敏感值（事件对管理身份可见）。
    """
    normalized = str(actor).strip() if actor is not None else ""
    row = InstanceEvent(
        instance_id=instance_id,
        event=event[:40],
        actor=(normalized or SERVICE_ACTOR)[:100],
        detail=detail or {},
    )
    db.add(row)
    return row
