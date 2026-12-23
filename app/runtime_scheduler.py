"""实例调度器（批 1）。

搬自 embodied-sim-platform 的 runtime_scheduler，对齐 UniCore 的
``session`` / ``instance`` 拆分：
- 调度与准入的单位是 **实例**（一个容器）；
- 配额归属维度是 ``session.external_user_id``（外部用户）；
- 场景包 / 场景版本逻辑已剥离（场景由业务平台在容器就绪后自行送入）。

多副本安全：claim 使用 ``FOR UPDATE SKIP LOCKED``。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .image_policy import admit, instance_grant
from .models import ImagePullTask, ImageVersion
from .registry_security import PolicyError
from .runtime_pulls import enqueue
from .db import SessionLocal
from .models import Instance, RuntimeNode, Session as SessionRow, TemplateRelease, Workspace
from .runtime_agent_client import upsert_instance as agent_upsert_instance
from .runtime_events import record_event
from .runtime_nodes import allocate, release
from .runtime_quota import ACTIVE_STATUSES
from .runtime_webhooks import enqueue_for_session

logger = logging.getLogger("unicore.scheduler")

QUEUED = "queued"
CREATING = "creating"
SERVICE_ACTOR = "local"


@dataclass(frozen=True)
class NodeCandidate:
    id: uuid.UUID | None
    name: str
    endpoint: str
    cpu_total: int
    memory_mb_total: int
    cpu_allocated: int
    memory_mb_allocated: int
    labels: dict = field(default_factory=dict)
    affinity_sessions: int = 0
    session_count: int = 0


@dataclass(frozen=True)
class PlacementRequest:
    cpu: int
    memory_mb: int
    runtime_class: str = "interactive_desktop"
    max_sessions_per_node: int | None = None


def free_cpu(node: NodeCandidate) -> int:
    return max(0, node.cpu_total - node.cpu_allocated)


def free_memory_mb(node: NodeCandidate) -> int:
    return max(0, node.memory_mb_total - node.memory_mb_allocated)


def node_fits(node: NodeCandidate, request: PlacementRequest) -> bool:
    if request.max_sessions_per_node is not None and node.session_count >= request.max_sessions_per_node:
        return False
    return free_cpu(node) >= request.cpu and free_memory_mb(node) >= request.memory_mb


def free_ratio(node: NodeCandidate) -> float:
    cpu = free_cpu(node) / node.cpu_total if node.cpu_total else 0.0
    memory = free_memory_mb(node) / node.memory_mb_total if node.memory_mb_total else 0.0
    return (cpu + memory) / 2


def rank_candidates(candidates: list[NodeCandidate], request: PlacementRequest) -> list[NodeCandidate]:
    """可放置的候选按策略排序。

    - 交互桌面：空闲比例高的优先（**打散**），降低同节点互相抢 CPU；
    - 无头/批量：已分配多的优先（**装箱**），把整节点留给交互；
    - 同 actor 亲和只作为**平局时**的次要排序（避免一个用户把实例全堆在一台）。
    """
    eligible = [node for node in candidates if node_fits(node, request)]

    def key(node: NodeCandidate):
        affinity_penalty = 0 if node.affinity_sessions else 1
        if request.runtime_class == "interactive_desktop":
            return (-free_ratio(node), affinity_penalty, node.name)
        return (free_ratio(node), affinity_penalty, node.name)

    return sorted(eligible, key=key)


def choose_node(candidates: list[NodeCandidate], request: PlacementRequest) -> NodeCandidate | None:
    ranked = rank_candidates(candidates, request)
    return ranked[0] if ranked else None


def queue_position(db: Session, instance: Instance) -> int | None:
    if instance.status != QUEUED:
        return None
    older = db.scalar(
        select(func.count())
        .select_from(Instance)
        .where(
            Instance.deleted_at.is_(None),
            Instance.status == QUEUED,
            Instance.created_at < instance.created_at,
        )
    )
    return int(older or 0) + 1


def _request(instance: Instance) -> PlacementRequest:
    return PlacementRequest(
        cpu=int(instance.cpu_request or instance.cpu),
        memory_mb=int(instance.memory_mb_request or instance.memory_mb),
        runtime_class=instance.runtime_class or "interactive_desktop",
        max_sessions_per_node=max(1, settings.runtime_max_sessions_per_node),
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _candidate_from_node(node: RuntimeNode, affinity: int = 0, session_count: int = 0) -> NodeCandidate:
    return NodeCandidate(
        id=node.id,
        name=node.name,
        endpoint=node.endpoint,
        cpu_total=node.cpu_total,
        memory_mb_total=node.memory_mb_total,
        cpu_allocated=node.cpu_allocated,
        memory_mb_allocated=node.memory_mb_allocated,
        labels=node.labels or {},
        affinity_sessions=affinity,
        session_count=session_count,
    )


def _local_candidate() -> NodeCandidate:
    # 单节点/灰度模式：不依赖节点表，容量交给全局上限与 Agent 自己兜底
    return NodeCandidate(
        id=None,
        name="local",
        endpoint=settings.runtime_agent_url,
        cpu_total=1_000_000,
        memory_mb_total=1_000_000_000,
        cpu_allocated=0,
        memory_mb_allocated=0,
    )


def _actor(db: Session, instance: Instance) -> str:
    session = db.get(SessionRow, instance.session_id)
    return (session.external_user_id if session is not None else None) or SERVICE_ACTOR


def _affinity_counts(db: Session, actor: str) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Instance.node_id, func.count())
        .join(SessionRow, Instance.session_id == SessionRow.id)
        .where(
            Instance.deleted_at.is_(None),
            SessionRow.external_user_id == actor,
            Instance.status.in_(ACTIVE_STATUSES),
            Instance.node_id.is_not(None),
        )
        .group_by(Instance.node_id)
    ).all()
    return {node_id: int(count) for node_id, count in rows if node_id is not None}


def _session_counts(db: Session) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(Instance.node_id, func.count())
        .where(
            Instance.deleted_at.is_(None),
            Instance.status.in_(ACTIVE_STATUSES),
            Instance.node_id.is_not(None),
        )
        .group_by(Instance.node_id)
    ).all()
    return {node_id: int(count) for node_id, count in rows if node_id is not None}


def _live_nodes(db: Session) -> list[RuntimeNode]:
    cutoff = _now() - timedelta(seconds=settings.runtime_node_offline_seconds)
    return list(
        db.scalars(
            select(RuntimeNode).where(
                RuntimeNode.status == "online",
                RuntimeNode.last_heartbeat_at.is_not(None),
                RuntimeNode.last_heartbeat_at >= cutoff,
            )
        ).all()
    )


def _candidate_for_node(db: Session, node_id: uuid.UUID, actor: str) -> NodeCandidate | None:
    node = db.get(RuntimeNode, node_id)
    if node is None or node.status != "online":
        return None
    cutoff = _now() - timedelta(seconds=settings.runtime_node_offline_seconds)
    if node.last_heartbeat_at is None or node.last_heartbeat_at < cutoff:
        return None
    return _candidate_from_node(
        node,
        _affinity_counts(db, actor).get(node.id, 0),
        _session_counts(db).get(node.id, 0),
    )


def claim_next(db: Session) -> Instance | None:
    stmt = (
        select(Instance)
        .where(Instance.deleted_at.is_(None), Instance.status == QUEUED)
        .order_by(Instance.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return db.scalars(stmt).first()


def _place(db: Session, instance: Instance) -> tuple[NodeCandidate | None, bool]:
    """返回（节点, 是否新分配）。粘性重试沿用上次节点，避免重复创建容器。"""
    request = _request(instance)
    actor = _actor(db, instance)
    if instance.node_id is not None:
        sticky = _candidate_for_node(db, instance.node_id, actor)
        if sticky is not None:
            return sticky, False
        # 原节点不可用：释放分配账后重新放置
        release(db, instance.node_id, request.cpu, request.memory_mb)
        instance.node_id = None

    if not settings.runtime_multi_node:
        return _local_candidate(), False

    affinity = _affinity_counts(db, actor)
    counts = _session_counts(db)
    candidates = [
        _candidate_from_node(node, affinity.get(node.id, 0), counts.get(node.id, 0))
        for node in _live_nodes(db)
    ]
    for candidate in rank_candidates(candidates, request):
        if candidate.id is not None and not allocate(db, candidate.id, request.cpu, request.memory_mb):
            continue
        return candidate, candidate.id is not None
    return None, False


def _workspace_subdir(db: Session, instance: Instance) -> str:
    if instance.workspace_id is not None:
        workspace = db.get(Workspace, instance.workspace_id)
        if workspace is not None and workspace.storage_key:
            return workspace.storage_key
    return f"instances/{instance.instance_no}"


def _workspace_quota_gb(db: Session, instance: Instance) -> int:
    """工作区磁盘配额（GB）：取 workspace.quota_gb（默认 20），至少 1 GB。"""
    if instance.workspace_id is not None:
        workspace = db.get(Workspace, instance.workspace_id)
        if workspace is not None and int(workspace.quota_gb or 0) > 0:
            return int(workspace.quota_gb)
    return int(settings.runtime_workspace_quota_gb or 20)


def _release_runtime_options(db: Session, instance: Instance) -> dict:
    """从会话引用的模板发布版本读取运行配置（mount_path / command / env / probe）。

    发布版本不可变，所以实例整个生命周期内这些值固定；发布版本缺失时返回空 dict。
    """
    try:
        session = db.get(SessionRow, instance.session_id)
        release_id = getattr(session, "template_release_id", None) if session is not None else None
        validation_id = ((getattr(session, "external_ref", None) or {}).get("workshop_validation")
                         if session is not None and getattr(session, "platform_id", None) is None else None)
        if validation_id:
            from .models import WorkshopSave, WorkshopTask
            try:
                save_id = uuid.UUID(str(validation_id))
            except (ValueError, TypeError):
                raise PolicyError("工坊验证任务标识无效") from None
            save = db.get(WorkshopSave, save_id)
            task = db.get(WorkshopTask, save.task_id) if save else None
            if (not save or not task or save.status != "succeeded" or save.validation_session_id != session.id
                    or save.image_version_id != instance.image_version_id or session.platform_id is not None):
                raise PolicyError("工坊验证任务与实例不匹配")
            release_id = task.base_release_id
        if release_id is None:
            return {}
        release = db.get(TemplateRelease, release_id)
    except PolicyError:
        raise
    except Exception as exc:  # noqa: BLE001 - legacy instances may lack a release
        if "validation_id" in locals() and validation_id:
            raise PolicyError("无法读取工坊验证配置") from exc
        return {}
    if release is None and validation_id:
        raise PolicyError("工坊基础模板版本不存在")
    if release is None:
        return {}
    if validation_id and release.status != "published":
        raise PolicyError("工坊基础模板版本已停用")
    if validation_id:
        admit(db, db.get(ImageVersion, release.image_version_id), release=release)
    return {
        "mount_path": (release.mount_path or "/workspace").strip() or "/workspace",
        "command": release.command,
        "env": dict(release.env or {}),
        "probe_path": (release.probe_path or "").strip() or None,
        "probe_timeout_seconds": int(release.probe_timeout_seconds or 60),
    }


def _metadata(instance: Instance, workspace_subdir: str, release_options: dict | None = None) -> dict:
    """传给 Agent 的实例创建参数。

    ``instance_id`` 是 Agent 侧的容器标识（一个实例 = 一个容器）。
    """
    access_mode = getattr(instance, "access_mode", None) or "vnc"
    metadata = {
        "instance_id": str(instance.id),
        "image": instance.image_ref,
        "workspace_subdir": workspace_subdir,
        "cpu": instance.cpu,
        "memory_mb": instance.memory_mb,
        "auto_run": True,
        "ttl_seconds": instance.ttl_seconds,
        "runtime_class": instance.runtime_class or "interactive_desktop",
        "workspace_quota_gb": int(getattr(instance, "_workspace_quota_gb", None) or 0) or None,
        "access_mode": access_mode,
        "access_port": getattr(instance, "access_port", None),
        "access_path": (getattr(instance, "access_path", None) or None),
    }
    if release_options:
        metadata.update(release_options)
    return metadata


def _mark_session_active(db: Session, instance: Instance, now: datetime) -> None:
    """实例分发成功后，把会话置为 active 并同步过期时间；随后发 session.ready 回调。"""
    session = db.get(SessionRow, instance.session_id)
    if session is None:
        return
    if session.status in ("pending", "active"):
        session.status = "active"
    session.expires_at = now + timedelta(seconds=session.ttl_seconds)
    enqueue_for_session(
        db,
        session,
        "session.ready",
        {"status": "RUNNING", "instance_no": instance.instance_no},
    )


def _dispatch(instance_id: uuid.UUID, candidate: NodeCandidate) -> str:
    db = SessionLocal()
    try:
        instance = db.get(Instance, instance_id)
        if instance is None or instance.status != CREATING:
            return "skipped"
        quota = _workspace_quota_gb(db, instance)
        instance._workspace_quota_gb = quota  # 传给 _metadata（不落库的临时属性）
        metadata = _metadata(
            instance,
            _workspace_subdir(db, instance),
            _release_runtime_options(db, instance),
        )
        ticket = instance_grant(db, instance, "create")
        if ticket:
            metadata["ticket"] = ticket
        result = agent_upsert_instance(metadata, endpoint=candidate.endpoint)
        db.refresh(instance, with_for_update=True)
        if instance.status != CREATING or instance.deleted_at:
            return "skipped"
        now = _now()
        instance.status = str(result.get("status") or "starting")
        instance.started_at = now
        instance.expires_at = now + timedelta(seconds=instance.ttl_seconds)
        instance.runtime_ref = str(result.get("container_name") or "")[:200] or instance.runtime_ref
        instance.last_error = None
        _mark_session_active(db, instance, now)
        record_event(
            db,
            instance.id,
            "start",
            {
                "node": candidate.name,
                "reused": bool(result.get("reused")),
                "attempt": instance.placement_attempts,
            },
        )
        db.commit()
        return "dispatched"
    except Exception as exc:  # noqa: BLE001 - 任何失败都要回队或置失败
        db.rollback()
        _dispatch_failed(instance_id, candidate, exc)
        return "failed"
    finally:
        db.close()


def _dispatch_failed(instance_id: uuid.UUID, candidate: NodeCandidate, exc: Exception) -> None:
    db = SessionLocal()
    try:
        instance = db.get(Instance, instance_id)
        if instance is None or instance.status != CREATING or instance.deleted_at:
            return
        instance.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        record_event(
            db,
            instance.id,
            "error",
            {
                "stage": "dispatch",
                "node": candidate.name,
                "attempt": instance.placement_attempts,
                "error": str(exc)[:500],
            },
        )
        if isinstance(exc, PolicyError) or instance.placement_attempts >= max(1, settings.runtime_dispatch_max_attempts):
            request = _request(instance)
            release(db, instance.node_id, request.cpu, request.memory_mb)
            instance.node_id = None
            instance.status = "failed"
            instance.stopped_at = _now()
            session = db.get(SessionRow, instance.session_id)
            if session is not None:
                session.status = "failed"
                session.closed_at = _now()
                session.closed_reason = "failed"
                enqueue_for_session(
                    db, session, "session.failed", {"reason": instance.last_error or "dispatch_failed"}
                )
        else:
            # 保留 node_id 与分配账：下一轮对同一节点做幂等重试
            instance.status = QUEUED
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("记录分发失败时出错 instance=%s", instance_id)
    finally:
        db.close()


def recover_stale(db: Session) -> int:
    """分发超时或排队超时的实例：回队 / 置失败，防止卡死与容量泄漏。"""
    now = _now()
    recovered = 0

    cutoff = now - timedelta(seconds=settings.runtime_dispatch_timeout_seconds)
    rows = list(
        db.scalars(
            select(Instance)
            .where(
                Instance.deleted_at.is_(None),
                Instance.status == CREATING,
                Instance.scheduled_at.is_not(None),
                Instance.scheduled_at < cutoff,
            )
            .with_for_update(skip_locked=True)
        ).all()
    )
    for instance in rows:
        instance.last_error = "分发超时，等待重试"
        record_event(db, instance.id, "recover", {"attempt": instance.placement_attempts})
        if instance.placement_attempts >= max(1, settings.runtime_dispatch_max_attempts):
            request = _request(instance)
            release(db, instance.node_id, request.cpu, request.memory_mb)
            instance.node_id = None
            instance.status = "failed"
            instance.stopped_at = now
            session = db.get(SessionRow, instance.session_id)
            if session is not None and session.status not in ("failed", "closed", "expired"):
                session.status = "failed"
                session.closed_at = now
                session.closed_reason = "failed"
                enqueue_for_session(db, session, "session.failed", {"reason": "dispatch_timeout"})
        else:
            instance.status = QUEUED
        recovered += 1

    queue_cutoff = now - timedelta(seconds=settings.runtime_queue_max_wait_seconds)
    waiting = list(
        db.scalars(
            select(Instance)
            .where(
                Instance.deleted_at.is_(None),
                Instance.status == QUEUED,
                Instance.queued_at.is_not(None),
                Instance.queued_at < queue_cutoff,
            )
            .with_for_update(skip_locked=True)
        ).all()
    )
    for instance in waiting:
        request = _request(instance)
        release(db, instance.node_id, request.cpu, request.memory_mb)
        instance.node_id = None
        instance.status = "failed"
        instance.stopped_at = now
        instance.last_error = f"排队超时：超过 {settings.runtime_queue_max_wait_seconds}s 未获得容量"
        record_event(db, instance.id, "expire", {"reason": "queue_timeout"})
        recovered += 1

    if recovered:
        db.commit()
    return recovered


def run_once() -> dict[str, int | str]:
    """调度一个实例。多副本安全：claim 使用 FOR UPDATE SKIP LOCKED。"""
    db = SessionLocal()
    try:
        recovered = recover_stale(db)
        instance = db.scalar(
            select(Instance).join(ImagePullTask, ImagePullTask.id == Instance.pull_task_id)
            .where(Instance.status == "preparing_image", Instance.deleted_at.is_(None),
                   ImagePullTask.status.in_(("succeeded", "failed")))
            .with_for_update(of=Instance, skip_locked=True).limit(1)
        )
        prepared = instance is not None
        if not prepared:
            instance = claim_next(db)
        if instance is None:
            db.rollback()
            return {"recovered": recovered, "result": "idle"}
        request = _request(instance)
        candidate, _allocated = _place(db, instance)
        if candidate is None:
            db.rollback()
            return {"recovered": recovered, "result": "waiting"}
        instance.node_id = candidate.id
        if instance.image_digest:
            task = db.get(ImagePullTask, instance.pull_task_id) if prepared else None
            try:
                if task and task.status == "failed":
                    raise PolicyError(task.message or "镜像拉取失败")
                if not task or task.node_key != candidate.name:
                    task = enqueue(db, db.get(ImageVersion, instance.image_version_id), candidate.name)
                    instance.pull_task_id = task.id
                    instance.status = "preparing_image"
                    record_event(db, instance.id, "prepare_image", {"task": str(task.id)})
                    db.commit()
                    return {"recovered": recovered, "result": "preparing_image"}
                record_event(db, instance.id, "image_ready", {"result": task.message, "task": str(task.id)})
            except PolicyError as exc:
                instance.status = CREATING
                instance.scheduled_at = _now()
                db.commit()
                _dispatch_failed(instance.id, candidate, exc)
                return {"recovered": recovered, "result": "failed"}
        instance.scheduled_at = _now()
        instance.status = CREATING
        instance.placement_attempts = int(instance.placement_attempts or 0) + 1
        record_event(
            db,
            instance.id,
            "schedule",
            {
                "node": candidate.name,
                "cpu": request.cpu,
                "memory_mb": request.memory_mb,
                "attempt": instance.placement_attempts,
            },
        )
        db.commit()
        instance_id = instance.id
    finally:
        db.close()

    result = _dispatch(instance_id, candidate)
    return {"recovered": recovered, "result": result}


async def scheduler_worker(index: int) -> None:
    await asyncio.sleep(1 + index * 0.5)
    while True:
        try:
            result = await asyncio.to_thread(run_once)
        except Exception:  # noqa: BLE001
            logger.exception("实例调度失败")
            result = {"result": "error"}
        await asyncio.sleep(0.1 if result.get("result") == "dispatched" else 3)
