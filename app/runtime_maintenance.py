"""Runtime 维护循环（批 1）：TTL 回收、节点看门狗、按节点对账。

搬自 embodied-sim-platform 的 runtime_maintenance，对齐 ``instance`` 模型；
场景包 / 工作区空闲回收（batch 2）暂不在批 1 范围内。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select

from .config import settings
from .db import SessionLocal
from .models import Instance, RuntimeNode, Session as SessionRow
from .runtime_agent_client import (
    RuntimeAgentError,
    delete_instance as agent_delete_instance,
    list_instances as agent_list_instances,
)
from .runtime_events import record_event
from .runtime_leader import LeaderLock
from .runtime_nodes import release as release_node
from .runtime_webhooks import enqueue_for_session

logger = logging.getLogger("unicore.maintenance")

ACTIVE_STATUSES = ("queued", "scheduling", "preparing_image", "creating", "starting", "running", "stopping")


def _instance_endpoint(db, instance) -> str | None:
    """多节点时按 instance.node_id 找 Agent；单机/遗留实例用默认地址。"""
    node_id = getattr(instance, "node_id", None)
    if not settings.runtime_multi_node or node_id is None:
        return None
    node = db.get(RuntimeNode, node_id)
    return node.endpoint if node is not None else None


def _release_allocation(db, instance) -> None:
    node_id = getattr(instance, "node_id", None)
    if node_id is None:
        return
    release_node(
        db,
        node_id,
        int(getattr(instance, "cpu_request", None) or instance.cpu),
        int(getattr(instance, "memory_mb_request", None) or instance.memory_mb),
    )
    instance.node_id = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _maybe_close_session(db, instance, status: str) -> None:
    """实例进入终态后，若会话下已无活跃实例，则同步会话状态。

    对测试用的 fake db（无 ``get``）保持无操作。
    """
    getter = getattr(db, "get", None)
    if getter is None:
        return
    try:
        session = getter(SessionRow, getattr(instance, "session_id", None))
    except Exception:  # noqa: BLE001
        return
    if session is None or getattr(session, "status", None) in ("closed", "expired", "failed"):
        return
    try:
        remaining = int(
            db.scalar(
                select(func.count())
                .select_from(Instance)
                .where(
                    Instance.session_id == session.id,
                    Instance.id != instance.id,
                    Instance.deleted_at.is_(None),
                    Instance.status.in_(ACTIVE_STATUSES),
                )
            )
            or 0
        )
    except Exception:  # noqa: BLE001
        return
    if remaining:
        return
    now = _now()
    session.status = status if status in ("expired", "failed") else session.status
    session.closed_at = now
    session.closed_reason = "ttl" if status == "expired" else "failed"
    try:
        if status == "expired":
            enqueue_for_session(db, session, "session.expired", {"reason": "ttl"})
        elif status == "failed":
            enqueue_for_session(db, session, "session.failed", {"reason": "maintenance"})
    except Exception:  # noqa: BLE001 - 回调入队失败不影响回收
        pass


def reap_expired(db, *, limit: int = 100) -> dict[str, Any]:
    """Stop/remove containers whose TTL elapsed; keep workspace for logs."""
    now = _now()
    stmt = (
        select(Instance)
        .where(
            Instance.deleted_at.is_(None),
            Instance.status.in_((*ACTIVE_STATUSES, "stopped")),
            Instance.ttl_paused.is_(False),
            Instance.expires_at.is_not(None),
            Instance.expires_at <= now,
        )
        .order_by(Instance.expires_at.asc())
        .limit(limit)
    )
    instances = list(db.scalars(stmt).all())
    expired = 0
    errors: list[str] = []
    for instance in instances:
        try:
            agent_delete_instance(str(instance.id), endpoint=_instance_endpoint(db, instance))
        except RuntimeAgentError as exc:
            errors.append(f"{instance.id}: {exc}"[:500])
            logger.warning("TTL cleanup failed instance=%s: %s", instance.id, exc)
        # Even when the Agent is temporarily unavailable, do not keep the row
        # active forever; reconciliation can clean a leaked container later.
        if instance.status != "stopped":
            _release_allocation(db, instance)
        instance.status = "expired"
        instance.stopped_at = now
        record_event(db, instance.id, "expire", {"reason": "ttl"})
        _maybe_close_session(db, instance, "expired")
        if errors and errors[-1].startswith(str(instance.id)):
            instance.last_error = f"TTL 回收失败：{errors[-1][:1500]}"
        expired += 1
    if expired:
        db.commit()
    return {"expired": expired, "errors": errors}


def reconcile(db) -> dict[str, Any]:
    """按节点对账：DB 实例与该节点 Agent 的容器列表比对。

    - active DB row without container -> failed；
    - container stopped/failed while DB says running -> 更新 DB；
    - managed container whose instance is deleted/expired/absent -> 删除孤儿。

    单机模式只对默认 Agent 做一次；多节点模式按 runtime_node 逐台对账，
    遗留实例（node_id IS NULL）仍走默认 Agent。
    """
    if not settings.runtime_multi_node:
        return _reconcile_endpoint(db, node_id=None, endpoint=None, label="default")

    totals: dict[str, Any] = {"checked": 0, "expired": 0, "stopped": 0, "rebuilt": 0, "orphans_removed": 0, "errors": []}
    legacy_active = int(
        db.scalar(
            select(func.count())
            .select_from(Instance)
            .where(
                Instance.deleted_at.is_(None),
                Instance.node_id.is_(None),
                Instance.status.in_(ACTIVE_STATUSES),
            )
        )
        or 0
    )
    parts = []
    if legacy_active:
        parts.append(_reconcile_endpoint(db, node_id=None, endpoint=None, label="default"))
    for node in db.scalars(select(RuntimeNode)).all():
        if node.status == "offline":
            continue
        parts.append(_reconcile_endpoint(db, node_id=node.id, endpoint=node.endpoint, label=node.name))
    for part in parts:
        totals["checked"] += part["checked"]
        totals["stopped"] += part["stopped"]
        totals["rebuilt"] += part.get("rebuilt", 0)
        totals["orphans_removed"] += part["orphans_removed"]
        totals["errors"].extend(part["errors"])
    return totals


def _reconcile_endpoint(db, *, node_id, endpoint: str | None, label: str) -> dict[str, Any]:
    try:
        agent_items = agent_list_instances(endpoint=endpoint)
    except RuntimeAgentError as exc:
        return {
            "checked": 0,
            "expired": 0,
            "stopped": 0,
            "rebuilt": 0,
            "orphans_removed": 0,
            "errors": [f"{label}: {exc}"[:500]],
        }

    agent_by_id = {
        str(item.get("instance_id")): item
        for item in agent_items
        if isinstance(item, dict) and item.get("instance_id")
    }
    now = _now()
    grace = timedelta(seconds=settings.runtime_reconcile_grace_seconds)
    stmt = select(Instance).where(Instance.deleted_at.is_(None))
    if node_id is None:
        stmt = stmt.where(Instance.node_id.is_(None))
    else:
        stmt = stmt.where(Instance.node_id == node_id)
    instances = list(db.scalars(stmt).all())
    db_by_id = {str(instance.id): instance for instance in instances}
    stopped = 0
    rebuilt = 0
    for instance in instances:
        if instance.status not in ACTIVE_STATUSES:
            continue
        # 排队/调度中的实例还没有容器，不能按"容器不存在"判失败
        if instance.status in ("queued", "scheduling", "preparing_image", "creating"):
            continue
        agent_state = agent_by_id.get(str(instance.id))
        if agent_state is None:
            if now - instance.created_at < grace:
                continue
            # creating 由调度器处理超时。只重建已经运行过的实例。
            if instance.status != "running":
                _release_allocation(db, instance)
                instance.status = "failed"
                instance.stopped_at = now
                instance.last_error = f"Agent 对账（{label}）：容器不存在（可能被外部删除或 Agent 重启时丢失）"
                record_event(db, instance.id, "reconcile", {"status": "failed", "reason": "container_missing", "node": label})
                _maybe_close_session(db, instance, "failed")
                stopped += 1
                continue
            # A customization container has unsaved filesystem changes. Rebuilding
            # from its base image would silently discard them.
            owner = db.get(SessionRow, getattr(instance, "session_id", None))
            if (owner is not None and owner.platform_id is None
                    and (owner.external_ref or {}).get("workshop_task_id")):
                _release_allocation(db, instance)
                instance.status = "failed"
                instance.stopped_at = now
                instance.last_error = "定制容器丢失，未自动重建，未保存的修改可能已丢失"
                record_event(db, instance.id, "reconcile",
                             {"status": "failed", "reason": "workshop_container_missing", "node": label})
                _maybe_close_session(db, instance, "failed")
                stopped += 1
                continue
            # 容器丢失（如节点 docker 重启）：重新入队让调度器重建，而不是直接判失败。
            # 工作区（workspace_id）保持不变，重建时 upsert 会复用同一卷与数据。
            max_attempts = int(settings.runtime_rebuild_max_attempts)
            attempts = int(getattr(instance, "rebuild_attempts", 0) or 0)
            _release_allocation(db, instance)
            if max_attempts > 0 and attempts < max_attempts:
                instance.rebuild_attempts = attempts + 1
                instance.status = "queued"
                instance.runtime_ref = None
                instance.queued_at = now
                instance.scheduled_at = None
                instance.started_at = None
                instance.stopped_at = None
                instance.last_error = f"Agent 对账（{label}）：容器丢失，自动重建（第 {attempts + 1}/{max_attempts} 次）"
                record_event(
                    db, instance.id, "reconcile",
                    {"status": "queued", "reason": "container_missing", "action": "rebuild", "attempt": attempts + 1, "node": label},
                )
                rebuilt += 1
            else:
                instance.status = "failed"
                instance.stopped_at = now
                instance.last_error = f"Agent 对账（{label}）：容器不存在，重建次数已达上限（{attempts}/{max_attempts}）"
                record_event(
                    db, instance.id, "reconcile",
                    {"status": "failed", "reason": "container_missing", "action": "rebuild_exhausted", "node": label},
                )
                _maybe_close_session(db, instance, "failed")
                stopped += 1
            continue
        next_status = str(agent_state.get("status") or "")
        if next_status in ("stopped", "failed") and instance.status != next_status:
            owner = instance.node_id
            _release_allocation(db, instance)
            if next_status == "stopped":
                instance.node_id = owner
            instance.status = next_status
            instance.stopped_at = now
            instance.last_error = f"Agent 对账（{label}）：容器状态 {next_status}"
            record_event(db, instance.id, "reconcile", {"status": next_status, "node": label})
            stopped += 1
        elif next_status == "running" and instance.status in ("creating", "starting"):
            instance.status = "running"
            record_event(db, instance.id, "reconcile", {"status": "running", "node": label})
            stopped += 1
    if stopped or rebuilt:
        db.commit()

    removed = 0
    errors: list[str] = []
    for instance_id in agent_by_id:
        db_instance = db_by_id.get(instance_id)
        if db_instance is not None and db_instance.status in ACTIVE_STATUSES:
            continue
        # 已停止的会话仍可启动，保留对应的已停止容器直到释放或 TTL 到期。
        if (db_instance is not None and db_instance.status == "stopped"
                and agent_by_id[instance_id].get("status") == "stopped"):
            continue
        # 默认 Agent / 单机模式可能看到整个 Docker daemon 的容器；
        # 不能把已归属其它节点的实例当孤儿删掉。
        try:
            row_id = uuid.UUID(str(instance_id))
        except (ValueError, TypeError):
            row_id = None
        other = db.get(Instance, row_id) if row_id is not None else None
        if other is not None:
            if other.node_id is not None and other.node_id != node_id:
                continue
            if other.status in ACTIVE_STATUSES:
                continue
        try:
            agent_delete_instance(instance_id, endpoint=endpoint)
            removed += 1
        except RuntimeAgentError as exc:
            errors.append(f"{label}/{instance_id}: {exc}"[:500])
    return {
        "checked": len(instances),
        "expired": 0,
        "stopped": stopped,
        "rebuilt": rebuilt,
        "orphans_removed": removed,
        "errors": errors,
    }


def node_watchdog(db) -> dict[str, int]:
    """心跳超时的节点置 offline，并把其上的活跃实例置失败、释放分配。"""
    if not settings.runtime_multi_node:
        return {"nodes_offline": 0, "sessions_failed": 0}
    now = _now()
    cutoff = now - timedelta(seconds=settings.runtime_node_offline_seconds)
    nodes = list(
        db.scalars(
            select(RuntimeNode).where(
                RuntimeNode.status == "online",
                or_(RuntimeNode.last_heartbeat_at.is_(None), RuntimeNode.last_heartbeat_at < cutoff),
            )
        ).all()
    )
    failed = 0
    for node in nodes:
        node.status = "offline"
        node.last_error = f"心跳超时（>{settings.runtime_node_offline_seconds}s）"
        instances = list(
            db.scalars(
                select(Instance).where(
                    Instance.deleted_at.is_(None),
                    Instance.node_id == node.id,
                    Instance.status.in_(ACTIVE_STATUSES),
                )
            ).all()
        )
        for instance in instances:
            _release_allocation(db, instance)
            instance.status = "failed"
            instance.stopped_at = now
            instance.last_error = f"节点 {node.name} 失联"
            record_event(db, instance.id, "node_lost", {"node": node.name})
            _maybe_close_session(db, instance, "failed")
            failed += 1
    if nodes or failed:
        db.commit()
    return {"nodes_offline": len(nodes), "sessions_failed": failed}


def run_once(db=None) -> dict[str, Any]:
    own = db is None
    session = SessionLocal() if own else db
    try:
        expired = reap_expired(session)
        lost = node_watchdog(session)
        result = reconcile(session)
        result["expired"] = expired.get("expired", 0)
        result["nodes_offline"] = lost.get("nodes_offline", 0)
        result["sessions_failed"] = lost.get("sessions_failed", 0)
        result["errors"] = (expired.get("errors") or []) + (result.get("errors") or [])
        return result
    finally:
        if own:
            session.close()


async def maintenance_loop() -> None:
    # Let startup/health checks settle before the first sweep.
    await asyncio.sleep(3)
    leader = LeaderLock()
    try:
        while True:
            try:
                # 多 API 副本：只有抢到 advisory lock 的进程执行回收/对账
                if settings.runtime_enabled and leader.ensure():
                    await asyncio.to_thread(run_once)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("runtime maintenance sweep failed")
            await asyncio.sleep(max(5, settings.runtime_maintenance_seconds))
    finally:
        leader.release()
