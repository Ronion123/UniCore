"""环境模板与发布版本（批 3）。

模型：
- ``template``：对业务平台暴露的稳定入口，按 ``code`` 引用；
- ``template_release``：不可变发布版本；发布时固定 ``image_ref`` 与 ``digest``，
  后续镜像版本变化不影响已发布模板；
- ``template_authorization``：模板授权给哪些平台。

管理端在 ``routers/templates.py``；业务平台通过 ``/api/v1/templates`` 读取授权模板。
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete as sa_delete, func, select
from sqlalchemy.orm import Session

from .image_policy import admit
from .models import (
    Image,
    ImageVersion,
    Platform,
    Template,
    TemplateAuthorization,
    TemplateRelease,
)

CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,79}$")


class TemplateError(RuntimeError):
    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# 模板
# ---------------------------------------------------------------------------


def list_templates(db: Session) -> list[Template]:
    return list(
        db.scalars(
            select(Template).where(Template.deleted_at.is_(None)).order_by(Template.created_at.asc())
        ).all()
    )


def get_template(db: Session, template_id: uuid.UUID) -> Template:
    row = db.get(Template, template_id)
    if row is None or row.deleted_at is not None:
        raise TemplateError("模板不存在", status_code=404)
    return row


def get_template_by_code(db: Session, code: str) -> Template:
    row = db.scalar(select(Template).where(Template.code == code, Template.deleted_at.is_(None)))
    if row is None:
        raise TemplateError("模板不存在", status_code=404)
    return row


def create_template(
    db: Session,
    *,
    code: str,
    name: str,
    description: str | None = None,
    runtime_type: str = "docker",
    actor: str | None = None,
) -> Template:
    normalized = (code or "").strip().lower()
    if not CODE_PATTERN.fullmatch(normalized):
        raise TemplateError("模板 code 只允许小写字母/数字/连字符，2~80 位", status_code=422)
    if db.scalar(select(Template.id).where(Template.code == normalized, Template.deleted_at.is_(None))):
        raise TemplateError("模板 code 已存在", status_code=409)
    row = Template(
        id=uuid.uuid4(),
        code=normalized,
        name=name.strip()[:120],
        description=(description or "").strip() or None,
        runtime_type=runtime_type,
        status="draft",
        created_by=actor,
    )
    db.add(row)
    return row


def delete_template(db: Session, template_id: uuid.UUID) -> None:
    """删除模板（硬删除，级联删发布版本/授权）。

    注意：``template.code`` 有唯一约束，软删除会占住 code 导致无法重建；
    模板只允许在无已发布版本时删除，授权与草稿版本随模板删除即可。
    已有会话仅保留 ``template_code`` 文本，``template_release_id`` 由外键置空。
    """
    row = get_template(db, template_id)
    published = db.scalar(
        select(TemplateRelease.id).where(
            TemplateRelease.template_id == row.id, TemplateRelease.status == "published"
        )
    )
    if published is not None:
        raise TemplateError("模板存在已发布版本，请先停用后再删除", status_code=409)
    db.execute(sa_delete(TemplateAuthorization).where(TemplateAuthorization.template_id == row.id))
    db.execute(sa_delete(TemplateRelease).where(TemplateRelease.template_id == row.id))
    db.delete(row)


# ---------------------------------------------------------------------------
# 发布版本
# ---------------------------------------------------------------------------


def get_release(db: Session, release_id: uuid.UUID) -> TemplateRelease:
    row = db.get(TemplateRelease, release_id)
    if row is None:
        raise TemplateError("模板版本不存在", status_code=404)
    return row


def list_releases(db: Session, template_id: uuid.UUID) -> list[TemplateRelease]:
    return list(
        db.scalars(
            select(TemplateRelease)
            .where(TemplateRelease.template_id == template_id)
            .order_by(TemplateRelease.created_at.desc())
        ).all()
    )


def create_release(
    db: Session,
    template_id: uuid.UUID,
    *,
    version: str,
    image_version_id: uuid.UUID,
    cpu: int | None = None,
    memory_mb: int | None = None,
    runtime_class: str = "interactive_desktop",
    access_mode: str | None = None,
    access_port: int | None = None,
    access_path: str | None = None,
    mount_path: str | None = None,
    command: list[str] | str | None = None,
    env: dict[str, str] | None = None,
    probe_path: str | None = None,
    probe_timeout_seconds: int | None = None,
    allow_reset: bool = False,
    notes: str | None = None,
    actor: str | None = None,
) -> TemplateRelease:
    template = get_template(db, template_id)
    version_text = (version or "").strip()
    if not version_text:
        raise TemplateError("版本号不能为空", status_code=422)
    exists = db.scalar(
        select(TemplateRelease.id).where(
            TemplateRelease.template_id == template.id, TemplateRelease.version == version_text
        )
    )
    if exists is not None:
        raise TemplateError("模板版本已存在", status_code=409)

    image_version = db.get(ImageVersion, image_version_id)
    if image_version is None or image_version.status != "published":
        raise TemplateError("镜像版本不存在或未发布", status_code=422)
    image = db.get(Image, image_version.image_id)
    if image is None or image.deleted_at is not None or image.status != "published":
        raise TemplateError("镜像未发布或已删除", status_code=422)

    # 入口默认值：按 runtime_class 推断（旧行为兼容）
    default_access = "vnc" if runtime_class == "interactive_desktop" else "none"
    mode = (access_mode or default_access).strip().lower()
    if mode not in ("vnc", "http", "none"):
        raise TemplateError("access_mode 必须是 vnc / http / none", status_code=422)
    port = int(access_port) if access_port else (8080 if mode == "http" else (6901 if mode == "vnc" else None))
    if mode == "http" and not (1 <= port <= 65535):
        raise TemplateError("access_port 不合法", status_code=422)
    mount = (mount_path or "/workspace").strip() or "/workspace"
    if not mount.startswith("/"):
        raise TemplateError("mount_path 必须是绝对路径", status_code=422)
    env_clean: dict[str, str] = {}
    for key, value in (env or {}).items():
        k = str(key).strip()
        if not k or k in ("PATH", "HOME", "HOSTNAME") or len(k) > 128:
            continue
        env_clean[k] = str(value)[:4096]
    cmd = command
    if isinstance(cmd, str):
        cmd = cmd.strip() or None
    elif isinstance(cmd, list):
        cmd = [str(item) for item in cmd if str(item).strip()] or None
    else:
        cmd = None
    probe = (probe_path or "").strip() or None
    timeout = int(probe_timeout_seconds) if probe_timeout_seconds else 60

    row = TemplateRelease(
        id=uuid.uuid4(),
        template_id=template.id,
        version=version_text,
        image_version_id=image_version.id,
        image_ref=image_version.image_ref,
        image_digest=image_version.digest,
        cpu=int(cpu or 4),
        memory_mb=int(memory_mb or 8192),
        runtime_class=runtime_class,
        access_mode=mode,
        access_port=port,
        access_path=(access_path or "").strip() or None,
        mount_path=mount,
        command=cmd,
        env=env_clean,
        probe_path=probe,
        probe_timeout_seconds=timeout,
        allow_reset=bool(allow_reset),
        notes=(notes or "").strip() or None,
        status="draft",
        created_by=actor,
    )
    db.add(row)
    return row


def publish_release(db: Session, release_id: uuid.UUID) -> TemplateRelease:
    row = get_release(db, release_id)
    if row.status == "published":
        return row
    if row.status != "draft":
        raise TemplateError("只有草稿版本可以发布", status_code=409)
    admit(db, db.get(ImageVersion, row.image_version_id), release=row)
    row.status = "published"
    row.published_at = _now()
    db.add(row)
    template = db.get(Template, row.template_id)
    if template is not None and template.deleted_at is None:
        template.status = "published"
        db.add(template)
    return row


def disable_release(db: Session, release_id: uuid.UUID) -> TemplateRelease:
    row = get_release(db, release_id)
    if row.status == "disabled":
        return row
    row.status = "disabled"
    db.add(row)
    other = db.scalar(
        select(TemplateRelease.id).where(
            TemplateRelease.template_id == row.template_id,
            TemplateRelease.status == "published",
            TemplateRelease.id != row.id,
        )
    )
    template = db.get(Template, row.template_id)
    if template is not None and template.deleted_at is None and other is None:
        template.status = "disabled"
        db.add(template)
    return row


# ---------------------------------------------------------------------------
# 授权
# ---------------------------------------------------------------------------


def authorize(db: Session, template_id: uuid.UUID, platform_id: uuid.UUID) -> TemplateAuthorization:
    template = get_template(db, template_id)
    platform = db.get(Platform, platform_id)
    if platform is None:
        raise TemplateError("平台不存在", status_code=404)
    existing = db.scalar(
        select(TemplateAuthorization).where(
            TemplateAuthorization.template_id == template.id,
            TemplateAuthorization.platform_id == platform.id,
        )
    )
    if existing is not None:
        return existing
    row = TemplateAuthorization(id=uuid.uuid4(), template_id=template.id, platform_id=platform.id)
    db.add(row)
    return row


def revoke_authorization(db: Session, template_id: uuid.UUID, platform_id: uuid.UUID) -> None:
    db.execute(
        sa_delete(TemplateAuthorization).where(
            TemplateAuthorization.template_id == template_id,
            TemplateAuthorization.platform_id == platform_id,
        )
    )


def list_authorizations(db: Session, template_id: uuid.UUID) -> list[TemplateAuthorization]:
    return list(
        db.scalars(
            select(TemplateAuthorization)
            .where(TemplateAuthorization.template_id == template_id)
            .order_by(TemplateAuthorization.created_at.asc())
        ).all()
    )


def is_authorized(db: Session, template_id: uuid.UUID, platform_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(TemplateAuthorization.id).where(
                TemplateAuthorization.template_id == template_id,
                TemplateAuthorization.platform_id == platform_id,
            )
        )
        is not None
    )


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def resolve_release(
    db: Session,
    *,
    template_code: str | None = None,
    template_id: uuid.UUID | None = None,
    platform_id: uuid.UUID | None = None,
    version: str | None = None,
) -> tuple[Template, TemplateRelease]:
    """解析出可用的发布版本。

    - 平台调用：必须已授权；
    - 未指定 version：取最新已发布版本（published_at 倒序）；
    - 模板本身被停用/删除则不可用。
    """
    if template_id is not None:
        template = get_template(db, template_id)
    elif template_code:
        template = get_template_by_code(db, template_code)
    else:
        raise TemplateError("缺少模板标识", status_code=422)

    if template.deleted_at is not None or template.status != "published":
        raise TemplateError("模板尚未发布", status_code=422)
    if platform_id is not None and not is_authorized(db, template.id, platform_id):
        raise TemplateError("模板未授权给该平台", status_code=403)

    stmt = select(TemplateRelease).where(
        TemplateRelease.template_id == template.id, TemplateRelease.status == "published"
    )
    if version:
        stmt = stmt.where(TemplateRelease.version == version)
        release = db.scalar(stmt)
    else:
        release = db.scalar(stmt.order_by(TemplateRelease.published_at.desc()).limit(1))
    if release is None:
        raise TemplateError("模板没有可用的已发布版本", status_code=404)
    return template, release


def release_summary(release: TemplateRelease) -> dict:
    """别名：给路由层用的稳定结构。"""
    return {
        "id": release.id,
        "version": release.version,
        "cpu_cores": release.cpu,
        "memory_mb": release.memory_mb,
        "runtime_class": release.runtime_class,
        "allow_reset": release.allow_reset,
        "published_at": release.published_at,
    }
