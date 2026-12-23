"""镜像目录与资源规格的管理 API（搬自 runtime_catalog.py）。

口径：
- 镜像与版本由管理员维护；版本发布后不可修改（不可变），只能用新版本；
- 资源规格是 CPU/内存模板，供实例创建时选择；
- ``GET /runtime/catalog/available`` 供创建实例时读取"可用镜像版本 + 可用资源规格"。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..image_policy import admit
from ..models import Image, ImageBuild, ImagePullTask, ImageVersion, Instance, Registry, ResourceProfile, Template, TemplateRelease, WorkshopSave, WorkshopTask
from ..registry_security import PolicyError
from ..runtime_pulls import enqueue, target
from ..schemas import (
    CatalogAvailableOut,
    ImageAvailabilityOut,
    ImageCreate,
    ImageListOut,
    ImageOut,
    ImageUpdate,
    ImageVersionCreate,
    ImageVersionOut,
    ImageVersionUpdate,
    ResourceProfileCreate,
    ResourceProfileListOut,
    ResourceProfileOut,
    ResourceProfileUpdate,
)

router = APIRouter(prefix="/runtime", tags=["catalog"], dependencies=[Depends(require_admin)])

IMAGE_STATUSES = {"draft", "published", "disabled"}
VERSION_STATUSES = {"draft", "published", "disabled"}


def image_runtime_compatible(image_runtime: str, required_runtime: str = "docker") -> bool:
    """镜像的运行时类型与目标匹配：同类型或声明为 any。"""
    return (image_runtime or "").strip() in {required_runtime, "any"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _version_out(row: ImageVersion) -> ImageVersionOut:
    return ImageVersionOut.model_validate(row)


def _latest_version(versions: list[ImageVersion]) -> ImageVersion | None:
    published = [row for row in versions if row.status == "published"]
    if published:
        return max(published, key=lambda row: (row.published_at or row.created_at))
    if not versions:
        return None
    return max(versions, key=lambda row: row.created_at)


def _image_out(image: Image, versions: list[ImageVersion]) -> ImageOut:
    ordered = sorted(versions, key=lambda row: row.created_at, reverse=True)
    return ImageOut(
        id=image.id,
        name=image.name,
        description=image.description,
        runtime_type=image.runtime_type,
        base_os=image.base_os,
        desktop=image.desktop,
        status=image.status,
        created_at=image.created_at,
        updated_at=image.updated_at,
        versions=[_version_out(row) for row in ordered],
        latest_version=_version_out(_latest_version(versions)) if ordered else None,
    )


def _profile_out(row: ResourceProfile) -> ResourceProfileOut:
    return ResourceProfileOut.model_validate(row)


def _get_image(db: Session, image_id: uuid.UUID) -> Image:
    image = db.get(Image, image_id)
    if image is None or image.deleted_at is not None:
        raise HTTPException(404, "镜像不存在")
    return image


def _get_version(db: Session, version_id: uuid.UUID) -> ImageVersion:
    row = db.get(ImageVersion, version_id)
    if row is None:
        raise HTTPException(404, "镜像版本不存在")
    return row


def _get_profile(db: Session, profile_id: uuid.UUID) -> ResourceProfile:
    row = db.get(ResourceProfile, profile_id)
    if row is None or row.deleted_at is not None:
        raise HTTPException(404, "资源规格不存在")
    return row


def _ensure_name_unique(db: Session, name: str, *, exclude_image_id: uuid.UUID | None = None) -> None:
    stmt = select(Image.id).where(
        func.lower(Image.name) == name.strip().lower(),
        Image.deleted_at.is_(None),
    )
    if exclude_image_id is not None:
        stmt = stmt.where(Image.id != exclude_image_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(409, "镜像名称已存在")


def _ensure_profile_name_unique(
    db: Session, name: str, *, exclude_profile_id: uuid.UUID | None = None
) -> None:
    stmt = select(ResourceProfile.id).where(
        func.lower(ResourceProfile.name) == name.strip().lower(),
        ResourceProfile.deleted_at.is_(None),
    )
    if exclude_profile_id is not None:
        stmt = stmt.where(ResourceProfile.id != exclude_profile_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(409, "资源规格名称已存在")


def _clear_default_profile(db: Session, *, keep_id: uuid.UUID | None = None) -> None:
    rows = db.scalars(
        select(ResourceProfile).where(
            ResourceProfile.is_default.is_(True),
            ResourceProfile.deleted_at.is_(None),
        )
    ).all()
    for row in rows:
        if keep_id is None or row.id != keep_id:
            row.is_default = False
            db.add(row)


# ---------------------------------------------------------------------------
# 镜像目录
# ---------------------------------------------------------------------------


@router.get("/images", response_model=ImageListOut)
def list_images(db: Session = Depends(get_db)):
    images = list(
        db.scalars(
            select(Image).where(Image.deleted_at.is_(None)).order_by(Image.created_at.asc())
        ).all()
    )
    versions_by_image: dict[uuid.UUID, list[ImageVersion]] = {}
    if images:
        versions = db.scalars(
            select(ImageVersion).where(ImageVersion.image_id.in_([image.id for image in images]))
        ).all()
        for row in versions:
            versions_by_image.setdefault(row.image_id, []).append(row)
    items = [_image_out(image, versions_by_image.get(image.id, [])) for image in images]
    return ImageListOut(items=items, total=len(items))


@router.get("/images/archived", response_model=ImageListOut)
def archived_images(db: Session = Depends(get_db)):
    images = list(db.scalars(select(Image).where(Image.deleted_at.is_not(None)).order_by(Image.deleted_at.desc())).all())
    rows = list(db.scalars(select(ImageVersion).where(ImageVersion.image_id.in_([i.id for i in images]))).all()) if images else []
    return ImageListOut(items=[_image_out(i, [v for v in rows if v.image_id == i.id]) for i in images], total=len(images))


@router.post("/images", response_model=ImageOut, status_code=201)
def create_image(body: ImageCreate, db: Session = Depends(get_db)):
    name = body.name.strip()
    _ensure_name_unique(db, name)
    image = Image(
        id=uuid.uuid4(),
        name=name,
        description=(body.description or "").strip() or None,
        runtime_type=body.runtime_type,
        base_os=(body.base_os or "").strip() or None,
        desktop=(body.desktop or "").strip() or None,
        status="draft",
    )
    db.add(image)
    db.commit()
    db.refresh(image)
    return _image_out(image, [])


@router.get("/images/{image_id}", response_model=ImageOut)
def get_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    image = _get_image(db, image_id)
    versions = list(
        db.scalars(
            select(ImageVersion)
            .where(ImageVersion.image_id == image.id)
            .order_by(ImageVersion.created_at.desc())
        ).all()
    )
    return _image_out(image, versions)


@router.patch("/images/{image_id}", response_model=ImageOut)
def update_image(image_id: uuid.UUID, body: ImageUpdate, db: Session = Depends(get_db)):
    image = _get_image(db, image_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"]:
        name = str(changes["name"]).strip()
        _ensure_name_unique(db, name, exclude_image_id=image.id)
        image.name = name
    for field in ("description", "runtime_type", "base_os", "desktop"):
        if field in changes:
            value = changes[field]
            if isinstance(value, str):
                value = value.strip() or None
            setattr(image, field, value)
    db.add(image)
    db.commit()
    db.refresh(image)
    versions = list(db.scalars(select(ImageVersion).where(ImageVersion.image_id == image.id)).all())
    return _image_out(image, versions)


@router.delete("/images/{image_id}", status_code=204)
def delete_image(image_id: uuid.UUID, db: Session = Depends(get_db)):
    image = db.get(Image, image_id, with_for_update=True)
    if image is None or image.deleted_at is not None:
        raise HTTPException(404, "镜像不存在")
    list(db.scalars(select(ImageVersion).where(ImageVersion.image_id == image.id).with_for_update()).all())
    published = db.scalar(
        select(ImageVersion.id).where(
            ImageVersion.image_id == image.id,
            ImageVersion.status == "published",
        )
    )
    if published is not None:
        raise HTTPException(409, "镜像存在已发布版本，请先停用所有已发布版本后再删除")
    versions = select(ImageVersion.id).where(ImageVersion.image_id == image.id)
    if (db.scalar(select(TemplateRelease.id).join(Template).where(Template.deleted_at.is_(None), TemplateRelease.image_version_id.in_(versions)).limit(1))
            or db.scalar(select(Instance.id).where(Instance.deleted_at.is_(None), Instance.image_version_id.in_(versions)).limit(1))
            or db.scalar(select(WorkshopTask.id).where(WorkshopTask.closed_at.is_(None), WorkshopTask.base_image_version_id.in_(versions)).limit(1))
            or db.scalar(select(WorkshopSave.id).where(WorkshopSave.image_version_id.in_(versions), WorkshopSave.status.in_(("queued", "stopping", "saving", "pushing"))).limit(1))
            or db.scalar(select(ImageBuild.id).where(ImageBuild.base_image_version_id.in_(versions), ImageBuild.status.in_(("queued", "building", "pushing"))).limit(1))
            or db.scalar(select(ImagePullTask.id).where(ImagePullTask.version_id.in_(versions), ImagePullTask.status.in_(("queued", "pulling", "running"))).limit(1))):
        raise HTTPException(409, "镜像仍被有效模板、实例或进行中任务引用，无法解除登记")
    image.deleted_at = _now()
    db.add(image)
    db.commit()
    return Response(status_code=204)


@router.post("/images/{image_id}/restore-registration", response_model=ImageOut)
def restore_registration(image_id: uuid.UUID, db: Session = Depends(get_db)):
    image = db.get(Image, image_id, with_for_update=True)
    if not image or image.deleted_at is None:
        raise HTTPException(409, "该镜像未解除登记")
    _ensure_name_unique(db, image.name, exclude_image_id=image.id)
    if db.scalar(select(ImageVersion.id).where(ImageVersion.image_id == image.id, ImageVersion.status == "published").limit(1)):
        raise HTTPException(409, "历史记录存在已发布版本，请先处理后再恢复登记")
    image.deleted_at = None
    image.status = "disabled"
    db.commit()
    db.refresh(image)
    versions = list(db.scalars(select(ImageVersion).where(ImageVersion.image_id == image.id)).all())
    return _image_out(image, versions)


# ---------------------------------------------------------------------------
# 镜像版本（草稿可改；发布后不可变）
# ---------------------------------------------------------------------------


@router.post("/images/{image_id}/versions", response_model=ImageVersionOut, status_code=201)
def create_image_version(image_id: uuid.UUID, body: ImageVersionCreate, db: Session = Depends(get_db)):
    image = db.get(Image, image_id, with_for_update=True)
    if image is None or image.deleted_at is not None:
        raise HTTPException(404, "镜像不存在")
    version = body.version.strip()
    exists = db.scalar(
        select(ImageVersion.id).where(
            ImageVersion.image_id == image.id,
            ImageVersion.version == version,
        )
    )
    if exists is not None:
        raise HTTPException(409, "镜像版本已存在")
    row = ImageVersion(
        id=uuid.uuid4(),
        image_id=image.id,
        version=version,
        image_ref=body.image_ref.strip(),
        digest=(body.digest or "").strip() or None,
        size_bytes=body.size_bytes,
        os_release=(body.os_release or "").strip() or None,
        extras=body.extras or {},
        desktop_user=(body.desktop_user or "").strip() or None,
        notes=(body.notes or "").strip() or None,
        status="draft",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _version_out(row)


@router.patch("/versions/{version_id}", response_model=ImageVersionOut)
def update_image_version(version_id: uuid.UUID, body: ImageVersionUpdate, db: Session = Depends(get_db)):
    row = _get_version(db, version_id)
    if row.status != "draft":
        raise HTTPException(409, "已发布/已停用的镜像版本不可修改，请创建新版本")
    changes = body.model_dump(exclude_unset=True)
    if row.source == "registry" and changes.keys() & {"image_ref", "digest", "extras", "size_bytes"}:
        raise HTTPException(409, "仓库版本的来源与摘要不可修改")
    for field, value in changes.items():
        if field in ("extras", "size_bytes"):
            setattr(row, field, value if value is not None else ({} if field == "extras" else 0))
            continue
        if isinstance(value, str):
            value = value.strip() or None
        setattr(row, field, value)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _version_out(row)


@router.post("/versions/{version_id}/publish", response_model=ImageVersionOut)
def publish_image_version(version_id: uuid.UUID, db: Session = Depends(get_db)):
    row = db.get(ImageVersion, version_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "镜像版本不存在")
    if row.status == "published":
        return _version_out(row)
    if row.status != "draft":
        raise HTTPException(409, "只有草稿版本可以发布")
    admit(db, row, publishing=True)
    row.status = "published"
    row.published_at = _now()
    db.add(row)
    image = db.get(Image, row.image_id)
    if image is not None and image.deleted_at is None:
        image.status = "published"
        db.add(image)
    db.commit()
    db.refresh(row)
    return _version_out(row)


@router.post("/versions/{version_id}/disable", response_model=ImageVersionOut)
def disable_image_version(version_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _get_version(db, version_id)
    if row.status == "disabled":
        return _version_out(row)
    row.status = "disabled"
    db.add(row)
    still_published = db.scalar(
        select(ImageVersion.id).where(
            ImageVersion.image_id == row.image_id,
            ImageVersion.status == "published",
            ImageVersion.id != row.id,
        )
    )
    image = db.get(Image, row.image_id)
    if image is not None and image.deleted_at is None and still_published is None:
        image.status = "disabled"
        db.add(image)
    db.commit()
    db.refresh(row)
    return _version_out(row)


class RestoreVersionIn(BaseModel):
    confirmed: bool = False


@router.post("/versions/{version_id}/restore", response_model=ImageVersionOut)
def restore_image_version(version_id: uuid.UUID, body: RestoreVersionIn, db: Session = Depends(get_db)):
    from .registries import _adapter
    from ..runtime_registry import HarborAdapter, RegistryError
    if not body.confirmed:
        raise HTTPException(422, "请确认恢复后关联已发布模板可能重新可用")
    row = db.get(ImageVersion, version_id, with_for_update=True)
    if not row or row.status != "disabled":
        raise HTTPException(409, "只有已停用版本可以恢复")
    image = db.get(Image, row.image_id, with_for_update=True)
    if not image or image.deleted_at is not None:
        raise HTTPException(409, "镜像已解除登记，不能恢复版本")
    admit(db, row, publishing=True)
    registry = db.get(Registry, row.registry_id) if row.registry_id else None
    if not registry or registry.type != "harbor":
        raise HTTPException(422, "目前仅支持恢复 Harbor 镜像版本")
    try:
        with _adapter(registry) as adapter:
            if not isinstance(adapter, HarborAdapter):
                raise HTTPException(422, "仅支持 Harbor")
            manifest, _ = adapter.resolve(row.repository, row.digest, row.digest)
            if manifest.digest != row.digest:
                raise HTTPException(409, "仓库摘要不一致")
    except RegistryError as exc:
        raise HTTPException(exc.status_code, "无法验证原镜像摘要，请检查 Harbor 中的制品") from exc
    row.status = "published"
    row.published_at = _now()
    image.status = "published"
    db.commit()
    db.refresh(row)
    return _version_out(row)


# ---------------------------------------------------------------------------
# 资源规格
# ---------------------------------------------------------------------------


@router.get("/resource-profiles", response_model=ResourceProfileListOut)
def list_resource_profiles(db: Session = Depends(get_db)):
    rows = list(
        db.scalars(
            select(ResourceProfile)
            .where(ResourceProfile.deleted_at.is_(None))
            .order_by(ResourceProfile.sort_order.asc(), ResourceProfile.created_at.asc())
        ).all()
    )
    return ResourceProfileListOut(items=[_profile_out(row) for row in rows], total=len(rows))


@router.post("/resource-profiles", response_model=ResourceProfileOut, status_code=201)
def create_resource_profile(body: ResourceProfileCreate, db: Session = Depends(get_db)):
    name = body.name.strip()
    _ensure_profile_name_unique(db, name)
    if body.is_default:
        _clear_default_profile(db)
    row = ResourceProfile(
        id=uuid.uuid4(),
        name=name,
        cpu=body.cpu,
        memory_mb=body.memory_mb,
        description=(body.description or "").strip() or None,
        enabled=body.enabled,
        is_default=body.is_default,
        sort_order=body.sort_order,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _profile_out(row)


@router.patch("/resource-profiles/{profile_id}", response_model=ResourceProfileOut)
def update_resource_profile(
    profile_id: uuid.UUID, body: ResourceProfileUpdate, db: Session = Depends(get_db)
):
    row = _get_profile(db, profile_id)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"]:
        name = str(changes["name"]).strip()
        _ensure_profile_name_unique(db, name, exclude_profile_id=row.id)
        row.name = name
    for field in ("cpu", "memory_mb", "description", "enabled", "is_default", "sort_order"):
        if field in changes:
            value = changes[field]
            if field == "description" and isinstance(value, str):
                value = value.strip() or None
            setattr(row, field, value)
    if row.is_default:
        _clear_default_profile(db, keep_id=row.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _profile_out(row)


@router.delete("/resource-profiles/{profile_id}", status_code=204)
def delete_resource_profile(profile_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _get_profile(db, profile_id)
    row.deleted_at = _now()
    row.is_default = False
    row.enabled = False
    db.add(row)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# 可用目录（创建实例时选择用）
# ---------------------------------------------------------------------------


@router.post("/versions/{version_id}/prewarm", status_code=202)
def prewarm_version(version_id: uuid.UUID, node: str = "local", db: Session = Depends(get_db)):
    target(db, node)
    task = enqueue(db, _get_version(db, version_id), node)
    db.commit()
    return {"task_id": task.id, "status": task.status}


@router.get("/image-pull-tasks/{task_id}")
def get_pull_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    task = db.get(ImagePullTask, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    return {"status": task.status, "message": task.message, "node": task.node_key,
            "attempts": task.attempts, "updated_at": task.updated_at}


@router.get("/catalog/available", response_model=CatalogAvailableOut)
def get_available_catalog(runtime_type: str | None = None, db: Session = Depends(get_db)):
    image_stmt = select(Image).where(Image.deleted_at.is_(None), Image.status == "published")
    if runtime_type:
        image_stmt = image_stmt.where(Image.runtime_type.in_([runtime_type, "any"]))
    images = list(db.scalars(image_stmt.order_by(Image.name.asc())).all())
    versions: list[ImageVersion] = []
    if images:
        versions = list(
            db.scalars(
                select(ImageVersion)
                .where(
                    ImageVersion.status == "published",
                    ImageVersion.image_id.in_([image.id for image in images]),
                )
                .order_by(ImageVersion.published_at.desc())
            ).all()
        )
    versions_by_image: dict[uuid.UUID, list[ImageVersion]] = {}
    for row in versions:
        try:
            admit(db, row)
        except PolicyError:
            continue
        versions_by_image.setdefault(row.image_id, []).append(row)
    profiles = list(
        db.scalars(
            select(ResourceProfile)
            .where(ResourceProfile.deleted_at.is_(None), ResourceProfile.enabled.is_(True))
            .order_by(ResourceProfile.sort_order.asc(), ResourceProfile.created_at.asc())
        ).all()
    )
    return CatalogAvailableOut(
        images=[
            ImageAvailabilityOut(
                image_id=image.id,
                image_name=image.name,
                runtime_type=image.runtime_type,
                versions=[_version_out(row) for row in versions_by_image.get(image.id, [])],
            )
            for image in images if image.id in versions_by_image
        ],
        profiles=[_profile_out(row) for row in profiles],
    )
