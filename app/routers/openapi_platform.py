"""业务平台开放 API（批 3，``/api/v1``，RS256 验签）。

契约：docs/contracts/unicore-openapi.yaml。
与契约的差异（已同步记录在契约头部）：
- 暂不返回 ``task_no``（无异步任务表；以 ``session_no`` 轮询 + webhook 为准）；
- 不支持 ``POST /sessions/{no}/reset``（A② 再做）；
- 阶段 1 一个会话只创建一个实例（``instances`` 传多个 → 422）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Platform, Session as SessionRow, Template, TemplateRelease
from ..runtime_platforms import (
    PlatformAuth,
    PlatformError,
    PlatformQuotaError,
    authenticate_bearer,
    check_idempotency,
    get_quota_row,
    request_hash,
    save_idempotency,
    snapshot_for_platform,
)
from ..runtime_quota import QuotaExceeded
from ..runtime_sessions import (
    SessionError,
    create_session,
    delete_session,
    get_session_row,
    issue_access,
    restart_session,
    session_instances,
    start_session,
    stop_session,
)
from ..runtime_templates import (
    TemplateError,
    is_authorized,
    list_releases,
    list_templates,
    resolve_release,
)
from ..schemas import (
    PlatformAccessEntry,
    PlatformAccessOut,
    PlatformAvailabilityOut,
    PlatformAvailabilityTemplate,
    PlatformDeleteOut,
    PlatformInstanceOut,
    PlatformSessionAccepted,
    PlatformSessionCreateIn,
    PlatformSessionOut,
    PlatformTemplateListOut,
    PlatformTemplateOut,
    PlatformTemplateReleaseOut,
)

router = APIRouter(tags=["platform-open-api"])

_SESSION_STATUS = {
    "pending": "PENDING",
    "active": "ACTIVE",
    "closed": "CLOSED",
    "expired": "EXPIRED",
    "failed": "FAILED",
}
_INSTANCE_STATUS = {
    "queued": "CREATING",
    "scheduling": "CREATING",
    "creating": "CREATING",
    "starting": "CREATING",
    "running": "RUNNING",
    "stopping": "STOPPED",
    "stopped": "STOPPED",
    "paused": "PAUSED",
    "failed": "FAILED",
    "expired": "EXPIRED",
    "deleted": "DELETED",
}


def _err(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code, detail={"code": code, "message": message})


def _map_exc(exc: Exception) -> HTTPException:
    if isinstance(exc, PlatformQuotaError):
        return HTTPException(exc.status_code, detail=exc.detail())
    if isinstance(exc, QuotaExceeded):
        return HTTPException(
            429,
            detail={
                "code": "UC-4290",
                "reason": exc.code,
                "message": exc.message,
                "used": exc.used,
                "limit": exc.limit,
            },
        )
    if isinstance(exc, PlatformError):
        return _err(exc.status_code, exc.code or "UC-4010", str(exc))
    if isinstance(exc, (SessionError, TemplateError)):
        return _err(exc.status_code, "UC-4000", str(exc))
    return _err(getattr(exc, "status_code", 500), "UC-5000", str(exc))


def require_platform(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> PlatformAuth:
    try:
        return authenticate_bearer(db, authorization)
    except PlatformError as exc:
        raise _err(exc.status_code, exc.code or "UC-4010", str(exc)) from exc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _own_session(db: Session, platform: Platform, session_no: str) -> SessionRow:
    row = db.scalar(
        select(SessionRow).where(
            SessionRow.session_no == session_no,
            SessionRow.platform_id == platform.id,
            SessionRow.deleted_at.is_(None),
        )
    )
    if row is None:
        raise _err(404, "UC-4040", "会话不存在")
    return row


def _session_out(db: Session, session: SessionRow) -> PlatformSessionOut:
    instances = session_instances(db, session)
    return PlatformSessionOut(
        session_no=session.session_no,
        status=_SESSION_STATUS.get(session.status, session.status.upper()),
        session_name=session.name,
        external_user_id=session.external_user_id,
        external_ref=session.external_ref or {},
        template_code=session.template_code,
        ttl_minutes=max(1, session.ttl_seconds // 60),
        created_at=session.created_at,
        expires_at=session.expires_at,
        instances=[
            PlatformInstanceOut(
                instance_no=row.instance_no,
                name=row.name,
                status=_INSTANCE_STATUS.get(row.status, row.status.upper()),
                runtime_type=row.runtime_type,
                cpu_cores=row.cpu,
                memory_mb=row.memory_mb,
                created_at=row.created_at,
                started_at=row.started_at,
            )
            for row in instances
        ],
    )


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------


@router.post("/sessions", response_model=PlatformSessionAccepted, status_code=202)
def create_platform_session(
    body: PlatformSessionCreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    platform = auth.platform
    sub = str(auth.claims.get("sub") or "")
    external_user_id = (body.external_user_id or sub).strip()
    if not external_user_id or external_user_id != sub:
        raise _err(403, "UC-4031", "external_user_id 必须与凭证 sub 一致")
    if body.instances and len(body.instances) > 1:
        raise _err(422, "UC-4220", "阶段 1 一个会话只创建一个实例（多实例编排在 A②）")

    payload = body.model_dump(mode="json")
    payload["external_user_id"] = external_user_id
    payload_hash = request_hash(payload)
    try:
        existing_no = check_idempotency(db, platform.id, idempotency_key or "", payload_hash)
    except PlatformError as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    if existing_no is not None:
        try:
            existing = _own_session(db, platform, existing_no)
        except HTTPException:
            existing = None
        if existing is not None:
            instances = session_instances(db, existing)
            return PlatformSessionAccepted(
                session_no=existing.session_no,
                instance_no=instances[0].instance_no if instances else "",
                status=_SESSION_STATUS.get(existing.status, existing.status.upper()),
            )

    override = body.resource_override
    try:
        session, instances = create_session(
            db,
            name=body.session_name or body.template_code,
            external_user_id=external_user_id,
            template_code=body.template_code,
            platform_id=platform.id,
            external_ref=body.external_ref,
            cpu=int(override.cpu_cores) if override and override.cpu_cores else None,
            memory_mb=override.memory_mb if override else None,
            ttl_minutes=body.ttl_minutes,
            actor=f"platform:{platform.code}",
        )
        save_idempotency(db, platform.id, idempotency_key or "", session.session_no, payload_hash)
        db.commit()
    except (SessionError, TemplateError, PlatformQuotaError, QuotaExceeded, PlatformError) as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(session)
    instance = instances[0]
    return PlatformSessionAccepted(
        session_no=session.session_no,
        instance_no=instance.instance_no,
        status="PENDING",
    )


@router.get("/sessions/{session_no}", response_model=PlatformSessionOut)
def get_platform_session(
    session_no: str,
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    session = _own_session(db, auth.platform, session_no)
    return _session_out(db, session)


@router.post("/sessions/{session_no}/start", response_model=PlatformSessionOut)
def start_platform_session(
    session_no: str,
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    try:
        _own_session(db, auth.platform, session_no)
        session = start_session(db, session_no, actor=f"platform:{auth.platform.code}")
    except HTTPException:
        raise
    except (SessionError, PlatformQuotaError, QuotaExceeded) as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    return _session_out(db, session)


@router.post("/sessions/{session_no}/stop", response_model=PlatformSessionOut)
def stop_platform_session(
    session_no: str,
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    try:
        _own_session(db, auth.platform, session_no)
        session = stop_session(db, session_no, actor=f"platform:{auth.platform.code}")
    except HTTPException:
        raise
    except SessionError as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    return _session_out(db, session)


@router.post("/sessions/{session_no}/restart", response_model=PlatformSessionOut)
def restart_platform_session(
    session_no: str,
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    try:
        _own_session(db, auth.platform, session_no)
        session = restart_session(db, session_no, actor=f"platform:{auth.platform.code}")
    except HTTPException:
        raise
    except SessionError as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    return _session_out(db, session)


@router.delete("/sessions/{session_no}", response_model=PlatformDeleteOut, status_code=202)
def delete_platform_session(
    session_no: str,
    retain_workspace: bool = Query(default=True),
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    try:
        _own_session(db, auth.platform, session_no)
        delete_session(
            db,
            session_no,
            purge_workspace=not retain_workspace,
            actor=f"platform:{auth.platform.code}",
        )
    except HTTPException:
        raise
    except SessionError as exc:
        db.rollback()
        raise _map_exc(exc) from exc
    return PlatformDeleteOut(session_no=session_no, status="CLOSED")


@router.get("/sessions/{session_no}/access", response_model=PlatformAccessOut)
def platform_session_access(
    session_no: str,
    instance_no: str | None = Query(default=None),
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    try:
        _own_session(db, auth.platform, session_no)
        payload = issue_access(db, session_no, instance_no=instance_no)
    except HTTPException:
        raise
    except SessionError as exc:
        raise _map_exc(exc) from exc
    return PlatformAccessOut(
        session_no=session_no,
        entries=[
            PlatformAccessEntry(
                instance_no=str(payload["instance_no"]),
                kind="desktop",
                url=str(payload["url"]),
                ticket_expires_at=payload["expires_at"],
            )
        ],
    )


# ---------------------------------------------------------------------------
# 模板与可用性
# ---------------------------------------------------------------------------


def _published_release(db: Session, template: Template) -> TemplateRelease | None:
    releases = list_releases(db, template.id)
    return next((row for row in releases if row.status == "published"), None)


def _authorized_templates(db: Session, platform: Platform) -> list[tuple[Template, TemplateRelease]]:
    result: list[tuple[Template, TemplateRelease]] = []
    for template in list_templates(db):
        if template.status != "published" or not is_authorized(db, template.id, platform.id):
            continue
        release = _published_release(db, template)
        if release is not None:
            result.append((template, release))
    return result


@router.get("/templates", response_model=PlatformTemplateListOut)
def list_platform_templates(
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    items: list[PlatformTemplateOut] = []
    for template, release in _authorized_templates(db, auth.platform):
        items.append(
            PlatformTemplateOut(
                template_code=template.code,
                template_id=template.id,
                name=template.name,
                description=template.description,
                runtime_type=template.runtime_type,
                version=release.version,
                default_resource=PlatformTemplateReleaseOut(
                    version=release.version,
                    cpu_cores=release.cpu,
                    memory_mb=release.memory_mb,
                    runtime_class=release.runtime_class,
                    allow_reset=release.allow_reset,
                ),
                allow_reset=release.allow_reset,
                access_kinds=["desktop"] if release.runtime_class == "interactive_desktop" else [],
            )
        )
    return PlatformTemplateListOut(items=items, total=len(items))


@router.get("/resources/availability", response_model=PlatformAvailabilityOut)
def platform_availability(
    template_code: str | None = Query(default=None),
    auth: PlatformAuth = Depends(require_platform),
    db: Session = Depends(get_db),
):
    platform = auth.platform
    quota = get_quota_row(db, platform.id)
    snapshot = snapshot_for_platform(db, platform.id)
    max_sessions = quota.max_sessions if quota else 100
    max_desktops = quota.max_desktops if quota else 50
    max_headless = quota.max_headless if quota else 100
    unused = snapshot.sessions < max_sessions if max_sessions else True

    templates: list[PlatformAvailabilityTemplate] = []
    for template, release in _authorized_templates(db, platform):
        if template_code and template.code != template_code:
            continue
        can_create = unused
        reason = None
        if not can_create:
            reason = f"平台并发上限 {max_sessions} 已满"
        elif release.runtime_class == "interactive_desktop" and max_desktops and snapshot.desktops >= max_desktops:
            can_create, reason = False, f"平台桌面并发上限 {max_desktops} 已满"
        elif release.runtime_class != "interactive_desktop" and max_headless and snapshot.headless >= max_headless:
            can_create, reason = False, f"平台无头并发上限 {max_headless} 已满"
        templates.append(
            PlatformAvailabilityTemplate(template_code=template.code, can_create=can_create, reason=reason)
        )
    return PlatformAvailabilityOut(
        templates=templates,
        platform_quota={
            "sessions_used": snapshot.sessions,
            "sessions_max": max_sessions,
            "desktops_used": snapshot.desktops,
            "desktops_max": max_desktops,
            "headless_used": snapshot.headless,
            "headless_max": max_headless,
        },
    )
