"""Interactive customization based on approved, immutable template releases."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..image_policy import admit
from ..models import Image, ImageVersion, Registry, Session as SessionRow, Template, TemplateRelease, WorkshopSave, WorkshopTask
from ..registry_security import PolicyError, host, repository
from ..runtime_builds import validate_tag, validate_version
from ..runtime_platforms import request_hash
from ..runtime_quota import QuotaExceeded
from ..runtime_sessions import SessionError, create_session, delete_session, issue_access, session_instances
from ..runtime_templates import TemplateError, create_release, create_template, publish_release, resolve_release
from .sessions import _session_out

router = APIRouter(prefix="/runtime/workshop", tags=["workshop"], dependencies=[Depends(require_admin)])

# Explicit allowlist prevents arbitrary published images from becoming installer environments.
BASES = {
    "ubuntu-2204-vnc": "sha256:70de4658cf46b048fd772220558ebf2082e86a52466876b28e67688941f35659",
    "ros2-humble-classic-vnc": "sha256:4292810df0c83403d6e713facaac9f272c1f55e22bcfdff10afa86c3c198aa0c",
    "ros2-humble-harmonic-vnc": "sha256:5b2510ec139d6e95d44a470337fd13488e33fd8a1af9ea17258a0ca732a4b336",
    "ros2-humble-mujoco-vnc": "sha256:730e602fcb51fd1af195588785b9325bc02de85be9ed9b873e7dd174846bc18e",
    "code-server": "sha256:59680fe0ff95f2c3d5206346503be0cf9b8708021dc667756671c48abbd5f0f8",
}


class CreateTask(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    base_code: str = Field(min_length=1, max_length=120)
    ttl_minutes: int = Field(default=120, ge=5, le=480)


class SaveTask(BaseModel):
    image_name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=2000)
    confirmed: bool
    repository_name: str | None = Field(default=None, max_length=63)


ACTIVE_SAVES = ("queued", "stopping", "saving", "pushing")


def _save_out(save: WorkshopSave) -> dict:
    return {"id": str(save.id), "task_id": str(save.task_id), "status": save.status,
            "image_name": save.image_name, "version": save.version, "error": save.error,
            "digest": save.digest, "image_version_id": str(save.image_version_id) if save.image_version_id else None,
            "created_at": save.created_at, "finished_at": save.finished_at,
            "validation_session_id": str(save.validation_session_id) if save.validation_session_id else None,
            "validation_confirmed_at": save.validation_confirmed_at,
            "template_id": str(save.template_id) if save.template_id else None,
            "template_release_id": str(save.template_release_id) if save.template_release_id else None}


def _base(db: Session, code: str):
    if code not in BASES and not db.scalar(
        select(WorkshopSave.id).join(Template, Template.id == WorkshopSave.template_id).where(
            Template.code == code, WorkshopSave.status == "succeeded",
            WorkshopSave.validation_confirmed_at.is_not(None))
    ):
        raise HTTPException(403, "该环境未开放定制")
    try:
        template, release = resolve_release(db, template_code=code)
        version = db.get(ImageVersion, release.image_version_id)
        approved = code in BASES and release.image_digest == BASES[code]
        if not approved:
            approved = db.scalar(select(WorkshopSave.id).where(
                WorkshopSave.template_release_id == release.id,
                WorkshopSave.image_version_id == release.image_version_id,
                WorkshopSave.status == "succeeded",
                WorkshopSave.validation_confirmed_at.is_not(None),
            )) is not None
        if (not approved or not version or version.digest != release.image_digest
                or release.access_mode not in ("vnc", "http")):
            raise HTTPException(409, "基础环境版本未通过定制验证")
        admit(db, version, release=release)
        return template, release
    except (TemplateError, PolicyError) as exc:
        raise HTTPException(getattr(exc, "status_code", 403), str(exc)) from exc


def _parent_save(db: Session, task: WorkshopTask):
    return db.scalar(select(WorkshopSave).where(
        WorkshopSave.template_release_id == task.base_release_id,
        WorkshopSave.image_version_id == task.base_image_version_id,
        WorkshopSave.status == "succeeded", WorkshopSave.validation_confirmed_at.is_not(None)))


def _legacy_repository(repo: str | None, project: str | None) -> bool:
    if not repo or not project:
        return False
    prefix = project + "/workshop/"
    return repo.startswith(prefix) and re.fullmatch(r"[0-9a-f]{32}", repo[len(prefix):]) is not None


def _new_repository(db: Session, registry: Registry, slug: str) -> str:
    if not re.fullmatch(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", slug) or len(slug) > 63:
        raise HTTPException(422, "仓库名称需要小写英文字母、数字及分隔符，最长 63 位")
    repo = repository(f"{registry.project}/workshop/{slug}", registry.project)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(registry.endpoint) + ":" + repo})
    if (db.scalar(select(ImageVersion.id).where(ImageVersion.registry_id == registry.id,
                                                 ImageVersion.repository == repo))
            or db.scalar(select(WorkshopSave.id).where(WorkshopSave.registry_id == registry.id,
                                                        WorkshopSave.repository == repo,
                                                        WorkshopSave.status.in_(ACTIVE_SAVES)))):
        raise HTTPException(409, "仓库名称已被使用，请换一个名称")
    return repo


def _out(db: Session, task: WorkshopTask) -> dict:
    session = db.get(SessionRow, task.session_id)
    base_version = db.get(ImageVersion, task.base_image_version_id)
    base_release = db.get(TemplateRelease, task.base_release_id)
    base_image = db.get(Image, base_version.image_id) if base_version else None
    parent_save = _parent_save(db, task)
    base_registry = db.get(Registry, base_version.registry_id) if base_version and base_version.registry_id else None
    saves = db.scalars(select(WorkshopSave).where(WorkshopSave.task_id == task.id)
                       .order_by(WorkshopSave.created_at.desc()).limit(10)).all()
    result = {
        "id": str(task.id), "name": task.name, "base_release_id": str(task.base_release_id),
        "base_digest": task.base_digest, "created_at": task.created_at,
        "base_image_name": base_image.name if base_image else "",
        "base_version": base_release.version if base_release else "",
        "base_repository": base_version.repository if base_version else None,
        "base_is_workshop": parent_save is not None,
        "base_legacy_repository": bool(parent_save and base_registry and
                                       _legacy_repository(base_version.repository, base_registry.project)),
        "closed_at": task.closed_at, "session": _session_out(db, session).model_dump(mode="json"),
        "saves": [_save_out(row) for row in saves],
    }
    for item, save in zip(result["saves"], saves):
        validation = db.get(SessionRow, save.validation_session_id) if save.validation_session_id else None
        item["validation_session"] = _session_out(db, validation).model_dump(mode="json") if validation else None
    return result


def _get(db: Session, task_id: uuid.UUID, *, lock: bool = False) -> WorkshopTask:
    stmt = select(WorkshopTask).where(WorkshopTask.id == task_id)
    task = db.scalar(stmt.with_for_update() if lock else stmt)
    if task is None:
        raise HTTPException(404, "定制任务不存在")
    return task


@router.get("/bases")
def bases(db: Session = Depends(get_db)):
    items = []
    published = db.scalars(select(Template.code).join(WorkshopSave, WorkshopSave.template_id == Template.id)
                           .where(WorkshopSave.status == "succeeded",
                                  WorkshopSave.validation_confirmed_at.is_not(None)).distinct()).all()
    for code in dict.fromkeys([*BASES, *published]):
        try:
            template, release = _base(db, code)
        except HTTPException:
            continue
        items.append({"code": code, "name": template.name, "release_id": str(release.id),
                      "version": release.version, "cpu": release.cpu, "memory_mb": release.memory_mb,
                      "access_mode": release.access_mode, "is_workshop": code not in BASES})
    return {"items": items, "total": len(items)}


@router.get("/tasks")
def tasks(db: Session = Depends(get_db)):
    rows = db.scalars(select(WorkshopTask).order_by(WorkshopTask.created_at.desc()).limit(200)).all()
    return {"items": [_out(db, row) for row in rows], "total": len(rows)}


@router.post("/tasks", status_code=201)
def create_task(body: CreateTask, key: str = Header(alias="Idempotency-Key"), db: Session = Depends(get_db)):
    key = key.strip()
    name = body.name.strip()
    if not key or len(key) > 200 or not name:
        raise HTTPException(422, "名称和幂等键不能为空，幂等键最长 200 字符")
    digest = request_hash({"name": name, "base_code": body.base_code, "ttl_minutes": body.ttl_minutes})
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:create:" + key})
    previous = db.scalar(select(WorkshopTask).where(WorkshopTask.request_key == key))
    if previous:
        if previous.request_hash != digest:
            raise HTTPException(409, "幂等键已用于其他请求")
        return _out(db, previous)
    template, release = _base(db, body.base_code)
    task_id = uuid.uuid4()
    try:
        session, _ = create_session(db, name=name, external_user_id="workshop-" + task_id.hex,
                                    template_release_id=release.id, ttl_minutes=body.ttl_minutes,
                                    external_ref={"workshop_task_id": str(task_id)}, actor="admin")
        task = WorkshopTask(id=task_id, name=name, request_key=key, request_hash=digest,
                            base_template_id=template.id, base_release_id=release.id,
                            base_image_version_id=release.image_version_id, base_digest=release.image_digest,
                            session_id=session.id)
        db.add(task)
        db.commit()
        return _out(db, task)
    except (SessionError, QuotaExceeded, PolicyError) as exc:
        db.rollback()
        raise HTTPException(getattr(exc, "status_code", 400), str(exc)) from exc


@router.get("/tasks/{task_id}")
def task_detail(task_id: uuid.UUID, db: Session = Depends(get_db)):
    return _out(db, _get(db, task_id))


@router.post("/tasks/{task_id}/access")
def access(task_id: uuid.UUID, db: Session = Depends(get_db)):
    task = _get(db, task_id)
    if task.closed_at:
        raise HTTPException(409, "定制任务已结束")
    session = db.get(SessionRow, task.session_id)
    try:
        return issue_access(db, session.session_no)
    except SessionError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/tasks/{task_id}/saves", status_code=202)
def save_task(task_id: uuid.UUID, body: SaveTask, key: str = Header(alias="Idempotency-Key"),
              db: Session = Depends(get_db)):
    from ..config import settings
    key = key.strip()
    if not key or len(key) > 200 or not body.image_name.strip():
        raise HTTPException(422, "镜像名称和幂等键不能为空")
    if not body.confirmed:
        raise HTTPException(422, "请先确认工作区不包含在镜像中并检查个人数据")
    if settings.runtime_multi_node:
        raise HTTPException(409, "当前仅支持单节点定制")
    try:
        version = validate_version(body.version)
        tag = validate_tag(version)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    payload_hash = request_hash({"task": str(task_id), **body.model_dump()})
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:save:" + key})
    old = db.scalar(select(WorkshopSave).where(WorkshopSave.request_key == key))
    if old:
        if old.request_hash != payload_hash:
            raise HTTPException(409, "幂等键已用于其他保存请求")
        return _save_out(old)
    task = _get(db, task_id, lock=True)
    if task.closed_at:
        raise HTTPException(409, "定制任务已结束")
    if db.scalar(select(WorkshopSave.id).where(WorkshopSave.task_id == task.id,
                                               WorkshopSave.status.in_(ACTIVE_SAVES))):
        raise HTTPException(409, "已有保存任务进行中")
    session = db.get(SessionRow, task.session_id)
    instances = session_instances(db, session)
    if len(instances) != 1 or instances[0].status not in ("running", "stopped"):
        raise HTTPException(409, "定制实例尚未就绪")
    base = db.get(ImageVersion, task.base_image_version_id)
    parent = _parent_save(db, task)
    registry = db.scalar(select(Registry).where(Registry.workshop_default.is_(True)).with_for_update()) if not parent else None
    if not registry:
        registry = db.get(Registry, base.registry_id, with_for_update=True) if base and base.registry_id else None
    if not registry or registry.status != "active" or registry.type != "harbor" or not registry.project:
        raise HTTPException(409, "基础环境所属 Harbor 不可用")
    base_image = db.get(Image, base.image_id)
    image_name = body.image_name.strip()
    if parent:
        if not base_image or image_name != base_image.name:
            raise HTTPException(409, "升级已有环境时请保留原镜像名称")
        old_repo = repository(base.repository or "", registry.project)
        if body.repository_name and _legacy_repository(old_repo, registry.project):
            repo = _new_repository(db, registry, body.repository_name.strip())
        elif body.repository_name and body.repository_name.strip() != old_repo.rsplit("/", 1)[-1]:
            raise HTTPException(422, "已有命名仓库不能通过升级更换路径")
        else:
            repo = old_repo
        if db.scalar(select(ImageVersion.id).where(ImageVersion.image_id == base.image_id,
                                                   ImageVersion.version == version)):
            raise HTTPException(409, "镜像版本号已存在")
        if db.scalar(select(TemplateRelease.id).where(TemplateRelease.template_id == task.base_template_id,
                                                       TemplateRelease.version == version)):
            raise HTTPException(409, "模板版本号已存在")
    else:
        if db.scalar(select(Image.id).where(func.lower(Image.name) == image_name.lower(),
                                           Image.deleted_at.is_(None))):
            raise HTTPException(409, "镜像名称已存在，请使用新名称")
        repo = _new_repository(db, registry, (body.repository_name or image_name).strip())
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(registry.endpoint) + ":" + repo})
    save = WorkshopSave(id=uuid.uuid4(), task_id=task.id, request_key=key, request_hash=payload_hash,
                        registry_id=registry.id, repository=repo, tag=tag, version=version,
                        image_name=image_name, description=body.description.strip() or None,
                        status="queued")
    instances[0].ttl_paused = True
    db.add(save)
    db.commit()
    return _save_out(save)


def _save(db: Session, task_id: uuid.UUID, save_id: uuid.UUID) -> WorkshopSave:
    _get(db, task_id, lock=True)
    row = db.scalar(select(WorkshopSave).where(WorkshopSave.id == save_id,
                                               WorkshopSave.task_id == task_id).with_for_update())
    if row is None:
        raise HTTPException(404, "保存记录不存在")
    if row.status != "succeeded" or not row.image_version_id:
        raise HTTPException(409, "镜像尚未保存成功")
    return row


@router.post("/tasks/{task_id}/saves/{save_id}/validate", status_code=202)
def validate_save(task_id: uuid.UUID, save_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _save(db, task_id, save_id)
    if row.validation_session_id:
        session = db.get(SessionRow, row.validation_session_id)
        if session and session.status not in ("closed", "failed", "expired"):
            return _session_out(db, session)
    task = _get(db, task_id)
    base = db.get(TemplateRelease, task.base_release_id)
    if not base or base.status != "published" or base.access_mode not in ("vnc", "http"):
        raise HTTPException(409, "基础模板已停用或不支持交互验证")
    version = db.get(ImageVersion, row.image_version_id)
    image = db.get(Image, version.image_id) if version else None
    if not version or not image or version.status not in ("draft", "published"):
        raise HTTPException(409, "保存的镜像不可用")
    try:
        admit(db, db.get(ImageVersion, base.image_version_id), release=base)
        admit(db, version, publishing=True)
        # Existing scheduler only runs published images. Business platforms cannot
        # discover this image until a separate template is published and granted.
        version.status, version.published_at = "published", datetime.now(timezone.utc)
        image.status = "published"
        db.flush()
        session, _ = create_session(
            db, name="验证 · " + row.image_name, external_user_id="ws-verify-" + row.id.hex,
            image_version_id=version.id, validation_release_id=base.id,
            runtime_class=base.runtime_class, cpu=base.cpu,
            memory_mb=base.memory_mb, ttl_minutes=30,
            external_ref={"workshop_validation": str(row.id)}, actor="admin",
        )
        row.validation_session_id = session.id
        row.validation_confirmed_at = None
        db.commit()
        return _session_out(db, session)
    except (SessionError, QuotaExceeded, PolicyError) as exc:
        db.rollback()
        raise HTTPException(getattr(exc, "status_code", 400), str(exc)) from exc


@router.post("/tasks/{task_id}/saves/{save_id}/validation-access")
def validation_access(task_id: uuid.UUID, save_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _save(db, task_id, save_id)
    session = db.get(SessionRow, row.validation_session_id) if row.validation_session_id else None
    if not session:
        raise HTTPException(409, "尚未创建验证环境")
    try:
        return issue_access(db, session.session_no)
    except SessionError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


class ConfirmValidation(BaseModel):
    confirmed: bool


@router.post("/tasks/{task_id}/saves/{save_id}/confirm")
def confirm_validation(task_id: uuid.UUID, save_id: uuid.UUID, body: ConfirmValidation,
                       db: Session = Depends(get_db)):
    row = _save(db, task_id, save_id)
    if not body.confirmed:
        raise HTTPException(422, "请确认桌面、软件及工作区已验证")
    session = db.get(SessionRow, row.validation_session_id) if row.validation_session_id else None
    if not session or session.status != "active" or not any(
        i.status == "running" for i in session_instances(db, session)
    ):
        raise HTTPException(409, "验证实例尚未运行")
    row.validation_confirmed_at = datetime.now(timezone.utc)
    db.commit()
    return _save_out(row)


@router.post("/tasks/{task_id}/saves/{save_id}/publish")
def publish_template(task_id: uuid.UUID, save_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _save(db, task_id, save_id)
    if row.template_release_id:
        return _save_out(row)
    if not row.validation_confirmed_at:
        raise HTTPException(409, "请先验证并确认新环境")
    task = _get(db, task_id)
    base = db.get(TemplateRelease, task.base_release_id)
    version = db.get(ImageVersion, row.image_version_id)
    try:
        admit(db, version)
        parent = _parent_save(db, task)
        if parent:
            template = db.get(Template, task.base_template_id)
            if not template or template.deleted_at or template.status != "published":
                raise TemplateError("原模板不可用", status_code=409)
        else:
            template = create_template(db, code="workshop-" + row.id.hex, name=row.image_name,
                                       description=row.description, actor="admin")
            db.flush()
        release = create_release(
            db, template.id, version=row.version, image_version_id=version.id,
            cpu=base.cpu, memory_mb=base.memory_mb, runtime_class=base.runtime_class,
            access_mode=base.access_mode, access_port=base.access_port, access_path=base.access_path,
            mount_path=base.mount_path, command=base.command, env=base.env,
            probe_path=base.probe_path, probe_timeout_seconds=base.probe_timeout_seconds,
            allow_reset=base.allow_reset, notes=row.description, actor="admin",
        )
        db.flush()
        publish_release(db, release.id)
        row.template_id, row.template_release_id = template.id, release.id
        db.commit()
        return _save_out(row)
    except (TemplateError, PolicyError) as exc:
        db.rollback()
        raise HTTPException(getattr(exc, "status_code", 400), str(exc)) from exc


@router.delete("/tasks/{task_id}")
def close(task_id: uuid.UUID, db: Session = Depends(get_db)):
    task = _get(db, task_id, lock=True)
    if db.scalar(select(WorkshopSave.id).where(WorkshopSave.task_id == task.id,
                                               WorkshopSave.status.in_(ACTIVE_SAVES))):
        raise HTTPException(409, "保存进行中，不能结束任务")
    if not task.closed_at:
        session = db.get(SessionRow, task.session_id)
        try:
            if session.status != "closed":
                delete_session(db, session.session_no, purge_workspace=False, actor="admin", commit=False)
            task.closed_at = datetime.now(timezone.utc)
            db.commit()
        except SessionError as exc:
            db.rollback()
            raise HTTPException(exc.status_code, str(exc)) from exc
    return _out(db, task)
