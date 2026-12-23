"""UniCore 运行时服务数据模型。

批 1：控制面所需 9 张表。
- 自 embodied-sim-platform 搬来：`runtime_node` / `image` / `image_version` /
  `resource_profile` / `instance_event` / `instance_snapshot`
- 由 `runtime_session` 拆分：`session` + `instance`（阶段 1 按 1:1 使用）
- 新增：`workspace`（独立生命周期）

文档：docs/design/0007-容器资源管理抽取清单.md
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

# 注意：目标库是 PostgreSQL 16（无内置 uuidv7()），主键用 Python 侧 uuid4，
# SQL 侧 DEFAULT gen_random_uuid()（PG 13+ 内置）。
UUID_PK = dict(primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ============================ 节点 ============================


class RuntimeNode(Base, TimestampMixin):
    """一台可承载容器的节点。

    容量以 Agent 心跳上报的实际探测值为准；cpu_allocated / memory_mb_allocated
    是控制面的分配账，分配/释放必须在事务里原子更新。
    """

    __tablename__ = "runtime_node"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    endpoint: Mapped[str] = mapped_column(String(300), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    labels: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    cpu_total: Mapped[int] = mapped_column(Integer, nullable=False)
    memory_mb_total: Mapped[int] = mapped_column(Integer, nullable=False)
    disk_gb_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    cpu_allocated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    memory_mb_allocated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="online", server_default=text("'online'")
    )
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


# ============================ 镜像目录 ============================


class Registry(Base, TimestampMixin):
    """镜像仓库（Docker Registry v2 / Harbor 兼容）。"""

    __tablename__ = "registry"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="docker", server_default=text("'docker'")
    )
    endpoint: Mapped[str] = mapped_column(String(300), nullable=False)
    username: Mapped[str | None] = mapped_column(String(120))
    password: Mapped[str | None] = mapped_column(String(300))  # legacy migration only
    project: Mapped[str | None] = mapped_column(String(100))
    credential: Mapped[str | None] = mapped_column(Text)
    health: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    insecure: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    workshop_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'")
    )


class Image(Base, TimestampMixin):
    """镜像逻辑条目（一个名字下挂多个版本）。"""

    __tablename__ = "image"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # 由 source 的 engine 泛化而来；阶段 1 只有 docker
    runtime_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="docker", server_default=text("'docker'")
    )
    base_os: Mapped[str | None] = mapped_column(String(64))
    desktop: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_by: Mapped[str | None] = mapped_column(String(100))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImageVersion(Base, TimestampMixin):
    """不可变发布版本；草稿可改。"""

    __tablename__ = "image_version"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    image_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("image.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    image_ref: Mapped[str] = mapped_column(Text, nullable=False)
    digest: Mapped[str | None] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    os_release: Mapped[str | None] = mapped_column(String(120))
    # 镜像来源：registry_id + repository（仓库路径）+ arch + source（manual/registry）
    registry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("registry.id", ondelete="SET NULL")
    )
    repository: Mapped[str | None] = mapped_column(String(300))
    arch: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="manual", server_default=text("'manual'")
    )
    # 引擎相关扩展字段（原 ros_distro / gazebo_version 收敛到这里）
    extras: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    desktop_user: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(100))

    __table_args__ = (
        Index("uq_image_version", "image_id", "version", unique=True),
    )


# ============================ 资源规格 ============================


class ResourceProfile(Base, TimestampMixin):
    """CPU / 内存预设。"""

    __tablename__ = "resource_profile"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    cpu: Mapped[int] = mapped_column(Integer, nullable=False)
    memory_mb: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ============================ 会话 / 工作区 / 实例 ============================


class Session(Base, TimestampMixin):
    """一次环境使用。业务平台唯一持有的标识是 ``session_no``。"""

    __tablename__ = "session"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    session_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 平台传入的外部用户标识——配额、归属、审计的维度（UniCore 不建账号）
    external_user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    external_ref: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    template_code: Mapped[str | None] = mapped_column(String(120))
    template_release_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("template_release.id", ondelete="SET NULL")
    )
    platform_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=7200)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="local")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(String(32))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkshopTask(Base, TimestampMixin):
    """An isolated customization session pinned to a published template release."""

    __tablename__ = "workshop_task"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    request_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    base_template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("template.id"), nullable=False)
    base_release_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("template_release.id"), nullable=False)
    base_image_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("image_version.id"), nullable=False)
    base_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("session.id"), nullable=False, unique=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkshopSave(Base, TimestampMixin):
    __tablename__ = "workshop_save"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workshop_task.id"), nullable=False)
    request_key: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    registry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("registry.id"), nullable=False)
    repository: Mapped[str] = mapped_column(String(300), nullable=False)
    tag: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    image_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    digest: Mapped[str | None] = mapped_column(String(80))
    image_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("image_version.id"))
    validation_session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("session.id"))
    validation_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    template_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("template.id"))
    template_release_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("template_release.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workspace(Base, TimestampMixin):
    """学生/用户数据。独立生命周期：删实例不删工作区。"""

    __tablename__ = "workspace"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    workspace_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("session.id", ondelete="SET NULL")
    )
    storage_key: Mapped[str] = mapped_column(String(300), nullable=False)
    quota_gb: Mapped[int] = mapped_column(Integer, nullable=False, default=20, server_default=text("20"))
    retain_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImagePullTask(Base, TimestampMixin):
    __tablename__ = "image_pull_task"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("image_version.id"))
    node_key: Mapped[str] = mapped_column(String(100))
    image_ref: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str | None] = mapped_column(Text)


class Instance(Base, TimestampMixin):
    """真正跑着的一个容器（阶段 1 只支持 docker）。"""

    __tablename__ = "instance"
    image_digest: Mapped[str | None] = mapped_column(String(80))
    pull_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("image_pull_task.id"))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    instance_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("session.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    runtime_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="docker", server_default=text("'docker'")
    )
    image_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("image_version.id", ondelete="SET NULL")
    )
    image_ref: Mapped[str] = mapped_column(Text, nullable=False)
    node_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runtime_node.id", ondelete="SET NULL")
    )
    # 容器名/容器 ID；仅控制面内部可见
    runtime_ref: Mapped[str | None] = mapped_column(String(200))
    cpu: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    memory_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=8192)
    # 准入依据：cpu/memory_mb 是上限，*_request 是调度与配额使用的请求值
    cpu_request: Mapped[int | None] = mapped_column(Integer)
    memory_mb_request: Mapped[int | None] = mapped_column(Integer)
    # interactive_desktop / headless / batch
    runtime_class: Mapped[str] = mapped_column(
        String(24), nullable=False, default="interactive_desktop",
        server_default=text("'interactive_desktop'"),
    )
    # 入口快照（创建会话时从模板发布版本复制）：vnc / http / none
    access_mode: Mapped[str] = mapped_column(
        String(12), nullable=False, default="vnc", server_default=text("'vnc'")
    )
    access_port: Mapped[int | None] = mapped_column(Integer)
    access_path: Mapped[str | None] = mapped_column(String(200))
    quota_units: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspace.id", ondelete="SET NULL")
    )
    host_port: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default=text("'queued'")
    )
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    placement_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    # 容器丢失后由对账重建的次数（超过上限则置 failed，避免无限重建）
    rebuild_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=7200)
    # TTL 的执行字段（创建时从 session.expires_at 复制；暂停 TTL 时跳过回收）
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ttl_paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InstanceEvent(Base):
    """实例生命周期事件；append-only，供审计与排障。"""

    __tablename__ = "instance_event"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("instance.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False, default="local")
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InstanceSnapshot(Base):
    """实例快照 / 重建基线记录（批 2 使用；批 1 先落表）。"""

    __tablename__ = "instance_snapshot"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("instance.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(String(32))
    sha256: Mapped[str | None] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---- 索引（与 db/init/001_init.sql 保持一致）----

Index("ix_runtime_node_status", RuntimeNode.status, RuntimeNode.last_heartbeat_at)
Index("ix_instance_status", Instance.status, Instance.created_at.desc())
Index("ix_instance_session", Instance.session_id)
Index("ix_instance_queue", Instance.created_at, postgresql_where=text("status = 'queued'"))
Index(
    "ix_instance_node",
    Instance.node_id,
    Instance.status,
    postgresql_where=text("deleted_at IS NULL"),
)
Index(
    "ix_session_external_user",
    Session.external_user_id,
    Session.status,
    postgresql_where=text("deleted_at IS NULL"),
)


# ============================ 模板（批 3）============================


class Template(Base, TimestampMixin):
    """环境模板：对业务平台暴露的稳定入口（按 code 引用）。"""

    __tablename__ = "template"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    code: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    runtime_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="docker", server_default=text("'docker'")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default=text("'draft'")
    )
    created_by: Mapped[str | None] = mapped_column(String(100))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TemplateRelease(Base, TimestampMixin):
    """模板发布版本：发布后不可改，固定镜像引用与 digest。"""

    __tablename__ = "template_release"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("template.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    image_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("image_version.id", ondelete="SET NULL")
    )
    # 发布时快照：镜像引用与 digest 固定，后续镜像版本变更不影响已发布模板
    image_ref: Mapped[str] = mapped_column(Text, nullable=False)
    image_digest: Mapped[str | None] = mapped_column(String(80))
    cpu: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    memory_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=8192)
    runtime_class: Mapped[str] = mapped_column(
        String(24), nullable=False, default="interactive_desktop",
        server_default=text("'interactive_desktop'"),
    )
    # 入口类型：vnc（KasmVNC 桌面）/ http（code-server 等网页）/ none（无入口）
    access_mode: Mapped[str] = mapped_column(
        String(12), nullable=False, default="vnc", server_default=text("'vnc'")
    )
    # http 入口的容器内端口（vnc 固定 6901，无需填）
    access_port: Mapped[int | None] = mapped_column(Integer)
    # http 入口根路径（可选，如 /code）
    access_path: Mapped[str | None] = mapped_column(String(200))
    # 工作区挂载点：默认 /workspace；可配 /home/coder/project 等
    mount_path: Mapped[str] = mapped_column(
        String(300), nullable=False, default="/workspace", server_default=text("'/workspace'")
    )
    # http / none 入口的自定义启动命令（JSON 数组或字符串；空 = 镜像默认入口）
    command: Mapped[list | str | None] = mapped_column(JSONB)
    # 额外环境变量（只允许字符串值）
    env: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # http 入口就绪探测路径 / 超时
    probe_path: Mapped[str | None] = mapped_column(String(200))
    probe_timeout_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=60, server_default=text("60")
    )
    allow_reset: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", server_default=text("'draft'")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(100))

    __table_args__ = (Index("uq_template_release", "template_id", "version", unique=True),)


class TemplateAuthorization(Base):
    """模板授权给哪些业务平台使用。"""

    __tablename__ = "template_authorization"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("template.id", ondelete="CASCADE"), nullable=False
    )
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (Index("uq_template_authorization", "template_id", "platform_id", unique=True),)


# ============================ 业务平台接入（批 3）============================


class Platform(Base, TimestampMixin):
    """接入的业务平台。"""

    __tablename__ = "platform"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    code: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    callback_url: Mapped[str | None] = mapped_column(String(500))
    # 回调签名密钥（HMAC-SHA256）；创建平台时生成，仅创建/轮换时返回一次
    webhook_secret: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default=text("'active'")
    )


class PlatformCredential(Base):
    """平台验签公钥（RS256）。"""

    __tablename__ = "platform_credential"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="CASCADE"), nullable=False
    )
    kid: Mapped[str] = mapped_column(String(80), nullable=False)
    public_key_pem: Mapped[str] = mapped_column(Text, nullable=False)
    algorithm: Mapped[str] = mapped_column(String(16), nullable=False, default="RS256")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("uq_platform_credential_kid", "platform_id", "kid", unique=True),)


class PlatformQuota(Base, TimestampMixin):
    """平台级配额上限（同时在线实例数 / 规格上限）。"""

    __tablename__ = "platform_quota"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    max_sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_desktops: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    max_headless: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_cpu: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_memory_mb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class IdempotencyRecord(Base):
    """平台写操作幂等记录（24h）。"""

    __tablename__ = "idempotency_record"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    session_no: Mapped[str] = mapped_column(String(40), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("uq_idempotency_platform_key", "platform_id", "idempotency_key", unique=True),)


# ============================ 回调 webhook（批 3）============================


class WebhookEvent(Base):
    """回调事件投递队列（outbox）。"""

    __tablename__ = "webhook_event"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    platform_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("platform.id", ondelete="CASCADE"), nullable=False
    )
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    session_no: Mapped[str] = mapped_column(String(40), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


Index("ix_webhook_event_due", WebhookEvent.status, WebhookEvent.next_attempt_at)
Index("ix_template_release_status", TemplateRelease.template_id, TemplateRelease.status)
Index("ix_idempotency_expires", IdempotencyRecord.expires_at)


# ============================ 平台使用手册（SOP）============================


class GuideDoc(Base, TimestampMixin):
    """平台使用手册 / SOP 文档（控制台「文档管理」维护）。"""

    __tablename__ = "guide_doc"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    module: Mapped[str] = mapped_column(String(60), nullable=False, default="", server_default=text("''"))
    summary: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="published", server_default=text("'published'")
    )
    content: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))


# ============================ 镜像构建（Dockerfile → Harbor）============================


class ImageBuild(Base, TimestampMixin):
    """一次「Dockerfile 构建 → 推送 Harbor → 生成镜像版本草稿」任务。"""

    __tablename__ = "image_build"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), **UUID_PK)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    registry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("registry.id", ondelete="CASCADE"), nullable=False
    )
    repository: Mapped[str] = mapped_column(String(300), nullable=False)
    tag: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    base_image_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("image_version.id"), nullable=False
    )
    base_image_ref: Mapped[str] = mapped_column(Text, nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    allow_network: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    description: Mapped[str | None] = mapped_column(Text)
    image_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", server_default=text("'queued'")
    )
    log: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default=text("''"))
    digest: Mapped[str | None] = mapped_column(String(80))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    image_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("image.id"))
    image_version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("image_version.id"))
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(
        String(100), nullable=False, default="console", server_default=text("'console'")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
