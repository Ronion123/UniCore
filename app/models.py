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
    image_ref: Mapped[str] = mapped_column(String(300), nullable=False)
    digest: Mapped[str | None] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    os_release: Mapped[str | None] = mapped_column(String(120))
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
    # 批 1 先用文本；模板表在批 3 落地后改为 template_release_id 外键
    template_code: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=7200)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="local")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(String(32))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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


class Instance(Base, TimestampMixin):
    """真正跑着的一个容器（阶段 1 只支持 docker）。"""

    __tablename__ = "instance"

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
    image_ref: Mapped[str] = mapped_column(String(300), nullable=False)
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
