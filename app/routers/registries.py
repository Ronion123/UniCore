"""镜像仓库（Docker Registry v2 / Harbor 兼容）管理 API。

管理端维护 registry 连接配置；浏览仓库/标签；把指定 tag/digest 导入为镜像版本。
"""

from __future__ import annotations

import uuid
import logging
from datetime import datetime, timezone

import httpx

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_, select, text, update
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..db import get_db
from ..models import Image, ImageBuild, ImageVersion, Instance, Registry, Template, TemplateRelease, WorkshopSave, WorkshopTask
from ..runtime_registry import HarborAdapter, RegistryAdapter, RegistryError
from ..registry_security import DIGEST, PolicyError, decrypt, encrypt, host, repository
from ..config import settings
from ..runtime_agent_client import pull_image as agent_pull_image, RuntimeAgentError
from ..schemas import (
    RegistryCreateIn,
    RegistryImportIn,
    RegistryArtifactDeleteIn,
    RegistryEmptyRepositoryDeleteIn,
    RegistryListOut,
    RegistryOut,
    RegistryRepositoryTagsOut,
    RegistryRepositoryOut,
    RegistryUpdateIn,
)

router = APIRouter(prefix="/runtime/registries", tags=["registries"], dependencies=[Depends(require_admin)])
log = logging.getLogger(__name__)


def _get_registry(db: Session, registry_id: uuid.UUID, *, lock=False) -> Registry:
    row = db.get(Registry, registry_id, with_for_update=lock)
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
        project=row.project,
        configured=bool(row.credential),
        health=row.health or {},
        insecure=row.insecure,
        workshop_default=row.workshop_default,
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _adapter(row: Registry) -> RegistryAdapter:
    if row.status != "active":
        raise PolicyError("仓库已停用")
    options = dict(username=row.username, password=decrypt(row), insecure=row.insecure)
    if row.credential or row.type == "harbor":
        _validate(row)
    if row.type == "harbor":
        return HarborAdapter(row.endpoint, project=row.project, **options)
    return RegistryAdapter(row.endpoint, **options)


def _validate(row):
    host(row.endpoint)
    if row.type == "harbor" and not (row.project and row.username and row.credential and settings.runtime_admin_token):
        raise PolicyError("私有项目需要管理鉴权、项目及 Robot 凭证")
    if row.credential and (not row.endpoint.startswith("https://") or row.insecure or not settings.runtime_admin_token):
        raise PolicyError("仓库凭证需要 HTTPS、证书验证和管理端鉴权")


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
        project=body.project,
        insecure=body.insecure,
        status="active",
    )
    row.credential = encrypt(row, body.password) if body.password else None
    _validate(row)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.patch("/{registry_id}", response_model=RegistryOut)
def update_registry(registry_id: uuid.UUID, body: RegistryUpdateIn, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id, lock=True)
    pending = db.scalar(select(WorkshopSave.id).where(WorkshopSave.registry_id == row.id,
                        WorkshopSave.status.in_(("queued", "stopping", "saving", "pushing"))))
    if pending:
        raise HTTPException(409, "该仓库有进行中的工坊保存任务，请完成后再修改配置")
    if row.workshop_default and (body.status == "disabled" or (body.type is not None and body.type != "harbor") or ("project" in body.model_fields_set and not body.project)):
        raise HTTPException(409, "请先将工坊默认仓库切换到其他 Harbor")
    binding = (row.endpoint, row.type, row.project, row.username)
    changes = body.model_dump(exclude_unset=True)
    if "project" in changes:
        row.project = body.project
    if body.status:
        row.status = body.status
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
    if "insecure" in changes:
        row.insecure = bool(changes["insecure"])
    if "type" in changes and changes["type"]:
        row.type = str(changes["type"]).strip()[:20]
    if binding[:3] != (row.endpoint, row.type, row.project) and db.scalar(
        select(ImageVersion.id).where(ImageVersion.registry_id == row.id)
    ):
        raise HTTPException(409, "已有镜像版本引用，请新建仓库连接")
    if row.password:
        raise PolicyError("请先迁移旧密码")
    if binding != (row.endpoint, row.type, row.project, row.username) and row.credential and not body.password:
        raise PolicyError("变更目标需要重新提供凭证")
    if body.password:
        row.credential = encrypt(row, body.password)
    row.health = {"alert": True} if (row.health or {}).get("alert") else {}
    _validate(row)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.post("/{registry_id}/workshop-default", response_model=RegistryOut)
def set_workshop_default(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('workshop:default-registry', 0))"))
    row = _get_registry(db, registry_id, lock=True)
    if row.status != "active" or row.type != "harbor" or not row.project:
        raise HTTPException(422, "工坊默认仓库必须是启用且配置了项目的 Harbor")
    _validate(row)
    db.execute(update(Registry).where(Registry.workshop_default.is_(True)).values(workshop_default=False))
    db.flush()
    row.workshop_default = True
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{registry_id}/workshop-default", response_model=RegistryOut)
def clear_workshop_default(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('workshop:default-registry', 0))"))
    row = _get_registry(db, registry_id, lock=True)
    row.workshop_default = False
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{registry_id}", status_code=204)
def delete_registry(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id, lock=True)
    if row.workshop_default:
        raise HTTPException(409, "请先切换工坊默认仓库")
    if db.scalar(select(WorkshopSave.id).where(WorkshopSave.registry_id == row.id)):
        raise HTTPException(409, "该仓库已被工坊保存记录引用")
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
    health = probe(row, db)
    db.commit()
    return health


def probe(row, db):
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "ok": False,
              "repositories": 0, "project_access": False, "node": "unchecked"}
    try:
        with _adapter(row) as adapter:
            repos = adapter.list_repositories(limit=50)
            result.update(project_access=True, repositories=len(repos), sample=repos[:5])
            if isinstance(adapter, HarborAdapter):
                version = db.scalar(select(ImageVersion).where(
                    ImageVersion.registry_id == row.id, ImageVersion.status == "published"
                ).order_by(ImageVersion.published_at.desc()))
                if version:
                    manifest = adapter.get_manifest(version.repository, version.digest)
                    if manifest.digest != version.digest:
                        raise RegistryError("制品摘要不匹配")
                    result["node"] = "failed"
                    resp = httpx.get(settings.runtime_agent_url.rstrip("/") + "/v1/images/probe",
                                     headers={"X-Runtime-Agent-Token": settings.runtime_agent_token},
                                     params={"ref": version.image_ref}, timeout=25, trust_env=False)
                    if not resp.is_success:
                        raise RegistryError(f"节点拉取凭证或连通性异常 HTTP {resp.status_code}")
                    node = resp.json()
                    result.update(node="ok", cached=node["exists"], checked_version=str(version.id),
                                  data_free_bytes=node["data_free_bytes"])
                    if node["data_free_bytes"] < (1 << 30) + (0 if node["exists"] else version.size_bytes or 0):
                        result["node"] = "low_disk"
                        raise RegistryError("节点数据盘剩余空间不足")
            result["ok"] = True
    except (RegistryError, PolicyError) as exc:
        result["error"] = str(exc)[:180]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError):
        result["error"] = "连接失败或仓库响应不合法"
    prev = row.health or {}
    result["failures"] = 0 if result["ok"] else prev.get("failures", 0) + 1
    result["successes"] = prev.get("successes", 0) + 1 if result["ok"] else 0
    result["alert"] = result["failures"] >= 3 or bool(prev.get("alert") and result["successes"] < 2)
    row.health = result
    return result


@router.get("/{registry_id}/health")
def registry_health(registry_id: uuid.UUID, db: Session = Depends(get_db)):
    return _get_registry(db, registry_id).health


def probe_all():
    from ..db import SessionLocal
    with SessionLocal() as db:
        rows = db.scalars(select(Registry).where(Registry.status == "active", Registry.type == "harbor")).all()
        for row in rows:
            probe(row, db)
            db.commit()


@router.get("/{registry_id}/repositories", response_model=RegistryRepositoryOut)
def list_repositories(registry_id: uuid.UUID, limit: int = 200, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    try:
        with _adapter(row) as adapter:
            repos = adapter.list_repositories(limit=min(limit, 1000))
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return RegistryRepositoryOut(registry_id=row.id, repositories=repos, total=len(repos))


@router.get("/{registry_id}/artifacts")
def artifacts(registry_id: uuid.UUID, repository: str, db: Session = Depends(get_db)):
    with _adapter(_get_registry(db, registry_id)) as adapter:
        if not isinstance(adapter, HarborAdapter):
            raise HTTPException(422, "仅支持 Harbor")
        return adapter.artifacts(repository)


@router.post("/{registry_id}/artifacts/delete", status_code=204)
def delete_artifact(registry_id: uuid.UUID, body: RegistryArtifactDeleteIn, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id, lock=True)
    if row.type != "harbor" or row.status != "active" or not row.project:
        raise HTTPException(422, "仅支持删除启用的 Harbor 项目制品")
    if row.insecure or not row.endpoint.startswith("https://"):
        raise HTTPException(422, "删除操作要求使用受信任的 HTTPS 仓库")
    repo = repository(body.repository, row.project)
    if body.confirm_name != repo or not DIGEST.fullmatch(body.digest):
        raise HTTPException(422, "确认名称或摘要不匹配")
    if not body.username.strip() or body.username != body.username.strip():
        raise HTTPException(422, "请输入 Harbor 账号")
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(row.endpoint) + ":" + repo})
    # Consider aliases of the same repo and OCI indexes conservatively.
    ref = f"{host(row.endpoint)}/{repo}@{body.digest}"
    known_refs = [ref, *[f"{host(row.endpoint)}/{repo}:{tag}" for tag in body.expected_tags]]
    if "latest" in body.expected_tags:
        known_refs.append(f"{host(row.endpoint)}/{repo}")
    versions = list(db.scalars(select(ImageVersion).where(or_(
        ImageVersion.image_ref.in_(known_refs),
        (ImageVersion.repository == repo) & or_(ImageVersion.digest == body.digest,
            ImageVersion.extras["index_digest"].as_string() == body.digest),
    )).with_for_update()).all())
    version_ids = [v.id for v in versions]
    for version in versions:
        image = db.get(Image, version.image_id, with_for_update=True)
        if not image or image.deleted_at is None or version.status != "disabled":
            raise HTTPException(409, "该制品仍有未删除或未停用的平台注册版本")
    if (db.scalar(select(TemplateRelease.id).join(Template, Template.id == TemplateRelease.template_id).where(
                Template.deleted_at.is_(None), or_(TemplateRelease.image_ref.in_(known_refs),
                TemplateRelease.image_version_id.in_(version_ids))).limit(1))
            or db.scalar(select(Instance.id).where(Instance.deleted_at.is_(None),
                or_(Instance.image_ref.in_(known_refs), Instance.image_version_id.in_(version_ids))).limit(1))
            or db.scalar(select(WorkshopTask.id).where(WorkshopTask.closed_at.is_(None),
                WorkshopTask.base_image_version_id.in_(version_ids)).limit(1))):
        raise HTTPException(409, "该制品已登记或被模板、实例引用，不能从 Harbor 删除")
    if (db.scalar(select(WorkshopSave.id).where(WorkshopSave.repository == repo,
                    WorkshopSave.status.in_(("queued", "stopping", "saving", "pushing"))).limit(1))
            or db.scalar(select(ImageBuild.id).where(ImageBuild.repository == repo,
                    ImageBuild.status.in_(("queued", "building", "pushing"))).limit(1))
            or db.scalar(select(ImageBuild.id).where(ImageBuild.base_image_version_id.in_(version_ids),
                    ImageBuild.status.in_(("queued", "building", "pushing"))).limit(1))):
        raise HTTPException(409, "该制品存在进行中的工坊或构建任务")
    # Credentials are used only for this request and are neither stored nor logged.
    with HarborAdapter(row.endpoint, project=row.project, username=body.username,
                       password=body.password.get_secret_value(), insecure=False) as adapter:
        adapter.delete_artifact(repo, body.digest, body.expected_tags)
    for version in versions:
        version.extras = {**(version.extras or {}), "harbor_deleted_at": datetime.now(timezone.utc).isoformat()}
    db.commit()
    log.info("Harbor artifact deleted registry=%s repository=%r digest=%s user=%r", row.id, repo, body.digest, body.username)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/{registry_id}/tags", response_model=RegistryRepositoryTagsOut)
def list_repository_tags(registry_id: uuid.UUID, repository: str, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id)
    try:
        with _adapter(row) as adapter:
            tags = adapter.list_tags(repository)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return RegistryRepositoryTagsOut(registry_id=row.id, repository=repository, tags=tags)


@router.post("/{registry_id}/repositories/delete-empty", status_code=204)
def delete_empty_repository(registry_id: uuid.UUID, body: RegistryEmptyRepositoryDeleteIn, db: Session = Depends(get_db)):
    row = _get_registry(db, registry_id, lock=True)
    if row.type != "harbor" or row.status != "active" or not row.project or row.insecure or not row.endpoint.startswith("https://"):
        raise HTTPException(422, "仅支持受信任 HTTPS 的启用 Harbor 项目")
    repo = repository(body.repository, row.project)
    if body.confirm_name != repo or not body.username.strip() or body.username != body.username.strip():
        raise HTTPException(422, "确认名称或账号不正确")
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(row.endpoint) + ":" + repo})
    if (db.scalar(select(ImageVersion.id).join(Image).where(Image.deleted_at.is_(None), ImageVersion.repository == repo).limit(1))
            or db.scalar(select(WorkshopSave.id).where(WorkshopSave.repository == repo, WorkshopSave.status.in_(("queued", "stopping", "saving", "pushing"))).limit(1))
            or db.scalar(select(ImageBuild.id).where(ImageBuild.repository == repo, ImageBuild.status.in_(("queued", "building", "pushing"))).limit(1))):
        raise HTTPException(409, "仓库仍有平台注册版本或进行中的任务")
    with HarborAdapter(row.endpoint, project=row.project, username=body.username,
                       password=body.password.get_secret_value(), insecure=False) as adapter:
        adapter.delete_empty_repository(repo)
    log.info("Empty Harbor repository deleted registry=%s repository=%r user=%r", row.id, repo, body.username)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/{registry_id}/import")
def import_from_registry(registry_id: uuid.UUID, body: RegistryImportIn, db: Session = Depends(get_db)):
    """把 registry 中的 ``repository:tag`` 导入为镜像版本（幂等按 digest）。"""
    row = _get_registry(db, registry_id, lock=True)
    binding = (row.endpoint, row.type, row.project, row.credential)
    repo = repository(body.repository.strip("/"), row.project)
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
               {"key": "workshop:repository:" + host(row.endpoint) + ":" + repo})
    index = None
    tag = body.tag.strip()
    # 查 manifest 拿 digest 与大小
    try:
        with _adapter(row) as adapter:
            if isinstance(adapter, HarborAdapter):
                if not body.expected_digest and not tag.startswith("sha256:"):
                    raise HTTPException(422, "请选择制品并提交期望摘要")
                manifest, index = adapter.resolve(repo, tag, body.expected_digest)
            else:
                manifest = adapter.get_manifest(repo, tag)
    except RegistryError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc

    # 读取远端期间，管理员可能已变更连接或停用项目。
    db.refresh(row, with_for_update=True)
    if row.status != "active" or binding != (row.endpoint, row.type, row.project, row.credential):
        raise HTTPException(409, "仓库配置已变化，请重新选择制品")
    # 已有同 registry+repo+digest 的版本则直接返回（幂等）
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"), {"key": f"{row.id}/{repo}"})
    existing = db.scalar(
        select(ImageVersion).join(Image, Image.id == ImageVersion.image_id).where(
            ImageVersion.registry_id == row.id,
            ImageVersion.repository == repo,
            ImageVersion.digest == manifest.digest,
            Image.deleted_at.is_(None),
            ImageVersion.extras["harbor_deleted_at"].as_string().is_(None),
        )
    )
    if existing is not None:
        return {"image_id": str(existing.image_id), "version_id": str(existing.id), "reused": True,
                "digest": existing.digest, "status": existing.status}

    image = db.scalar(select(Image).join(ImageVersion).where(
        ImageVersion.registry_id == row.id, ImageVersion.repository == repo, Image.deleted_at.is_(None)
    ))
    if not image:
        name = body.image_name or repo.split("/")[-1]
        if db.scalar(select(Image.id).where(Image.name.ilike(name), Image.deleted_at.is_(None))):
            raise HTTPException(409, "镜像名已存在，请指定新名称")
        image = Image(id=uuid.uuid4(), name=name, description=body.description, runtime_type="docker", status="draft")
        db.add(image)
        db.flush()
    version_text = (body.version or (manifest.digest[7:23] if ":" in tag else tag))[:40]
    if db.scalar(select(ImageVersion.id).where(ImageVersion.image_id == image.id, ImageVersion.version == version_text)):
        raise HTTPException(409, "版本名已存在，请指定新版本号")
    ref = f"{host(row.endpoint)}/{repo}"
    image_ref = f"{ref}@{manifest.digest}" if row.type == "harbor" else f"{ref}:{tag}"
    version = ImageVersion(
        id=uuid.uuid4(),
        image_id=image.id,
        version=version_text,
        image_ref=image_ref,
        digest=manifest.digest,
        size_bytes=manifest.size,
        registry_id=row.id,
        repository=repo,
        arch="amd64" if row.type == "harbor" else body.arch,
        extras={"tag": tag, "index_digest": index, "media_type": manifest.media_type},
        source="registry",
        status="draft",
        notes=body.notes,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return {"image_id": str(image.id), "version_id": str(version.id), "reused": False, "digest": manifest.digest, "status": version.status}


@router.post("/{registry_id}/prewarm")
def prewarm_registry(registry_id: uuid.UUID, body: RegistryImportIn, db: Session = Depends(get_db)):
    """把 registry 中的镜像按 digest 预拉到节点（供后续启动免拉取）。"""
    row = _get_registry(db, registry_id)
    if row.type == "harbor" or settings.registry_strict:
        raise HTTPException(409, "请按已发布版本预热")
    repo = repository(body.repository.strip("/"))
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
