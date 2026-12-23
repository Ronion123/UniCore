"""UniCore API 数据模型（批 1：镜像目录、资源规格、节点）。

命名较 embodied-sim-platform 去掉了 ``Runtime`` 前缀——在 UniCore 里，
「镜像 / 规格」本来就是一等对象。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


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
    registry_id: uuid.UUID | None = None
    repository: str | None = None
    arch: str | None = None
    source: str = "manual"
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
    """管理端创建会话（批 2 内部接口；批 3 起也支持按模板创建）。"""

    name: str = Field(default="", max_length=200)
    external_user_id: str = Field(min_length=1, max_length=100)
    external_ref: dict[str, Any] = Field(default_factory=dict)
    template_code: str | None = Field(default=None, max_length=120)
    image_version_id: uuid.UUID | None = None
    resource_profile_id: uuid.UUID | None = None
    # 缺省 None：按模板 release 的 runtime_class 走；两者都没给才落 interactive_desktop
    runtime_class: Literal["interactive_desktop", "headless", "batch"] | None = None
    cpu: int | None = Field(default=None, ge=1, le=16)
    memory_mb: int | None = Field(default=None, ge=1024, le=32768)
    ttl_minutes: int | None = Field(default=None, ge=5, le=480)


class InstanceOut(ORM):
    instance_no: str
    name: str
    runtime_type: str
    status: str
    runtime_class: str
    access_mode: str = "vnc"
    access_port: int | None = None
    access_path: str | None = None
    cpu: int
    memory_mb: int
    runtime_ref: str | None = None
    image_ref: str | None = None
    image_digest: str | None = None
    pull_task_id: uuid.UUID | None = None
    node_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    created_at: datetime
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
    kind: Literal["desktop", "terminal", "web"]
    url: str
    expires_at: datetime


class LogsOut(BaseModel):
    session_no: str
    instance_no: str
    exists: bool
    content: str = ""
    size: int = 0
    truncated: bool = False


# ============================ 模板（批 3）============================


class TemplateCreateIn(BaseModel):
    code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    runtime_type: Literal["docker"] = "docker"


class TemplateUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    runtime_type: Literal["docker"] | None = None


class TemplateReleaseCreateIn(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    image_version_id: uuid.UUID
    cpu: int | None = Field(default=None, ge=1, le=16)
    memory_mb: int | None = Field(default=None, ge=1024, le=32768)
    runtime_class: Literal["interactive_desktop", "headless", "batch"] = "interactive_desktop"
    # 入口：vnc（KasmVNC 桌面）/ http（code-server 等网页）/ none（无入口）
    access_mode: Literal["vnc", "http", "none"] | None = None
    access_port: int | None = Field(default=None, ge=1, le=65535)
    access_path: str | None = Field(default=None, max_length=200)
    mount_path: str | None = Field(default=None, max_length=300)
    command: list[str] | str | None = None
    env: dict[str, str] | None = None
    probe_path: str | None = Field(default=None, max_length=200)
    probe_timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    allow_reset: bool = False
    notes: str | None = None


class TemplateReleaseOut(ORM):
    id: uuid.UUID
    template_id: uuid.UUID
    version: str
    image_version_id: uuid.UUID | None = None
    image_ref: str
    image_digest: str | None = None
    cpu: int
    memory_mb: int
    runtime_class: str
    access_mode: str = "vnc"
    access_port: int | None = None
    access_path: str | None = None
    mount_path: str = "/workspace"
    command: list[str] | str | None = None
    env: dict[str, str] = Field(default_factory=dict)
    probe_path: str | None = None
    probe_timeout_seconds: int = 60
    allow_reset: bool
    notes: str | None = None
    status: str
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class TemplateOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    runtime_type: str
    status: str
    created_at: datetime
    updated_at: datetime
    releases: list[TemplateReleaseOut] = Field(default_factory=list)
    latest_release: TemplateReleaseOut | None = None
    authorized_platform_ids: list[uuid.UUID] = Field(default_factory=list)


class TemplateListOut(BaseModel):
    items: list[TemplateOut]
    total: int


class TemplateAuthorizeIn(BaseModel):
    platform_id: uuid.UUID


class TemplateAuthorizationOut(ORM):
    id: uuid.UUID
    template_id: uuid.UUID
    platform_id: uuid.UUID
    created_at: datetime


# ============================ 业务平台（批 3）============================


class PlatformCreateIn(BaseModel):
    code: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=1, max_length=120)
    callback_url: str | None = Field(default=None, max_length=500)


class PlatformUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    callback_url: str | None = Field(default=None, max_length=500)
    status: Literal["active", "disabled"] | None = None


class PlatformOut(ORM):
    id: uuid.UUID
    code: str
    name: str
    callback_url: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class PlatformCreateOut(BaseModel):
    platform: PlatformOut
    webhook_secret: str


class PlatformListOut(BaseModel):
    items: list[PlatformOut]
    total: int


class PlatformCredentialCreateIn(BaseModel):
    kid: str = Field(min_length=1, max_length=80)
    public_key_pem: str = Field(min_length=32)


class PlatformCredentialOut(ORM):
    id: uuid.UUID
    platform_id: uuid.UUID
    kid: str
    algorithm: str
    status: str
    created_at: datetime
    revoked_at: datetime | None = None


class PlatformQuotaIn(BaseModel):
    max_sessions: int = Field(ge=0, le=100000)
    max_desktops: int = Field(ge=0, le=100000)
    max_headless: int = Field(ge=0, le=100000)
    max_cpu: int = Field(default=0, ge=0, le=100000)
    max_memory_mb: int = Field(default=0, ge=0, le=100000000)


class PlatformQuotaOut(ORM):
    platform_id: uuid.UUID
    max_sessions: int
    max_desktops: int
    max_headless: int
    max_cpu: int
    max_memory_mb: int


class PlatformDetailOut(BaseModel):
    platform: PlatformOut
    credentials: list[PlatformCredentialOut] = Field(default_factory=list)
    quota: PlatformQuotaOut | None = None


# ============================ 业务平台开放 API（批 3）============================


class ResourceOverrideIn(BaseModel):
    cpu_cores: int | None = Field(default=None, ge=1, le=16)
    memory_mb: int | None = Field(default=None, ge=1024, le=32768)


class PlatformSessionCreateIn(BaseModel):
    template_code: str = Field(min_length=2, max_length=80)
    external_user_id: str | None = Field(default=None, max_length=100)
    session_name: str | None = Field(default=None, max_length=200)
    external_ref: dict[str, Any] = Field(default_factory=dict)
    ttl_minutes: int | None = Field(default=None, ge=5, le=480)
    resource_override: ResourceOverrideIn | None = None
    # 阶段 1 按 1:1 使用；传多个实例会在服务端拒绝（A② 再做多实例编排）
    instances: list[dict[str, Any]] = Field(default_factory=list)


class PlatformSessionAccepted(BaseModel):
    session_no: str
    instance_no: str
    status: str


class PlatformInstanceOut(BaseModel):
    instance_no: str
    name: str
    status: str
    runtime_type: str
    cpu_cores: int
    memory_mb: int
    created_at: datetime
    started_at: datetime | None = None


class PlatformSessionOut(BaseModel):
    session_no: str
    status: str
    session_name: str | None = None
    external_user_id: str
    external_ref: dict[str, Any] = Field(default_factory=dict)
    template_code: str | None = None
    ttl_minutes: int
    created_at: datetime
    expires_at: datetime | None = None
    instances: list[PlatformInstanceOut] = Field(default_factory=list)


class PlatformAccessEntry(BaseModel):
    instance_no: str
    kind: Literal["desktop", "web"]
    url: str
    ticket_expires_at: datetime
    readonly: bool = False


class PlatformAccessOut(BaseModel):
    session_no: str
    entries: list[PlatformAccessEntry] = Field(default_factory=list)


class PlatformTemplateReleaseOut(BaseModel):
    version: str
    cpu_cores: int
    memory_mb: int
    runtime_class: str
    allow_reset: bool


class PlatformTemplateOut(BaseModel):
    template_code: str
    template_id: uuid.UUID
    name: str
    description: str | None = None
    runtime_type: str
    version: str | None = None
    default_resource: PlatformTemplateReleaseOut | None = None
    allow_reset: bool = False
    access_kinds: list[str] = Field(default_factory=lambda: ["desktop"])


class PlatformTemplateListOut(BaseModel):
    items: list[PlatformTemplateOut]
    total: int


class PlatformAvailabilityTemplate(BaseModel):
    template_code: str
    can_create: bool
    reason: str | None = None


class PlatformAvailabilityOut(BaseModel):
    templates: list[PlatformAvailabilityTemplate] = Field(default_factory=list)
    platform_quota: dict[str, Any] = Field(default_factory=dict)


class PlatformDeleteOut(BaseModel):
    session_no: str
    status: str


# ============================ 镜像仓库（Registry v2 / Harbor）============================


class RegistryCreateIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    type: Literal["docker", "harbor", "oci"] = "docker"
    endpoint: str = Field(min_length=1, max_length=300)
    username: str | None = None
    password: str | None = Field(default=None, repr=False)
    project: str | None = Field(default=None, max_length=100, pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
    insecure: bool = False


class RegistryUpdateIn(BaseModel):
    code: str | None = Field(default=None, min_length=2, max_length=40)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    type: Literal["docker", "harbor", "oci"] | None = None
    endpoint: str | None = Field(default=None, min_length=1, max_length=300)
    username: str | None = None
    password: str | None = Field(default=None, repr=False)
    project: str | None = Field(default=None, max_length=100, pattern=r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
    insecure: bool | None = None
    status: Literal["active", "disabled"] | None = None


class RegistryOut(BaseModel):
    project: str | None = None
    configured: bool = False
    health: dict = Field(default_factory=dict)
    id: uuid.UUID
    code: str
    name: str
    type: str
    endpoint: str
    username: str | None = None
    insecure: bool = False
    workshop_default: bool = False
    status: str
    created_at: datetime
    updated_at: datetime


class RegistryListOut(BaseModel):
    items: list[RegistryOut]
    total: int


class RegistryRepositoryOut(BaseModel):
    registry_id: uuid.UUID
    repositories: list[str]
    total: int


class RegistryRepositoryTagsOut(BaseModel):
    registry_id: uuid.UUID
    repository: str
    tags: list[str]


class RegistryArtifactDeleteIn(BaseModel):
    repository: str = Field(min_length=3, max_length=300)
    digest: str = Field(min_length=71, max_length=71)
    expected_tags: list[str] = Field(max_length=1000)
    confirm_name: str = Field(min_length=3, max_length=300)
    username: str = Field(min_length=1, max_length=120)
    password: SecretStr = Field(min_length=1, max_length=512, repr=False)


class RegistryEmptyRepositoryDeleteIn(BaseModel):
    repository: str = Field(min_length=3, max_length=300)
    confirm_name: str = Field(min_length=3, max_length=300)
    username: str = Field(min_length=1, max_length=120)
    password: SecretStr = Field(min_length=1, max_length=512, repr=False)


class RegistryImportIn(BaseModel):
    repository: str = Field(min_length=1, max_length=300)
    tag: str = Field(pattern=r"^(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}|sha256:[a-f0-9]{64})$")
    expected_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    image_name: str | None = Field(default=None, max_length=120)
    version: str | None = Field(default=None, max_length=40)
    description: str | None = None
    arch: str | None = Field(default=None, max_length=64)
    notes: str | None = None


# ============================ 平台使用手册（SOP）============================


class GuideDocCreateIn(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=1, max_length=160)
    module: str = Field(default="", max_length=60)
    summary: str | None = Field(default=None, max_length=500)
    sort_order: int = Field(default=0, ge=0, le=9999)
    status: Literal["published", "draft"] = "published"
    content: list[dict[str, Any]] = Field(default_factory=list)


class GuideDocUpdateIn(BaseModel):
    slug: str | None = Field(default=None, min_length=2, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    module: str | None = Field(default=None, max_length=60)
    summary: str | None = Field(default=None, max_length=500)
    sort_order: int | None = Field(default=None, ge=0, le=9999)
    status: Literal["published", "draft"] | None = None
    content: list[dict[str, Any]] | None = None


class GuideDocOut(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    module: str
    summary: str | None = None
    sort_order: int
    status: str
    content: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class GuideDocListOut(BaseModel):
    items: list[GuideDocOut]
    total: int


# ============================ 镜像构建（Dockerfile → Harbor）============================


class ImageBuildCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    registry_id: uuid.UUID
    repository: str = Field(min_length=2, max_length=300)
    tag: str = Field(min_length=1, max_length=128)
    version: str | None = Field(default=None, max_length=40)
    image_name: str = Field(min_length=1, max_length=120)
    base_image_version_id: uuid.UUID
    instructions: str = Field(default="", max_length=60000)
    allow_network: bool = False
    description: str | None = Field(default=None, max_length=500)


class ImageBuildOut(BaseModel):
    id: uuid.UUID
    name: str
    registry_id: uuid.UUID
    repository: str
    tag: str
    version: str
    base_image_version_id: uuid.UUID
    base_image_ref: str
    instructions: str
    allow_network: bool
    description: str | None = None
    image_name: str
    status: str
    log: str = ""
    digest: str | None = None
    size_bytes: int | None = None
    image_id: uuid.UUID | None = None
    image_version_id: uuid.UUID | None = None
    error: str | None = None
    created_by: str = "console"
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime


class ImageBuildListOut(BaseModel):
    items: list[ImageBuildOut]
    total: int
