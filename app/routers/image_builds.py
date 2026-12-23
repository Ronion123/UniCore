"""镜像构建：Dockerfile → 推送 Harbor → 自动生成镜像版本草稿。

API：
- ``GET  /image-builds``               构建任务列表（按创建时间倒序）
- ``POST /image-builds``               新建构建（入队，由 builder worker 执行）
- ``GET  /image-builds/{build_id}``    构建详情（含日志）
- ``POST /image-builds/{build_id}/cancel``  取消排队 / 进行中的构建
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..image_policy import admit
from ..models import Image, ImageBuild, ImageVersion, Registry
from ..registry_security import PolicyError, host, repository
from ..runtime_builds import compose_dockerfile, validate_build_name, validate_tag, validate_version
from ..schemas import ImageBuildCreateIn, ImageBuildListOut, ImageBuildOut

router = APIRouter(
    prefix="/runtime/image-builds",
    tags=["image-builds"],
    dependencies=[Depends(require_admin)],
)

ACTIVE = ("queued", "building", "pushing")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _out(row: ImageBuild) -> ImageBuildOut:
    return ImageBuildOut(
        id=row.id,
        name=row.name,
        registry_id=row.registry_id,
        repository=row.repository,
        tag=row.tag,
        version=row.version,
        base_image_version_id=row.base_image_version_id,
        base_image_ref=row.base_image_ref,
        instructions=row.instructions or "",
        allow_network=bool(row.allow_network),
        description=row.description,
        image_name=row.image_name,
        status=row.status,
        log=row.log or "",
        digest=row.digest,
        size_bytes=row.size_bytes,
        image_id=row.image_id,
        image_version_id=row.image_version_id,
        error=row.error,
        created_by=row.created_by or "console",
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        updated_at=row.updated_at,
    )


def _get(db: Session, build_id: uuid.UUID) -> ImageBuild:
    row = db.get(ImageBuild, build_id)
    if row is None:
        raise HTTPException(404, "构建任务不存在")
    return row


@router.get("", response_model=ImageBuildListOut)
def list_image_builds(db: Session = Depends(get_db)) -> ImageBuildListOut:
    rows = list(
        db.scalars(select(ImageBuild).order_by(ImageBuild.created_at.desc()).limit(200)).all()
    )
    return ImageBuildListOut(items=[_out(r) for r in rows], total=len(rows))


@router.post("", response_model=ImageBuildOut, status_code=201)
def create_image_build(body: ImageBuildCreateIn, db: Session = Depends(get_db)) -> ImageBuildOut:
    try:
        name = validate_build_name(body.name)
        tag = validate_tag(body.tag)
        version = validate_version(body.version or body.tag)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    image_name = (body.image_name or "").strip()
    if not image_name or len(image_name) > 120:
        raise HTTPException(422, "镜像名称必填，最长 120 位")

    registry = db.get(Registry, body.registry_id, with_for_update=True)
    if registry is None:
        raise HTTPException(404, "目标仓库不存在")
    if registry.type != "harbor" or registry.status != "active" or not registry.project:
        raise HTTPException(422, "目标仓库必须是已启用并配置了项目的 Harbor 仓库")

    try:
        repo = repository(body.repository.strip().strip("/"), registry.project)
    except PolicyError as exc:
        raise HTTPException(422, f"仓库路径不合法：{exc}") from exc

    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(registry.endpoint) + ":" + repo})
    base = db.get(ImageVersion, body.base_image_version_id)
    if base is None:
        raise HTTPException(404, "基础镜像版本不存在")
    try:
        admit(db, base)
    except PolicyError as exc:
        raise HTTPException(422, f"基础镜像不可用：{exc}") from exc
    if base.source != "registry" or not base.digest:
        raise HTTPException(422, "基础镜像必须是 Harbor 来源的已发布镜像版本")
    try:
        dockerfile = compose_dockerfile(base.image_ref, body.instructions)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # 镜像名 & 版本号冲突检查（同名镜像只能来自同一 registry + repository）
    image = db.scalar(
        select(Image).where(func.lower(Image.name) == image_name.lower(), Image.deleted_at.is_(None))
    )
    if image is not None:
        same_repo = db.scalar(
            select(ImageVersion.id).where(
                ImageVersion.image_id == image.id,
                ImageVersion.registry_id == registry.id,
                ImageVersion.repository == repo,
            )
        )
        if same_repo is None:
            raise HTTPException(409, f"镜像名称已存在（{image.name} 来自其它仓库 / 手工登记），请换一个名称")
        dup = db.scalar(
            select(ImageVersion.id).where(
                ImageVersion.image_id == image.id,
                ImageVersion.version == version,
            )
        )
        if dup is not None:
            raise HTTPException(409, f"镜像版本号已存在：{image_name} v{version}，请换一个版本号")

    active = db.scalar(
        select(ImageBuild.id).where(
            ImageBuild.registry_id == registry.id,
            ImageBuild.repository == repo,
            ImageBuild.tag == tag,
            ImageBuild.status.in_(ACTIVE),
        )
    )
    if active is not None:
        raise HTTPException(409, f"该标签已有构建任务在进行：{repo}:{tag}")

    row = ImageBuild(
        id=uuid.uuid4(),
        name=name,
        registry_id=registry.id,
        repository=repo,
        tag=tag,
        version=version,
        base_image_version_id=base.id,
        base_image_ref=base.image_ref,
        instructions=body.instructions or "",
        allow_network=bool(body.allow_network),
        description=(body.description or "").strip() or None,
        image_name=image_name,
        status="queued",
        log="已排队，等待构建器…\n",
        created_by="console",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    # 供前端提示 / 调试：确认 Dockerfile 拼装结果合法（compose 不抛错即可）
    _ = dockerfile
    return _out(row)


@router.get("/{build_id}", response_model=ImageBuildOut)
def get_image_build(build_id: uuid.UUID, db: Session = Depends(get_db)) -> ImageBuildOut:
    return _out(_get(db, build_id))


@router.post("/{build_id}/cancel", response_model=ImageBuildOut)
def cancel_image_build(build_id: uuid.UUID, db: Session = Depends(get_db)) -> ImageBuildOut:
    row = _get(db, build_id)
    if row.status not in ACTIVE:
        raise HTTPException(409, "任务已结束，无法取消")
    row.status = "canceled"
    row.error = "已取消"
    row.finished_at = _now()
    row.log = (row.log or "") + "\n已取消。\n"
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)
