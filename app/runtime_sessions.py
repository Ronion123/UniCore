"""会话 / 实例生命周期服务（批 2）。

职责：
- 创建会话：配额校验 → 会话 + 工作区 + 实例（queued）→ 由调度器派发给 Agent；
- 启停 / 重启 / 释放；
- 访问入口：签发一次性票据并生成 VNC URL；
- 日志读取（代理 Agent）。

批 2 的创建入口是管理端内部接口；批 3 会加业务平台 API（`/api/v1/sessions`，RS256 验签）。
阶段 1 按「一个会话一个实例」使用，但模型本身支持一个会话多实例。
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import settings
from .image_policy import admit, instance_grant
from .models import (
    Image,
    ImageVersion,
    Instance,
    ResourceProfile,
    RuntimeNode,
    Session as SessionRow,
    Workspace,
)
from .runtime_agent_client import (
    RuntimeAgentError,
    create_file as agent_create_file,
    delete_instance as agent_delete_instance,
    delete_path as agent_delete_path,
    list_files as agent_list_files,
    make_directory as agent_make_directory,
    read_logs as agent_read_logs,
    read_file_content as agent_read_file_content,
    rename_path as agent_rename_path,
    restart_instance as agent_restart_instance,
    start_instance as agent_start_instance,
    stop_instance as agent_stop_instance,
    upload_file as agent_upload_file,
    write_file_content as agent_write_file_content,
)
from .runtime_events import record_event
from .runtime_nodes import allocate as allocate_node, release as release_node
from .runtime_platforms import PlatformQuotaError, reserve_platform
from .runtime_quota import actor_key, reserve
from .runtime_security import build_vnc_url, build_web_url, sign_access_token
from .runtime_templates import TemplateError, get_release, get_template, is_authorized, resolve_release

ACTIVE_STATUSES = ("queued", "scheduling", "preparing_image", "creating", "starting", "running", "stopping")
TERMINAL_STATUSES = ("stopped", "failed", "expired", "deleted")
SERVICE_ACTOR = "local"


class SessionError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 编号生成（事务内 advisory lock 串行化）
# ---------------------------------------------------------------------------


def _next_session_no(db: Session, now: datetime) -> str:
    day = now.strftime("%Y%m%d")
    prefix = f"S{day}-"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"session_no:{day}"})
    latest = db.scalar(
        select(func.max(SessionRow.session_no)).where(SessionRow.session_no.like(f"{prefix}%"))
    )
    seq = int(str(latest)[len(prefix):]) + 1 if latest else 1
    return f"{prefix}{seq:04d}"


def _next_instance_no(db: Session) -> str:
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": "instance_no"})
    latest = db.scalar(select(func.max(Instance.instance_no)).where(Instance.instance_no.like("uc-i-%")))
    seq = int(str(latest).rsplit("-", 1)[-1]) + 1 if latest else 1
    return f"uc-i-{seq:04d}"


def _next_workspace_no(db: Session, now: datetime) -> str:
    day = now.strftime("%Y%m%d")
    prefix = f"ws_{day}_"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"workspace_no:{day}"})
    latest = db.scalar(
        select(func.max(Workspace.workspace_no)).where(Workspace.workspace_no.like(f"{prefix}%"))
    )
    seq = int(str(latest)[len(prefix):]) + 1 if latest else 1
    return f"{prefix}{seq:04d}"


# ---------------------------------------------------------------------------
# 查询辅助
# ---------------------------------------------------------------------------


def get_session_row(db: Session, session_no: str) -> SessionRow:
    row = db.scalar(
        select(SessionRow).where(SessionRow.session_no == session_no, SessionRow.deleted_at.is_(None))
    )
    if row is None:
        raise SessionError("会话不存在", status_code=404)
    return row


def session_instances(db: Session, session: SessionRow) -> list[Instance]:
    return list(
        db.scalars(
            select(Instance)
            .where(Instance.session_id == session.id, Instance.deleted_at.is_(None))
            .order_by(Instance.created_at.asc())
        ).all()
    )


def _pick_instance(db: Session, session: SessionRow, instance_no: str | None) -> Instance:
    rows = session_instances(db, session)
    if instance_no:
        for row in rows:
            if row.instance_no == instance_no:
                return row
        raise SessionError("实例不存在", status_code=404)
    if not rows:
        raise SessionError("会话下没有实例", status_code=404)
    return rows[0]


def _agent_endpoint(db: Session, instance: Instance) -> str | None:
    """多节点时按 instance.node_id 找 Agent 地址；单机/遗留实例用默认地址。"""
    if not settings.runtime_multi_node or instance.node_id is None:
        return None
    node = db.get(RuntimeNode, instance.node_id)
    return node.endpoint if node is not None else None


def _release_allocation(db: Session, instance: Instance) -> None:
    """只归还节点分配账，保留 node_id（停止后仍可原节点启动）。"""
    if instance.node_id is None:
        return
    release_node(
        db,
        instance.node_id,
        int(instance.cpu_request or instance.cpu),
        int(instance.memory_mb_request or instance.memory_mb),
    )


def _release_instance_node(db: Session, instance: Instance) -> None:
    """归还节点分配账并解除节点归属（删除/取消时调用）。"""
    if instance.status != "stopped":
        _release_allocation(db, instance)
    instance.node_id = None


# ---------------------------------------------------------------------------
# 创建
# ---------------------------------------------------------------------------


def create_session(
    db: Session,
    *,
    name: str,
    external_user_id: str,
    image_version_id: uuid.UUID | None = None,
    template_code: str | None = None,
    template_release_id: uuid.UUID | None = None,
    validation_release_id: uuid.UUID | None = None,
    platform_id: uuid.UUID | None = None,
    resource_profile_id: uuid.UUID | None = None,
    external_ref: dict | None = None,
    runtime_class: str | None = None,
    cpu: int | None = None,
    memory_mb: int | None = None,
    ttl_minutes: int | None = None,
    actor: str = SERVICE_ACTOR,
) -> tuple[SessionRow, list[Instance]]:
    """创建会话 + 工作区 + 实例（queued）。调用方负责提交事务。

    两种入口：
    - 业务平台：``template_code``（必须已授权）；规格/运行时形态取模板发布版本，可用 ``cpu/memory_mb`` 覆盖；
    - 管理端内部：``image_version_id`` 直选镜像版本；或同样走 ``template_code``。
    """
    now = _now()
    actor_id = actor_key(external_user_id)
    if not str(external_user_id or "").strip():
        raise SessionError("external_user_id 不能为空", status_code=422)

    # 1) 模板解析（若提供）
    release = None
    template = None
    if validation_release_id is not None:
        if platform_id is not None or template_release_id is not None or image_version_id is None:
            raise SessionError("验证环境参数不合法", status_code=422)
        release = get_release(db, validation_release_id)
        if release.status != "published":
            raise SessionError("基础模板版本不可用", status_code=422)
        template = get_template(db, release.template_id)
        if template.status != "published":
            raise SessionError("基础模板不可用", status_code=422)
    elif template_release_id is not None:
        release = get_release(db, template_release_id)
        if release.status != "published":
            raise SessionError("模板版本未发布", status_code=422)
        template = get_template(db, release.template_id)
        if platform_id is not None and not is_authorized(db, template.id, platform_id):
            raise SessionError("模板未授权给该平台", status_code=403)
    elif image_version_id is None and template_code:
        try:
            template, release = resolve_release(db, template_code=template_code, platform_id=platform_id)
        except TemplateError as exc:
            raise SessionError(str(exc), status_code=exc.status_code) from exc
    elif image_version_id is None:
        raise SessionError("缺少模板或镜像版本", status_code=422)

    # 2) 运行时形态与默认规格
    resolved_class = runtime_class or (release.runtime_class if release else "interactive_desktop")
    # 入口快照：从模板发布版本复制；无模板时按 runtime_class 推断
    if release is not None and getattr(release, "access_mode", None):
        resolved_access = str(release.access_mode)
        access_port = int(release.access_port) if release.access_port else (8080 if resolved_access == "http" else None)
        access_path = (release.access_path or "").strip() or None
    else:
        resolved_access = "vnc" if resolved_class == "interactive_desktop" else "none"
        access_port = 8080 if resolved_access == "http" else None
        access_path = None

    # 3) 镜像
    if validation_release_id is not None:
        version = db.get(ImageVersion, image_version_id)
        if version is None or version.status != "published":
            raise SessionError("验证镜像不可用", status_code=422)
        image_ref = version.image_ref
    elif release is not None:
        version = db.get(ImageVersion, release.image_version_id) if release.image_version_id else None
        image_ref = release.image_ref
        image_version_id = release.image_version_id
    else:
        version = db.get(ImageVersion, image_version_id)
        if version is None or version.status != "published":
            raise SessionError("镜像版本不存在或未发布", status_code=422)
        image = db.get(Image, version.image_id)
        if image is None or image.deleted_at is not None or image.status != "published":
            raise SessionError("镜像未发布或已删除", status_code=422)
        image_ref = version.image_ref

    private = admit(db, version, release=None if validation_release_id is not None else release)

    # 4) 规格：显式覆盖 > 资源规格 > 模板发布版本 > 系统默认
    profile = None
    if resource_profile_id is not None:
        profile = db.get(ResourceProfile, resource_profile_id)
        if profile is None or profile.deleted_at is not None or not profile.enabled:
            raise SessionError("资源规格不存在或未启用", status_code=422)
    default_cpu = settings.runtime_headless_cpu if resolved_class == "headless" else settings.runtime_cpu
    default_mem = settings.runtime_headless_memory_mb if resolved_class == "headless" else settings.runtime_memory_mb
    base_cpu = profile.cpu if profile else (release.cpu if release else default_cpu)
    base_mem = profile.memory_mb if profile else (release.memory_mb if release else default_mem)
    resolved_cpu = int(cpu if cpu is not None else base_cpu)
    resolved_mem = int(memory_mb if memory_mb is not None else base_mem)
    if resolved_cpu < 1 or resolved_mem < 1024:
        raise SessionError("规格不合法", status_code=422)
    if resolved_cpu > settings.runtime_max_cpu_per_session or resolved_mem > settings.runtime_max_memory_mb_per_session:
        raise SessionError("规格超过单实例上限", status_code=422)

    # 5) 配额：平台级 + 外部用户级（平台级不足 → 429；用户级不足 → 403）
    reserve_platform(db, platform_id, resolved_class, resolved_cpu, resolved_mem)
    reserve(db, actor_id, resolved_class, platform_id=platform_id)

    # 6) TTL：默认 / 上限
    ttl = int(ttl_minutes or settings.runtime_default_ttl_minutes)
    ttl = max(5, min(ttl, settings.runtime_max_ttl_minutes))
    expires_at = now + timedelta(minutes=ttl)

    # 7) 会话 / 工作区 / 实例
    session = SessionRow(
        id=uuid.uuid4(),
        session_no=_next_session_no(db, now),
        name=(name or "环境会话").strip()[:200],
        external_user_id=actor_id,
        external_ref=external_ref or {},
        template_code=(template.code if template is not None else (template_code or "").strip() or None),
        template_release_id=release.id if release is not None and validation_release_id is None else None,
        platform_id=platform_id,
        status="pending",
        ttl_seconds=ttl * 60,
        expires_at=expires_at,
        created_by=actor_key(actor),
    )
    db.add(session)
    db.flush()

    workspace_no = _next_workspace_no(db, now)
    workspace = Workspace(
        id=uuid.uuid4(),
        workspace_no=workspace_no,
        session_id=session.id,
        storage_key=f"workspaces/{workspace_no}",
        status="active",
    )
    db.add(workspace)
    db.flush()

    instance = Instance(
        id=uuid.uuid4(),
        instance_no=_next_instance_no(db),
        session_id=session.id,
        name=session.name,
        runtime_type="docker",
        image_version_id=image_version_id,
        image_ref=image_ref,
        image_digest=version.digest if private else None,
        cpu=resolved_cpu,
        memory_mb=resolved_mem,
        cpu_request=resolved_cpu,
        memory_mb_request=resolved_mem,
        runtime_class=resolved_class,
        access_mode=resolved_access,
        access_port=access_port,
        access_path=access_path,
        quota_units=1,
        workspace_id=workspace.id,
        status="queued",
        queued_at=now,
        ttl_seconds=ttl * 60,
        expires_at=expires_at,
    )
    db.add(instance)
    db.flush()

    record_event(
        db,
        instance.id,
        "create",
        {
            "session_no": session.session_no,
            "instance_no": instance.instance_no,
            "image_ref": image_ref,
            "template_code": session.template_code,
            "template_release_id": str(release.id) if release is not None else None,
            "platform_id": str(platform_id) if platform_id else None,
            "cpu": resolved_cpu,
            "memory_mb": resolved_mem,
            "runtime_class": resolved_class,
        },
        actor=actor_id,
    )
    return session, [instance]


# ---------------------------------------------------------------------------
# 启停 / 重启 / 释放
# ---------------------------------------------------------------------------


def stop_session(db: Session, session_no: str, *, actor: str = SERVICE_ACTOR, commit: bool = True) -> SessionRow:
    session = get_session_row(db, session_no)
    now = _now()
    for instance in session_instances(db, session):
        if instance.status in ("stopping", "stopped", "failed", "expired"):
            continue
        if instance.status in ("queued", "scheduling", "preparing_image", "creating"):
            # 还没被 Agent 接管：直接取消，释放节点分配
            _release_instance_node(db, instance)
            instance.status = "stopped"
            instance.stopped_at = now
            record_event(db, instance.id, "stop", {"stage": "cancelled"}, actor=actor)
            continue
        try:
            agent_stop_instance(str(instance.id), endpoint=_agent_endpoint(db, instance))
        except RuntimeAgentError as exc:
            instance.last_error = str(exc)[:2000]
            db.commit()
            raise SessionError(str(exc), status_code=exc.status_code) from exc
        _release_allocation(db, instance)
        instance.status = "stopped"
        instance.stopped_at = now
        record_event(db, instance.id, "stop", actor=actor)
    if commit:
        db.commit()
        db.refresh(session)
    return session


def start_session(db: Session, session_no: str, *, actor: str = SERVICE_ACTOR, commit: bool = True) -> SessionRow:
    session = get_session_row(db, session_no)
    if session.status in ("closed", "expired", "failed"):
        raise SessionError("会话已结束", status_code=409)
    now = _now()
    for instance in session_instances(db, session):
        if instance.status in ("running", "starting"):
            continue
        if instance.status not in ("stopped", "failed"):
            continue
        if instance.expires_at and not instance.ttl_paused and instance.expires_at <= now:
            raise SessionError("实例已过期", status_code=409)
        reserve_platform(db, session.platform_id, instance.runtime_class,
                         int(instance.cpu_request or instance.cpu), int(instance.memory_mb_request or instance.memory_mb))
        reserve(db, session.external_user_id, instance.runtime_class, platform_id=session.platform_id)
        if instance.image_digest and not instance.runtime_ref:
            instance_grant(db, instance, "create")
            instance.status = "queued"
            instance.queued_at = now
            instance.stopped_at = instance.pull_task_id = instance.last_error = None
            record_event(db, instance.id, "start", {"stage": "requeued"}, actor=actor)
            continue
        request_cpu = int(instance.cpu_request or instance.cpu)
        request_mem = int(instance.memory_mb_request or instance.memory_mb)
        allocated = False
        if instance.node_id is not None:
            if not allocate_node(db, instance.node_id, request_cpu, request_mem):
                raise SessionError("节点容量不足，无法启动", status_code=409)
            allocated = True
        elif settings.runtime_multi_node:
            # 多节点模式下必须回原节点；单机模式无节点分配账，直接启动
            raise SessionError("实例没有可用节点，请重新申请环境", status_code=409)
        try:
            agent_start_instance(str(instance.id), endpoint=_agent_endpoint(db, instance), ticket=instance_grant(db, instance, "start"))
        except RuntimeAgentError as exc:
            if allocated and instance.node_id is not None:
                release_node(db, instance.node_id, request_cpu, request_mem)
            instance.last_error = str(exc)[:2000]
            db.commit()
            raise SessionError(str(exc), status_code=exc.status_code) from exc
        instance.status = "running"
        instance.started_at = now
        instance.stopped_at = None
        instance.last_error = None
        record_event(db, instance.id, "start", actor=actor)
    if commit:
        db.commit()
        db.refresh(session)
    return session


def restart_session(db: Session, session_no: str, *, actor: str = SERVICE_ACTOR, commit: bool = True) -> SessionRow:
    session = get_session_row(db, session_no)
    for instance in session_instances(db, session):
        if instance.status not in ("running", "starting"):
            continue
        try:
            agent_restart_instance(str(instance.id), endpoint=_agent_endpoint(db, instance), ticket=instance_grant(db, instance, "restart"))
        except RuntimeAgentError as exc:
            instance.last_error = str(exc)[:2000]
            db.commit()
            raise SessionError(str(exc), status_code=exc.status_code) from exc
        record_event(db, instance.id, "restart", actor=actor)
    if commit:
        db.commit()
        db.refresh(session)
    return session


def delete_session(
    db: Session, session_no: str, *, purge_workspace: bool = False, actor: str = SERVICE_ACTOR,
    commit: bool = True,
) -> None:
    session = get_session_row(db, session_no)
    now = _now()
    for instance in session_instances(db, session):
        if instance.status not in ("queued", "scheduling", "preparing_image"):
            try:
                agent_delete_instance(
                    str(instance.id),
                    endpoint=_agent_endpoint(db, instance),
                    purge_workspace=purge_workspace,
                )
            except RuntimeAgentError as exc:
                raise SessionError(str(exc), status_code=exc.status_code) from exc
        _release_instance_node(db, instance)
        instance.status = "deleted"
        instance.stopped_at = now
        instance.deleted_at = now
        record_event(db, instance.id, "delete", {"purge_workspace": purge_workspace}, actor=actor)
    if purge_workspace:
        workspace = db.scalar(select(Workspace).where(Workspace.session_id == session.id))
        if workspace is not None and workspace.deleted_at is None:
            workspace.status = "deleted"
            workspace.deleted_at = now
    session.status = "closed"
    session.closed_at = now
    session.closed_reason = "deleted"
    if commit:
        db.commit()


# ---------------------------------------------------------------------------
# 访问入口 / 日志
# ---------------------------------------------------------------------------


def issue_access(
    db: Session, session_no: str, *, instance_no: str | None = None
) -> dict[str, object]:
    """签发短期访问票据，返回桌面（VNC）或网页（HTTP）入口 URL。"""
    session = get_session_row(db, session_no)
    instance = _pick_instance(db, session, instance_no)
    if instance.status != "running":
        raise SessionError("实例未在运行，无法访问", status_code=409)
    access_mode = getattr(instance, "access_mode", None) or (
        "none" if instance.runtime_class == "headless" else "vnc"
    )
    if access_mode == "none":
        raise SessionError("该实例没有可进入的入口（access_mode=none）", status_code=409)
    node_name = None
    if settings.runtime_multi_node and instance.node_id is not None:
        node = db.get(RuntimeNode, instance.node_id)
        node_name = node.name if node is not None else None
    token = sign_access_token(
        instance.id,
        settings.runtime_access_secret,
        ttl_seconds=settings.runtime_access_ttl_seconds,
        subject=hashlib.sha256(f"{session.platform_id}:{session.external_user_id}".encode()).hexdigest()
        if session.platform_id else session.external_user_id,
    )
    now = _now()
    if access_mode == "http":
        return {
            "session_no": session.session_no,
            "instance_no": instance.instance_no,
            "kind": "web",
            "url": build_web_url(instance.id, token, node_name, getattr(instance, "access_path", None)),
            "expires_at": now + timedelta(seconds=settings.runtime_access_ttl_seconds),
        }
    return {
        "session_no": session.session_no,
        "instance_no": instance.instance_no,
        "kind": "desktop",
        "url": build_vnc_url(instance.id, token, node_name),
        "expires_at": now + timedelta(seconds=settings.runtime_access_ttl_seconds),
    }


def instance_logs(
    db: Session, session_no: str, *, instance_no: str | None = None, tail: int = 200
) -> dict[str, object]:
    session = get_session_row(db, session_no)
    instance = _pick_instance(db, session, instance_no)
    try:
        payload = agent_read_logs(str(instance.id), tail=tail, endpoint=_agent_endpoint(db, instance))
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc
    return {
        "session_no": session.session_no,
        "instance_no": instance.instance_no,
        "exists": bool(payload.get("exists", False)),
        "content": payload.get("content", ""),
        "size": int(payload.get("size") or 0),
        "truncated": bool(payload.get("truncated", False)),
    }


# ---------------------------------------------------------------------------
# 工作区文件（转发到实例所在节点的 Agent）
# ---------------------------------------------------------------------------


def _instance_for_files(db: Session, session_no: str, instance_no: str | None) -> Instance:
    session = get_session_row(db, session_no)
    return _pick_instance(db, session, instance_no)


def instance_files(
    db: Session, session_no: str, *, instance_no: str | None = None, path: str = ""
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_list_files(str(instance.id), path=path, endpoint=_agent_endpoint(db, instance))
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_content(
    db: Session, session_no: str, *, instance_no: str | None = None, path: str
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_read_file_content(str(instance.id), path=path, endpoint=_agent_endpoint(db, instance))
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_write(
    db: Session,
    session_no: str,
    *,
    instance_no: str | None,
    path: str,
    content: str,
    expected_sha256: str | None = None,
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_write_file_content(
            str(instance.id),
            path=path,
            content=content,
            expected_sha256=expected_sha256,
            endpoint=_agent_endpoint(db, instance),
        )
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_mkdir(
    db: Session, session_no: str, *, instance_no: str | None, path: str
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_make_directory(str(instance.id), path=path, endpoint=_agent_endpoint(db, instance))
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_new(
    db: Session, session_no: str, *, instance_no: str | None, path: str, content: str = ""
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_create_file(
            str(instance.id), path=path, content=content, endpoint=_agent_endpoint(db, instance)
        )
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_rename(
    db: Session, session_no: str, *, instance_no: str | None, path: str, new_name: str
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_rename_path(
            str(instance.id), path=path, new_name=new_name, endpoint=_agent_endpoint(db, instance)
        )
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_delete(
    db: Session,
    session_no: str,
    *,
    instance_no: str | None,
    path: str = "",
    recursive: bool = False,
) -> None:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        agent_delete_path(
            str(instance.id),
            path=path,
            recursive=recursive,
            endpoint=_agent_endpoint(db, instance),
        )
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_upload(
    db: Session,
    session_no: str,
    *,
    instance_no: str | None,
    dir_path: str,
    filename: str,
    data: bytes,
    overwrite: bool = False,
) -> dict[str, object]:
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return agent_upload_file(
            str(instance.id),
            dir_path=dir_path,
            filename=filename,
            data=data,
            overwrite=overwrite,
            endpoint=_agent_endpoint(db, instance),
        )
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc


def instance_file_assemble(db: Session, session_no: str, *, instance_no: str | None,
                           dir_path: str, upload_id: str, filename: str, count: int, size: int):
    from .runtime_agent_client import assemble_upload
    instance = _instance_for_files(db, session_no, instance_no)
    try:
        return assemble_upload(str(instance.id), dir_path=dir_path, upload_id=upload_id, filename=filename,
                               count=count, size=size, endpoint=_agent_endpoint(db, instance))
    except RuntimeAgentError as exc:
        raise SessionError(str(exc), status_code=exc.status_code) from exc
