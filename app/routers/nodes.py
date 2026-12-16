"""节点注册 / 心跳 / 管理（搬自 runtime_nodes.py 路由）。

- 节点 Agent 调用：``POST /runtime/nodes/register``（join token）、
  ``POST /runtime/nodes/{id}/heartbeat``（节点 token）；
- 管理员调用：``GET /runtime/nodes``、``POST /runtime/nodes/{id}/drain``（admin token）。

批 2 会把 Agent 侧的控制地址指向这里。
"""

from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import RuntimeNode
from ..runtime_nodes import (
    NodeError,
    authenticate,
    heartbeat,
    list_nodes,
    register,
    set_draining,
)
from ..schemas import NodeHeartbeatIn, NodeListOut, NodeOut, NodeRegisterIn, NodeRegisterOut


def _ensure_enabled() -> None:
    if not settings.runtime_enabled:
        raise HTTPException(404, "运行时未启用（RUNTIME_ENABLED=false）")


def _require_join_token(x_runtime_join_token: str | None = Header(default=None)) -> None:
    expected = settings.runtime_join_token
    if not expected:
        raise HTTPException(503, "节点注册未启用：未配置 RUNTIME_JOIN_TOKEN")
    if not x_runtime_join_token or not hmac.compare_digest(x_runtime_join_token, expected):
        raise HTTPException(401, "invalid runtime join token")


def _require_admin_token(x_runtime_admin_token: str | None = Header(default=None)) -> None:
    expected = settings.runtime_admin_token
    if not expected:
        raise HTTPException(503, "节点管理接口未启用：未配置 RUNTIME_ADMIN_TOKEN")
    if not x_runtime_admin_token or not hmac.compare_digest(x_runtime_admin_token, expected):
        raise HTTPException(401, "invalid runtime admin token")


def _node_token(x_runtime_agent_token: str | None = Header(default=None)) -> str:
    if not x_runtime_agent_token:
        raise HTTPException(401, "missing node token")
    return x_runtime_agent_token


router = APIRouter(prefix="/runtime/nodes", tags=["nodes"], dependencies=[Depends(_ensure_enabled)])


@router.post("/register", response_model=NodeRegisterOut, status_code=201)
def register_node(
    body: NodeRegisterIn,
    db: Session = Depends(get_db),
    _: None = Depends(_require_join_token),
):
    try:
        node, token = register(
            db,
            name=body.name,
            endpoint=body.endpoint,
            labels=body.labels,
            cpu_total=body.cpu_total,
            memory_mb_total=body.memory_mb_total,
            disk_gb_total=body.disk_gb_total,
        )
    except NodeError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return NodeRegisterOut(id=node.id, token=token)


@router.post("/{node_id}/heartbeat", response_model=NodeOut)
def node_heartbeat(
    node_id: uuid.UUID,
    body: NodeHeartbeatIn,
    db: Session = Depends(get_db),
    node_token: str = Depends(_node_token),
):
    try:
        node = authenticate(db, node_id, node_token)
        node = heartbeat(
            db,
            node,
            cpu_total=body.cpu_total,
            memory_mb_total=body.memory_mb_total,
            disk_gb_total=body.disk_gb_total,
            labels=body.labels,
        )
    except NodeError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return NodeOut.model_validate(node)


@router.get("", response_model=NodeListOut)
def get_nodes(
    db: Session = Depends(get_db),
    _: None = Depends(_require_admin_token),
):
    nodes = list_nodes(db)
    return NodeListOut(items=[NodeOut.model_validate(node) for node in nodes], total=len(nodes))


@router.post("/{node_id}/drain", response_model=NodeOut)
def drain_node(
    node_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: None = Depends(_require_admin_token),
):
    node = db.get(RuntimeNode, node_id)
    if node is None:
        raise HTTPException(404, "节点不存在")
    node = set_draining(db, node)
    return NodeOut.model_validate(node)
