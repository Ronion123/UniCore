"""UniCore API 数据模型（批 1：镜像目录、资源规格、节点）。

命名较 embodied-sim-platform 去掉了 ``Runtime`` 前缀——在 UniCore 里，
「镜像 / 规格」本来就是一等对象。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ============================ 镜像目录 ============================


class ImageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    runtime_type: Literal["docker"] = "docker"
    base_os: str | None = Field(default=None, max_length=64)
    desktop: str | None = Field(default=None, max_length=64)


class ImageUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    runtime_type: Literal["docker"] | None = None
    base_os: str | None = Field(default=None, max_length=64)
    desktop: str | None = Field(default=None, max_length=64)


class ImageVersionCreate(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    image_ref: str = Field(min_length=1, max_length=300)
    digest: str | None = Field(default=None, max_length=80)
    size_bytes: int = Field(default=0, ge=0)
    os_release: str | None = Field(default=None, max_length=120)
    extras: dict[str, Any] = Field(default_factory=dict)
    desktop_user: str | None = Field(default=None, max_length=40)
    notes: str | None = None


class ImageVersionUpdate(BaseModel):
    image_ref: str | None = Field(default=None, min_length=1, max_length=300)
    digest: str | None = Field(default=None, max_length=80)
    size_bytes: int | None = Field(default=None, ge=0)
    os_release: str | None = Field(default=None, max_length=120)
    extras: dict[str, Any] | None = None
    desktop_user: str | None = Field(default=None, max_length=40)
    notes: str | None = None


class ImageVersionOut(ORM):
    id: uuid.UUID
    image_id: uuid.UUID
    version: str
    image_ref: str
    digest: str | None = None
    size_bytes: int = 0
    os_release: str | None = None
    extras: dict[str, Any] = Field(default_factory=dict)
    desktop_user: str | None = None
    notes: str | None = None
    status: str
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ImageOut(ORM):
    id: uuid.UUID
    name: str
    description: str | None = None
    runtime_type: str
    base_os: str | None = None
    desktop: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    versions: list[ImageVersionOut] = Field(default_factory=list)
    latest_version: ImageVersionOut | None = None


class ImageListOut(BaseModel):
    items: list[ImageOut]
    total: int


# ============================ 资源规格 ============================


class ResourceProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    cpu: int = Field(ge=1, le=16)
    memory_mb: int = Field(ge=1024, le=32768)
    description: str | None = None
    enabled: bool = True
    is_default: bool = False
    sort_order: int = Field(default=0, ge=0, le=10000)


class ResourceProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    cpu: int | None = Field(default=None, ge=1, le=16)
    memory_mb: int | None = Field(default=None, ge=1024, le=32768)
    description: str | None = None
    enabled: bool | None = None
    is_default: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10000)


class ResourceProfileOut(ORM):
    id: uuid.UUID
    name: str
    cpu: int
    memory_mb: int
    description: str | None = None
    enabled: bool
    is_default: bool
    sort_order: int
    created_at: datetime
    updated_at: datetime


class ResourceProfileListOut(BaseModel):
    items: list[ResourceProfileOut]
    total: int


class ImageAvailabilityOut(BaseModel):
    image_id: uuid.UUID
    image_name: str
    runtime_type: str = "docker"
    versions: list[ImageVersionOut] = Field(default_factory=list)


class CatalogAvailableOut(BaseModel):
    images: list[ImageAvailabilityOut] = Field(default_factory=list)
    profiles: list[ResourceProfileOut] = Field(default_factory=list)


# ============================ 节点 ============================


class NodeRegisterIn(BaseModel):
    # 节点名会出现在 /stream/{node}/... URL 中，限制为小写字母/数字/连字符
    name: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$")
    endpoint: str = Field(min_length=1, max_length=300)
    labels: dict[str, Any] = Field(default_factory=dict)
    cpu_total: int = Field(ge=1, le=1024)
    memory_mb_total: int = Field(ge=1024)
    disk_gb_total: int = Field(default=0, ge=0)


class NodeRegisterOut(BaseModel):
    id: uuid.UUID
    token: str


class NodeHeartbeatIn(BaseModel):
    cpu_total: int = Field(ge=1, le=1024)
    memory_mb_total: int = Field(ge=1024)
    disk_gb_total: int = Field(default=0, ge=0)
    labels: dict[str, Any] | None = None


class NodeOut(ORM):
    id: uuid.UUID
    name: str
    endpoint: str
    labels: dict[str, Any]
    cpu_total: int
    memory_mb_total: int
    disk_gb_total: int
    cpu_allocated: int
    memory_mb_allocated: int
    status: str
    last_heartbeat_at: datetime | None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class NodeListOut(BaseModel):
    items: list[NodeOut]
    total: int


# ============================ 会话 / 实例（批 2）============================


class SessionCreateIn(BaseModel):
    """管理端创建会话（批 2 内部接口；批 3 平台 API 会复用同一组字段）。"""

    name: str = Field(default="", max_length=200)
    external_user_id: str = Field(min_length=1, max_length=100)
    external_ref: dict[str, Any] = Field(default_factory=dict)
    template_code: str | None = Field(default=None, max_length=120)
    image_version_id: uuid.UUID
    resource_profile_id: uuid.UUID | None = None
    runtime_class: Literal["interactive_desktop", "headless", "batch"] = "interactive_desktop"
    cpu: int | None = Field(default=None, ge=1, le=16)
    memory_mb: int | None = Field(default=None, ge=1024, le=32768)
    ttl_minutes: int | None = Field(default=None, ge=5, le=480)


class InstanceOut(ORM):
    instance_no: str
    name: str
    runtime_type: str
    status: str
    runtime_class: str
    cpu: int
    memory_mb: int
    runtime_ref: str | None = None
    node_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    expires_at: datetime | None = None
    last_error: str | None = None


class SessionOut(BaseModel):
    session_no: str
    name: str
    external_user_id: str
    external_ref: dict[str, Any] = Field(default_factory=dict)
    template_code: str | None = None
    status: str
    ttl_seconds: int
    expires_at: datetime | None = None
    created_at: datetime
    closed_at: datetime | None = None
    closed_reason: str | None = None
    instances: list[InstanceOut] = Field(default_factory=list)


class SessionListOut(BaseModel):
    items: list[SessionOut]
    total: int


class AccessOut(BaseModel):
    session_no: str
    instance_no: str
    kind: Literal["desktop", "terminal"]
    url: str
    expires_at: datetime


class LogsOut(BaseModel):
    session_no: str
    instance_no: str
    exists: bool
    content: str = ""
    size: int = 0
    truncated: bool = False
