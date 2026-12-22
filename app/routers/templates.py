"""环境模板管理 API（批 3，管理端）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Template
from ..runtime_templates import (
    TemplateError,
    authorize,
    create_release,
    create_template,
    delete_template,
    disable_release,
    get_template,
    list_authorizations,
    list_releases,
    list_templates,
    publish_release,
    revoke_authorization,
)
from ..schemas import (
    TemplateAuthorizationOut,
    TemplateAuthorizeIn,
    TemplateCreateIn,
    TemplateListOut,
    TemplateOut,
    TemplateReleaseCreateIn,
    TemplateReleaseOut,
    TemplateUpdateIn,
)

router = APIRouter(prefix="/runtime", tags=["templates"], dependencies=[Depends(require_admin)])


def _release_out(row) -> TemplateReleaseOut:
    return TemplateReleaseOut.model_validate(row)


def _template_out(db: Session, template: Template) -> TemplateOut:
    releases = list_releases(db, template.id)
    latest = max((row for row in releases if row.status == "published"),
                 key=lambda row: row.published_at or row.created_at, default=None)
    auths = list_authorizations(db, template.id)
    return TemplateOut(
        id=template.id,
        code=template.code,
        name=template.name,
        description=template.description,
        runtime_type=template.runtime_type,
        status=template.status,
        created_at=template.created_at,
        updated_at=template.updated_at,
        releases=[_release_out(row) for row in releases],
        latest_release=_release_out(latest) if latest is not None else None,
        authorized_platform_ids=[row.platform_id for row in auths],
    )


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, TemplateError):
        return HTTPException(exc.status_code, str(exc))
    return HTTPException(getattr(exc, "status_code", 400), str(exc))


@router.get("/templates", response_model=TemplateListOut)
def list_templates_endpoint(db: Session = Depends(get_db)):
    rows = list_templates(db)
    return TemplateListOut(items=[_template_out(db, row) for row in rows], total=len(rows))


@router.post("/templates", response_model=TemplateOut, status_code=201)
def create_template_endpoint(body: TemplateCreateIn, db: Session = Depends(get_db)):
    try:
        row = create_template(
            db, code=body.code, name=body.name, description=body.description,
            runtime_type=body.runtime_type, actor="admin",
        )
        db.commit()
        db.refresh(row)
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return _template_out(db, row)


@router.get("/templates/{template_id}", response_model=TemplateOut)
def get_template_endpoint(template_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_template(db, template_id)
    except TemplateError as exc:
        raise _err(exc) from exc
    return _template_out(db, row)


@router.patch("/templates/{template_id}", response_model=TemplateOut)
def update_template_endpoint(template_id: uuid.UUID, body: TemplateUpdateIn, db: Session = Depends(get_db)):
    try:
        row = get_template(db, template_id)
    except TemplateError as exc:
        raise _err(exc) from exc
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"]:
        row.name = str(changes["name"]).strip()[:120]
    if "description" in changes:
        value = changes["description"]
        row.description = (value or "").strip() or None if isinstance(value, str) else None
    if "runtime_type" in changes and changes["runtime_type"]:
        row.runtime_type = changes["runtime_type"]
    db.add(row)
    db.commit()
    db.refresh(row)
    return _template_out(db, row)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template_endpoint(template_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        delete_template(db, template_id)
        db.commit()
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return Response(status_code=204)


@router.get("/templates/{template_id}/releases", response_model=list[TemplateReleaseOut])
def list_releases_endpoint(template_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        get_template(db, template_id)
    except TemplateError as exc:
        raise _err(exc) from exc
    return [_release_out(row) for row in list_releases(db, template_id)]


@router.post("/templates/{template_id}/releases", response_model=TemplateReleaseOut, status_code=201)
def create_release_endpoint(
    template_id: uuid.UUID, body: TemplateReleaseCreateIn, db: Session = Depends(get_db)
):
    try:
        row = create_release(
            db,
            template_id,
            version=body.version,
            image_version_id=body.image_version_id,
            cpu=body.cpu,
            memory_mb=body.memory_mb,
            runtime_class=body.runtime_class,
            access_mode=body.access_mode,
            access_port=body.access_port,
            access_path=body.access_path,
            mount_path=body.mount_path,
            command=body.command,
            env=body.env,
            probe_path=body.probe_path,
            probe_timeout_seconds=body.probe_timeout_seconds,
            allow_reset=body.allow_reset,
            notes=body.notes,
            actor="admin",
        )
        db.commit()
        db.refresh(row)
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return _release_out(row)


@router.post("/releases/{release_id}/publish", response_model=TemplateReleaseOut)
def publish_release_endpoint(release_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = publish_release(db, release_id)
        db.commit()
        db.refresh(row)
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return _release_out(row)


@router.post("/releases/{release_id}/disable", response_model=TemplateReleaseOut)
def disable_release_endpoint(release_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = disable_release(db, release_id)
        db.commit()
        db.refresh(row)
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return _release_out(row)


@router.get("/templates/{template_id}/authorizations", response_model=list[TemplateAuthorizationOut])
def list_authorizations_endpoint(template_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        get_template(db, template_id)
    except TemplateError as exc:
        raise _err(exc) from exc
    return [TemplateAuthorizationOut.model_validate(row) for row in list_authorizations(db, template_id)]


@router.post("/templates/{template_id}/authorize", response_model=TemplateAuthorizationOut, status_code=201)
def authorize_endpoint(template_id: uuid.UUID, body: TemplateAuthorizeIn, db: Session = Depends(get_db)):
    try:
        row = authorize(db, template_id, body.platform_id)
        db.commit()
        db.refresh(row)
    except TemplateError as exc:
        db.rollback()
        raise _err(exc) from exc
    return TemplateAuthorizationOut.model_validate(row)


@router.delete("/templates/{template_id}/authorize/{platform_id}", status_code=204)
def revoke_authorization_endpoint(template_id: uuid.UUID, platform_id: uuid.UUID, db: Session = Depends(get_db)):
    revoke_authorization(db, template_id, platform_id)
    db.commit()
    return Response(status_code=204)
