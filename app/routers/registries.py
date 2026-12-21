"""镜像仓库（Docker Registry v2 / Harbor 兼容）管理 API。

管理端维护 registry 连接配置；浏览仓库/标签；把指定 tag/digest 导入为镜像版本。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Image, ImageVersion, Registry
from ..runtime_registry import RegistryAdapter, RegistryError
from ..runtime_agent_client import pull_image as agent_pull_image, RuntimeAgentError
from ..schemas import (
    RegistryCreateIn,
    RegistryImportIn,
    RegistryListOut,
    RegistryOut,
    RegistryRepositoryTagsOut,
    RegistryRepositoryOut,
    RegistryUpdateIn,
)

router = APIRouter(prefix="/runtime/registries", tags=["registries"], dependencies=[Depends(require_admin)])


def _get_registry(db: Session, registry_id: uuid.UUID) -> Registry:
    row = db.get(Registry, registry_id)
    if row is None:
        raise HTTPException(404, "镜像仓库不存在")
    return row


def _out(row: Registry) -> RegistryOut:
    return RegistryOut(
        id=row.id,
        code=row.code,
        name=row.name,
        type=row.type,
        endpoint=row.endpoint,
        username=row.username,
        insecure=row.insecure,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _adapter(row: Registry) -> RegistryAdapter:
    return RegistryAdapter(
        row.endpoint,
        username=row.username,
        password=row.password,
        insecure=row.insecure,
    )


@router.get("", response_model=RegistryListOut)
def list_registries(db: Session = Depends(get_db)):
    rows = list(db.scalars(select(Registry).order_by(Registry.code.asc())).all())
    return RegistryListOut(items=[_out(row) for row in rows], total=len(rows))


@router.post("", response_model=RegistryOut, status_code=201)
def create_registry(body: RegistryCreateIn, db: Session = Depends(get_db)):
    code = body.code.strip()
    exists = db.scalar(select(Registry.id).where(Registry.code == code))
    if exists is not None:
        raise HTTPException(409, "仓库 code 已存在")
    row = Registry(
        id=uuid.uuid4(),
        code=code,
        name=body.name.strip(),
        type=body.type,
        endpoint=body.endpoint.strip().rstrip("/"),
        username=(body.username or "").strip() or None,
        password=body.password,
        insecure=body.insecure,
        status="active",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.patch("/{registry_id}", response_model=RegistryOut)
def update_registry(registry_id: uuid.UUID, body: RegistryUpdateIn, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    changes = body.model_dump(exclude_unset=True)
    if "code" in changes and changes["code"]:
        new_code = str(changes["code"]).strip()
        if new_code != row.code:
            dup = db.scalar(select(Registry.id).where(Registry.code == new_code))
            if dup is not None:
                raise HTTPException(409, "仓库 code 已存在")
            row.code = new_code
    if "name" in changes and changes["name"]:
        row.name = str(changes["name"]).strip()[:120]
    if "endpoint" in changes and changes["endpoint"]:
        row.endpoint = str(changes["endpoint"]).strip().rstrip("/")
    if "username" in changes:
        row.username = (str(changes["username"] or "").strip()) or None
    if "password" in changes and changes["password"] is not None:
        row.password = changes["password"]
    if "insecure" in changes:
        row.insecure = bool(changes["insecure"])
    if "type" in changes and changes["type"]:
        row.type = str(changes["type"]).strip()[:20]
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{registry_id}", status_code=204)
def delete_registry(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    # 被镜像版本引用时不允许删（保证来源可追溯）
    used = db.scalar(
        select(ImageVersion.id).where(ImageVersion.registry_id == row.id)
    )
    if used is not None:
        raise HTTPException(409, "该仓库已被镜像版本引用，请先删除或改关联镜像版本")
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.post("/{registry_id}/verify")
def verify_registry(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    try:
        with _adapter(row) as adapter:
            ok = adapter.ping()
            repos = adapter.list_repositories(limit=50)
    except RegistryError as exc:
        return {"ok": False, "error": str(exc), "repositories": 0}
    return {"ok": ok, "repositories": len(repos), "sample": repos[:5]}


@router.get("/{registry_id}/repositories", response_model=RegistryRepositoryOut)
def list_repositories(registry_id: uuid.UUID, limit: int = 200, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    try:
        with _adapter(row) as adapter:
            repos = adapter.list_repositories(limit=min(limit, 1000))
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return RegistryRepositoryOut(registry_id=row.id, repositories=repos, total=len(repos))


@router.get("/{registry_id}/tags", response_model=RegistryRepositoryTagsOut)
def list_repository_tags(registry_id: uuid.UUID, repository: str, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    try:
        with _adapter(row) as adapter:
            tags = adapter.list_tags(repository)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return RegistryRepositoryTagsOut(registry_id=row.id, repository=repository, tags=tags)


@router.post("/{registry_id}/import")
def import_from_registry(registry_id: uuid.UUID, body: RegistryImportIn, db: Session = Depends(get_db)):
    """把 registry 中的 ``repository:tag`` 导入为镜像版本（幂等按 digest）。"""
    row = _get_registry(db, registry_id)
    repo = body.repository.strip("/")
    tag = body.tag.strip()
    # 查 manifest 拿 digest 与大小
    try:
        with _adapter(row) as adapter:
            manifest = adapter.get_manifest(repo, tag)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    # 已有同 registry+repo+digest 的版本则直接返回（幂等）
    existing = db.scalar(
        select(ImageVersion).where(
            ImageVersion.registry_id == row.id,
            ImageVersion.repository == repo,
            ImageVersion.digest == manifest.digest,
        )
    )
    if existing is not None:
        return {"image_id": str(existing.image_id), "version_id": str(existing.id), "reused": True}

    # 逻辑镜像：按仓库最后一段命名（可被后续表单编辑覆盖）
    image_name = repo.split("/")[-1] or repo
    image = Image(
        id=uuid.uuid4(),
        name=body.image_name or image_name,
        description=body.description,
        runtime_type="docker",
        status="draft",
    )
    db.add(image)
    db.flush()

    version_text = (body.version or tag).strip()[:40]
    # image_ref = endpoint/repo:tag（无 scheme，节点 docker pull 直接可用；生产建议 digest）
    endpoint_host = row.endpoint.split("://")[-1].rstrip("/")
    image_ref = f"{endpoint_host}/{repo}:{tag}"
    version = ImageVersion(
        id=uuid.uuid4(),
        image_id=image.id,
        version=version_text,
        image_ref=image_ref,
        digest=manifest.digest,
        size_bytes=manifest.size,
        registry_id=row.id,
        repository=repo,
        arch=body.arch,
        source="registry",
        status="draft",
        notes=body.notes,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return {"image_id": str(image.id), "version_id": str(version.id), "reused": False, "digest": manifest.digest}


@router.post("/{registry_id}/prewarm")
def prewarm_registry(registry_id: uuid.UUID, body: RegistryImportIn, db: Session = Depends(get_db)):
    """把 registry 中的镜像按 digest 预拉到节点（供后续启动免拉取）。"""
    row = _get_registry(db, registry_id)
    repo = body.repository.strip("/")
    tag = body.tag.strip()
    try:
        with _adapter(row) as adapter:
            manifest = adapter.get_manifest(repo, tag)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    endpoint_host = row.endpoint.split("://")[-1].rstrip("/")
    ref = f"{endpoint_host}/{repo}@{manifest.digest}"
    try:
        result = agent_pull_image(ref)
    except RuntimeAgentError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return {"ref": ref, "pulled": bool(result.get("pulled")), "exists": bool(result.get("exists"))}
