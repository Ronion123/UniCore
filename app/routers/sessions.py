"""会话 / 实例生命周期管理 API（批 2 内部接口）。

批 3 会加业务平台入口 ``/api/v1/sessions``（RS256 验签、模板授权）；本组接口
供管理端与调试使用。

- ``POST   /runtime/sessions``                 创建会话（queued，由调度器派发）
- ``GET    /runtime/sessions``                 列表
- ``GET    /runtime/sessions/{no}``            详情（含实例）
- ``POST   /runtime/sessions/{no}/start|stop|restart``
- ``DELETE /runtime/sessions/{no}?purge_workspace=false``
- ``POST   /runtime/sessions/{no}/access``     签发桌面访问票据
- ``GET    /runtime/sessions/{no}/logs``       代理读取容器日志
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi import File as FileField, Form, UploadFile
from fastapi.responses import Response as FastAPIResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Instance, Session as SessionRow, WorkshopSave, WorkshopTask
from ..runtime_platforms import PlatformQuotaError
from ..runtime_quota import QuotaExceeded
from ..runtime_sessions import (
    SessionError,
    create_session,
    delete_session,
    get_session_row,
    instance_file_content,
    instance_file_assemble,
    instance_file_delete,
    instance_file_mkdir,
    instance_file_new,
    instance_file_rename,
    instance_file_upload,
    instance_file_write,
    instance_files,
    instance_logs,
    issue_access,
    restart_session,
    session_instances,
    start_session,
    stop_session,
)
from ..schemas import (
    AccessOut,
    InstanceOut,
    LogsOut,
    SessionCreateIn,
    SessionListOut,
    SessionOut,
)

router = APIRouter(prefix="/runtime/sessions", tags=["sessions"], dependencies=[Depends(require_admin)])


def _session_out(db: Session, session: SessionRow) -> SessionOut:
    instances = session_instances(db, session)
    return SessionOut(
        session_no=session.session_no,
        name=session.name,
        external_user_id=session.external_user_id,
        external_ref=session.external_ref or {},
        template_code=session.template_code,
        status=session.status,
        ttl_seconds=session.ttl_seconds,
        expires_at=session.expires_at,
        created_at=session.created_at,
        closed_at=session.closed_at,
        closed_reason=session.closed_reason,
        instances=[InstanceOut.model_validate(row) for row in instances],
    )


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, QuotaExceeded):
        return HTTPException(exc.status_code, exc.detail())
    if isinstance(exc, PlatformQuotaError):
        return HTTPException(exc.status_code, exc.detail())
    return HTTPException(getattr(exc, "status_code", 400), str(exc))


def _lock_workshop_session(db: Session, session_no: str) -> None:
    session = get_session_row(db, session_no)
    if session.platform_id is not None or not (session.external_ref or {}).get("workshop_task_id"):
        return
    task = db.scalar(select(WorkshopTask).where(WorkshopTask.session_id == session.id).with_for_update())
    if task and db.scalar(select(WorkshopSave.id).where(
        WorkshopSave.task_id == task.id, WorkshopSave.status.in_(("queued", "stopping", "saving", "pushing"))
    )):
        raise SessionError("定制环境正在保存，请等待完成", status_code=409)


@router.post("", response_model=SessionOut, status_code=201)
def create_session_endpoint(body: SessionCreateIn, db: Session = Depends(get_db)):
    try:
        session, _instances = create_session(
            db,
            name=body.name,
            external_user_id=body.external_user_id,
            image_version_id=body.image_version_id,
            resource_profile_id=body.resource_profile_id,
            template_code=body.template_code,
            external_ref=body.external_ref,
            runtime_class=body.runtime_class,
            cpu=body.cpu,
            memory_mb=body.memory_mb,
            ttl_minutes=body.ttl_minutes,
            actor="admin",
        )
        db.commit()
    except (SessionError, QuotaExceeded) as exc:
        db.rollback()
        raise _error(exc) from exc
    except Exception:
        db.rollback()
        raise
    db.refresh(session)
    return _session_out(db, session)


@router.get("", response_model=SessionListOut)
def list_sessions_endpoint(
    status: str | None = None,
    external_user_id: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(SessionRow).where(SessionRow.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(SessionRow).where(SessionRow.deleted_at.is_(None))
    if status:
        stmt = stmt.where(SessionRow.status == status)
        count_stmt = count_stmt.where(SessionRow.status == status)
    if external_user_id:
        stmt = stmt.where(SessionRow.external_user_id == external_user_id)
        count_stmt = count_stmt.where(SessionRow.external_user_id == external_user_id)
    total = int(db.scalar(count_stmt) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(SessionRow.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
    )
    return SessionListOut(items=[_session_out(db, row) for row in rows], total=total)


@router.get("/{session_no}", response_model=SessionOut)
def get_session_endpoint(session_no: str, db: Session = Depends(get_db)):
    try:
        session = get_session_row(db, session_no)
    except SessionError as exc:
        raise _error(exc) from exc
    return _session_out(db, session)


@router.post("/{session_no}/start", response_model=SessionOut)
def start_session_endpoint(session_no: str, db: Session = Depends(get_db)):
    try:
        _lock_workshop_session(db, session_no)
        session = start_session(db, session_no, actor="admin")
    except (SessionError, QuotaExceeded) as exc:
        db.rollback()
        raise _error(exc) from exc
    return _session_out(db, session)


@router.post("/{session_no}/stop", response_model=SessionOut)
def stop_session_endpoint(session_no: str, db: Session = Depends(get_db)):
    try:
        _lock_workshop_session(db, session_no)
        session = stop_session(db, session_no, actor="admin")
    except SessionError as exc:
        db.rollback()
        raise _error(exc) from exc
    return _session_out(db, session)


@router.post("/{session_no}/restart", response_model=SessionOut)
def restart_session_endpoint(session_no: str, db: Session = Depends(get_db)):
    try:
        _lock_workshop_session(db, session_no)
        session = restart_session(db, session_no, actor="admin")
    except SessionError as exc:
        db.rollback()
        raise _error(exc) from exc
    return _session_out(db, session)


@router.delete("/{session_no}", status_code=204)
def delete_session_endpoint(
    session_no: str,
    purge_workspace: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    try:
        _lock_workshop_session(db, session_no)
        delete_session(db, session_no, purge_workspace=purge_workspace, actor="admin")
    except SessionError as exc:
        db.rollback()
        raise _error(exc) from exc
    return Response(status_code=204)


@router.post("/{session_no}/access", response_model=AccessOut)
def access_session_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    try:
        payload = issue_access(db, session_no, instance_no=instance_no)
    except SessionError as exc:
        raise _error(exc) from exc
    return AccessOut.model_validate(payload)


@router.get("/{session_no}/logs", response_model=LogsOut)
def logs_session_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    tail: int = Query(default=200, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    try:
        payload = instance_logs(db, session_no, instance_no=instance_no, tail=tail)
    except SessionError as exc:
        raise _error(exc) from exc
    return LogsOut.model_validate(payload)


# ---------------------------------------------------------------------------
# 工作区文件（管理端转发到实例所在节点的 Agent）
# ---------------------------------------------------------------------------


@router.get("/{session_no}/files")
def files_list_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(default=""),
    db: Session = Depends(get_db),
):
    try:
        return instance_files(db, session_no, instance_no=instance_no, path=path)
    except SessionError as exc:
        raise _error(exc) from exc


@router.get("/{session_no}/files/content")
def files_content_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        return instance_file_content(db, session_no, instance_no=instance_no, path=path)
    except SessionError as exc:
        raise _error(exc) from exc


@router.put("/{session_no}/files/content")
def files_write_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(...),
    content: str = Form(...),
    expected_sha256: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    try:
        return instance_file_write(
            db, session_no, instance_no=instance_no, path=path, content=content,
            expected_sha256=expected_sha256,
        )
    except SessionError as exc:
        raise _error(exc) from exc


@router.post("/{session_no}/files/mkdir")
def files_mkdir_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        return instance_file_mkdir(db, session_no, instance_no=instance_no, path=path)
    except SessionError as exc:
        raise _error(exc) from exc


@router.post("/{session_no}/files/new")
def files_new_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(...),
    content: str = Form(default=""),
    db: Session = Depends(get_db),
):
    try:
        return instance_file_new(db, session_no, instance_no=instance_no, path=path, content=content)
    except SessionError as exc:
        raise _error(exc) from exc


@router.post("/{session_no}/files/rename")
def files_rename_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(...),
    new_name: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        return instance_file_rename(db, session_no, instance_no=instance_no, path=path, new_name=new_name)
    except SessionError as exc:
        raise _error(exc) from exc


@router.delete("/{session_no}/files", status_code=204)
def files_delete_endpoint(
    session_no: str,
    instance_no: str | None = Query(default=None),
    path: str = Query(default=""),
    recursive: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    try:
        instance_file_delete(db, session_no, instance_no=instance_no, path=path, recursive=recursive)
    except SessionError as exc:
        raise _error(exc) from exc
    return Response(status_code=204)


@router.post("/{session_no}/files/upload")
def files_upload_endpoint(
    session_no: str,
    file: UploadFile = FileField(...),
    instance_no: str | None = Form(default=None),
    dir_path: str = Form(default=""),
    overwrite: bool = Form(default=False),
    db: Session = Depends(get_db),
):
    try:
        data = file.file.read()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"读取上传文件失败：{exc}") from exc
    try:
        return instance_file_upload(
            db, session_no, instance_no=instance_no, dir_path=dir_path,
            filename=file.filename or "unnamed", data=data, overwrite=overwrite,
        )
    except SessionError as exc:
        raise _error(exc) from exc


@router.post("/{session_no}/files/assemble")
def files_assemble_endpoint(session_no: str, instance_no: str | None = Form(default=None),
                            dir_path: str = Form(default=""), upload_id: str = Form(...),
                            filename: str = Form(...), count: int = Form(...), size: int = Form(...),
                            db: Session = Depends(get_db)):
    try:
        return instance_file_assemble(db, session_no, instance_no=instance_no, dir_path=dir_path,
                                      upload_id=upload_id, filename=filename, count=count, size=size)
    except SessionError as exc:
        raise _error(exc) from exc
