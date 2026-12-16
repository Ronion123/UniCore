"""业务平台接入管理 API（批 3，管理端）：平台注册、验签公钥、配额、回调密钥。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Platform
from ..runtime_platforms import (
    PlatformError,
    add_credential,
    create_platform,
    get_platform,
    get_quota_row,
    list_credentials,
    list_platforms,
    revoke_credential,
    rotate_webhook_secret,
    set_platform_quota,
    update_platform,
)
from ..schemas import (
    PlatformCreateIn,
    PlatformCreateOut,
    PlatformCredentialCreateIn,
    PlatformCredentialOut,
    PlatformDetailOut,
    PlatformListOut,
    PlatformOut,
    PlatformQuotaIn,
    PlatformQuotaOut,
    PlatformUpdateIn,
)

router = APIRouter(prefix="/runtime/platforms", tags=["platforms"], dependencies=[Depends(require_admin)])


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, PlatformError):
        return HTTPException(exc.status_code, detail={"code": exc.code or "platform_error", "message": str(exc)})
    return HTTPException(getattr(exc, "status_code", 400), str(exc))


def _quota_out(row) -> PlatformQuotaOut | None:
    if row is None:
        return None
    return PlatformQuotaOut.model_validate(row)


@router.get("", response_model=PlatformListOut)
def list_platforms_endpoint(db: Session = Depends(get_db)):
    rows = list_platforms(db)
    return PlatformListOut(items=[PlatformOut.model_validate(row) for row in rows], total=len(rows))


@router.post("", response_model=PlatformCreateOut, status_code=201)
def create_platform_endpoint(body: PlatformCreateIn, db: Session = Depends(get_db)):
    try:
        row, secret = create_platform(db, code=body.code, name=body.name, callback_url=body.callback_url)
        db.commit()
        db.refresh(row)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformCreateOut(platform=PlatformOut.model_validate(row), webhook_secret=secret)


@router.delete("/{platform_id}", status_code=204)
def delete_platform_endpoint(platform_id: uuid.UUID, db: Session = Depends(get_db)):
    """删除平台接入配置（凭据/配额/授权/幂等/回调队列级联；已有会话保留，platform_id 置空）。"""
    try:
        row = get_platform(db, platform_id)
        db.delete(row)
        db.commit()
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return Response(status_code=204)


@router.get("/{platform_id}", response_model=PlatformDetailOut)
def get_platform_endpoint(platform_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
    except PlatformError as exc:
        raise _err(exc) from exc
    return PlatformDetailOut(
        platform=PlatformOut.model_validate(row),
        credentials=[PlatformCredentialOut.model_validate(c) for c in list_credentials(db, row.id)],
        quota=_quota_out(get_quota_row(db, row.id)),
    )


@router.patch("/{platform_id}", response_model=PlatformOut)
def update_platform_endpoint(platform_id: uuid.UUID, body: PlatformUpdateIn, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
        update_platform(
            db, row, name=body.name, callback_url=body.callback_url, status=body.status
        )
        db.commit()
        db.refresh(row)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformOut.model_validate(row)


@router.post("/{platform_id}/webhook-secret:rotate", response_model=PlatformCreateOut)
def rotate_webhook_secret_endpoint(platform_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
        secret = rotate_webhook_secret(db, row)
        db.commit()
        db.refresh(row)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformCreateOut(platform=PlatformOut.model_validate(row), webhook_secret=secret)


@router.get("/{platform_id}/credentials", response_model=list[PlatformCredentialOut])
def list_credentials_endpoint(platform_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
    except PlatformError as exc:
        raise _err(exc) from exc
    return [PlatformCredentialOut.model_validate(c) for c in list_credentials(db, row.id)]


@router.post("/{platform_id}/credentials", response_model=PlatformCredentialOut, status_code=201)
def add_credential_endpoint(platform_id: uuid.UUID, body: PlatformCredentialCreateIn, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
        cred = add_credential(db, row, kid=body.kid, public_key_pem=body.public_key_pem)
        db.commit()
        db.refresh(cred)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformCredentialOut.model_validate(cred)


@router.post("/{platform_id}/credentials/{credential_id}/revoke", response_model=PlatformCredentialOut)
def revoke_credential_endpoint(platform_id: uuid.UUID, credential_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
        cred = revoke_credential(db, row, credential_id)
        db.commit()
        db.refresh(cred)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformCredentialOut.model_validate(cred)


@router.get("/{platform_id}/quota", response_model=PlatformQuotaOut)
def get_quota_endpoint(platform_id: uuid.UUID, db: Session = Depends(get_db)):
    try:
        row = get_platform(db, platform_id)
    except PlatformError as exc:
        raise _err(exc) from exc
    quota = get_quota_row(db, row.id)
    if quota is None:
        return PlatformQuotaOut(
            platform_id=row.id, max_sessions=100, max_desktops=50, max_headless=100, max_cpu=0, max_memory_mb=0
        )
    return PlatformQuotaOut.model_validate(quota)


@router.put("/{platform_id}/quota", response_model=PlatformQuotaOut)
def set_quota_endpoint(platform_id: uuid.UUID, body: PlatformQuotaIn, db: Session = Depends(get_db)):
    try:
        get_platform(db, platform_id)
        row = set_platform_quota(
            db,
            platform_id,
            max_sessions=body.max_sessions,
            max_desktops=body.max_desktops,
            max_headless=body.max_headless,
            max_cpu=body.max_cpu,
            max_memory_mb=body.max_memory_mb,
        )
        db.commit()
        db.refresh(row)
    except PlatformError as exc:
        db.rollback()
        raise _err(exc) from exc
    return PlatformQuotaOut.model_validate(row)
