"""管理控制台用的聚合接口（批 3 配套，登录暂缓 → 仍用共享 admin token）。

只做读聚合，降低前端多次请求的复杂度：
- ``GET /runtime/overview``   总览指标 + 队列 + 最近事件
- ``GET /runtime/instances``  扁平实例列表（带会话/模板/节点/工作区）
- ``GET /runtime/nodes``      节点列表（与节点侧同一模型，用 admin token）
- ``GET /runtime/events``     最近实例事件（审计页）
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..config import settings
from ..db import get_db
from ..models import (
    Image,
    Instance,
    InstanceEvent,
    Platform,
    ResourceProfile,
    RuntimeNode,
    Session as SessionRow,
    Template,
    Workspace,
)
from ..schemas import NodeListOut, NodeOut

router = APIRouter(prefix="/runtime", tags=["console"], dependencies=[Depends(require_admin)])

INSTANCE_ACTIVE = ("queued", "scheduling", "preparing_image", "creating", "starting", "running", "stopping")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


@router.get("/overview")
def get_overview(db: Session = Depends(get_db)):
    node_rows = db.execute(
        select(RuntimeNode.status, func.count()).group_by(RuntimeNode.status)
    ).all()
    node_counts = {str(status): int(count) for status, count in node_rows}
    inst_rows = db.execute(
        select(Instance.status, func.count())
        .where(Instance.deleted_at.is_(None))
        .group_by(Instance.status)
    ).all()
    inst_counts = {str(status): int(count) for status, count in inst_rows}
    session_rows = db.execute(
        select(SessionRow.status, func.count())
        .where(SessionRow.deleted_at.is_(None))
        .group_by(SessionRow.status)
    ).all()
    session_counts = {str(status): int(count) for status, count in session_rows}

    templates_total = int(db.scalar(select(func.count()).select_from(Template).where(Template.deleted_at.is_(None))) or 0)
    images_total = int(db.scalar(select(func.count()).select_from(Image).where(Image.deleted_at.is_(None))) or 0)
    profiles_total = int(
        db.scalar(select(func.count()).select_from(ResourceProfile).where(ResourceProfile.deleted_at.is_(None))) or 0
    )
    platform_rows = db.execute(select(Platform.status, func.count()).group_by(Platform.status)).all()
    platform_counts = {str(status): int(count) for status, count in platform_rows}

    queue_rows = db.execute(
        select(Instance, SessionRow.session_no)
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .where(
            Instance.deleted_at.is_(None),
            Instance.status.in_(("queued", "scheduling", "preparing_image", "creating", "starting")),
        )
        .order_by(Instance.created_at.asc())
        .limit(8)
    ).all()
    queue = [
        {
            "instance_no": inst.instance_no,
            "name": inst.name,
            "status": inst.status,
            "session_no": session_no,
            "queued_at": _iso(inst.queued_at or inst.created_at),
        }
        for inst, session_no in queue_rows
    ]

    event_rows = db.execute(
        select(InstanceEvent, Instance, SessionRow)
        .join(Instance, InstanceEvent.instance_id == Instance.id)
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .order_by(InstanceEvent.created_at.desc())
        .limit(12)
    ).all()
    events = [
        {
            "created_at": _iso(ev.created_at),
            "event": ev.event,
            "actor": ev.actor,
            "detail": ev.detail or {},
            "instance_no": inst.instance_no,
            "session_no": session.session_no,
        }
        for ev, inst, session in event_rows
    ]

    return {
        "agent_base": settings.console_agent_base,
        "multi_node": settings.runtime_multi_node,
        "nodes": {"total": sum(node_counts.values()), "online": node_counts.get("online", 0)},
        "instances": {
            "total": sum(inst_counts.values()),
            "running": inst_counts.get("running", 0),
            "stopped": inst_counts.get("stopped", 0),
            "failed": inst_counts.get("failed", 0),
            "creating": sum(inst_counts.get(k, 0) for k in ("scheduling", "preparing_image", "creating", "starting")),
            "queued": inst_counts.get("queued", 0),
            "by_status": inst_counts,
        },
        "sessions": {
            "total": sum(session_counts.values()),
            "active": session_counts.get("active", 0),
            "pending": session_counts.get("pending", 0),
            "closed": session_counts.get("closed", 0),
        },
        "templates": {"total": templates_total},
        "images": {"total": images_total},
        "profiles": {"total": profiles_total},
        "platforms": {"total": sum(platform_counts.values()), "active": platform_counts.get("active", 0)},
        "queue": queue,
        "events": events,
    }


@router.get("/instances")
def list_instances(
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Instance, SessionRow, RuntimeNode, Workspace)
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .outerjoin(RuntimeNode, Instance.node_id == RuntimeNode.id)
        .outerjoin(Workspace, Instance.workspace_id == Workspace.id)
        .where(Instance.deleted_at.is_(None))
        .order_by(Instance.created_at.desc())
    )
    if status == "active":
        stmt = stmt.where(Instance.status.in_(INSTANCE_ACTIVE))
    elif status:
        stmt = stmt.where(Instance.status == status)
    rows = db.execute(stmt.limit(300)).all()
    items = [
        {
            "instance_no": inst.instance_no,
            "name": inst.name,
            "status": inst.status,
            "runtime_type": inst.runtime_type,
            "runtime_class": inst.runtime_class,
            "access_mode": getattr(inst, "access_mode", "vnc") or "vnc",
            "access_port": getattr(inst, "access_port", None),
            "access_path": getattr(inst, "access_path", None),
            "cpu": inst.cpu,
            "memory_mb": inst.memory_mb,
            "image_ref": inst.image_ref,
            "session_no": session.session_no,
            "external_user_id": session.external_user_id,
            "template_code": session.template_code,
            "platform_id": str(session.platform_id) if session.platform_id else None,
            "node_id": str(inst.node_id) if inst.node_id else None,
            "node_name": node.name if node is not None else None,
            "workspace_no": ws.workspace_no if ws is not None else None,
            "created_at": _iso(inst.created_at),
            "started_at": _iso(inst.started_at),
            "expires_at": _iso(inst.expires_at),
            "last_error": inst.last_error,
        }
        for inst, session, node, ws in rows
    ]
    return {"items": items, "total": len(items)}


@router.get("/nodes", response_model=NodeListOut)
def list_nodes_admin(db: Session = Depends(get_db)):
    nodes = list(db.scalars(select(RuntimeNode).order_by(RuntimeNode.name.asc())).all())
    return NodeListOut(items=[NodeOut.model_validate(node) for node in nodes], total=len(nodes))


@router.get("/events")
def list_events(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    rows = db.execute(
        select(InstanceEvent, Instance, SessionRow)
        .join(Instance, InstanceEvent.instance_id == Instance.id)
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .order_by(InstanceEvent.created_at.desc())
        .limit(limit)
    ).all()
    items = []
    for ev, inst, session in rows:
        items.append(
            {
                "created_at": _iso(ev.created_at),
                "event": ev.event,
                "actor": ev.actor,
                "detail": ev.detail or {},
                "instance_no": inst.instance_no,
                "session_no": session.session_no,
                "external_user_id": session.external_user_id,
            }
        )
    return {"items": items, "total": len(items)}
