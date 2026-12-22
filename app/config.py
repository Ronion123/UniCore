from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """UniCore 运行时服务配置。

    env 前缀不设，环境变量直接用字段名大写（如 ``DATABASE_URL``）。
    """

    model_config = SettingsConfigDict(env_file=(".env",), extra="ignore", populate_by_name=True)

    app_name: str = "UniCore Runtime"
    app_version: str = "0.1.0"
    env: Literal["development", "production", "test"] = "development"

    # 管理端 API 前缀；业务平台 API 前缀（批 3 启用 /api/v1）
    api_prefix: str = "/api/v1"
    admin_prefix: str = "/api/admin/v1"

    database_url: str = "postgresql+psycopg://unicore:unicore@127.0.0.1:5432/unicore"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # ---- 运行时（搬自 embodied-sim-platform；只保留容器资源相关项）----
    runtime_enabled: bool = False
    runtime_agent_url: str = "http://127.0.0.1:8100"
    # 同一 Docker 宿主跑多个 Agent 时用于隔离容器；独立主机留空
    runtime_agent_id: str = ""
    runtime_agent_token: str = "dev-only-runtime-agent-token"
    runtime_access_secret: str = "dev-only-runtime-access-secret"
    runtime_access_ttl_seconds: int = 900

    # 节点 Agent 侧容器运行参数
    runtime_network: str = "unicore-runtime"
    # 运行网络是否禁止出网（sim 原实现为 internal=True；UniCore 默认允许出网，按需开启）
    runtime_network_internal: bool = False
    runtime_isolate_networks: bool = False
    runtime_frame_origins: str = ""
    # 允许运行的镜像清单（逗号分隔）；留空表示只校验「本地存在」
    runtime_allowed_images: str = ""
    # 节点默认镜像（用于资源面板展示 / 状态检查），留空则不检查
    runtime_default_image: str = ""
    runtime_data_dir: str = ".tmp/runtime-data"
    runtime_host_data_dir: str = ""
    runtime_vnc_port: int = 6901
    runtime_vnc_resolution: str = "2560x1440"
    # 容器内 /proc 虚拟化（lxcfs）：宿主机已装并运行 lxcfs、且 Agent 能读到该目录时自动挂载，
    # 让容器内 free / top / uptime 等看到的是自己的 meminfo / cpuinfo / stat，而不是宿主机全局值
    runtime_lxcfs_dir: str = "/var/lib/lxcfs/proc"
    # 用 cpuset 把容器绑定到前 N 个核（N = 实例 CPU 限额），使容器内 nproc / cpuinfo 反映限额；
    # 真正的 CPU 上限仍由 cgroup cpu.max（nano_cpus）强制
    runtime_cpu_pinning: bool = True
    # 工作区卷（硬配额）：每实例一块 loop 镜像（ext4，容量 = workspace.quota_gb），
    # 容器内 df -h /workspace 显示固定容量、写满 ENOSPC。由一次性 privileged helper 容器
    # 在宿主机挂载命名空间里创建/挂载；留空或 helper 镜像不存在时退化为普通目录 bind。
    runtime_workspace_volume_helper_image: str = "unicore/volume-helper:local"
    # 默认配额（GB）；不传 quota 时使用（与 DB workspace.quota_gb 默认 20 一致）
    runtime_workspace_quota_gb: int = 20
    # 是否在 Agent 启动时把已存在但未挂载的卷重新挂回
    runtime_workspace_volume_repair: bool = True
    # 镜像仓库（Docker Registry v2 / Harbor）适配器超时
    registry_timeout_seconds: float = 20.0
    registry_ca_file: str = ""
    registry_key_file: str = ""
    registry_pull_file: str = ""
    registry_signing_file: str = ""
    registry_verify_file: str = ""
    registry_pull_timeout_seconds: int = 1800
    registry_strict: bool = False
    # 镜像构建（build worker）：publisher robot 凭证 + 超时 / 轮询
    registry_publish_file: str = ""
    runtime_build_timeout_seconds: int = 900
    runtime_build_poll_seconds: float = 2.0
    runtime_managed_label: str = "com.unicore.managed"

    # 规格默认值
    runtime_default_ttl_minutes: int = 120
    runtime_max_ttl_minutes: int = 480
    runtime_cpu: int = 4
    runtime_memory_mb: int = 8192
    runtime_headless_cpu: int = 2
    runtime_headless_memory_mb: int = 4096
    runtime_max_cpu_per_session: int = 8
    runtime_max_memory_mb_per_session: int = 16384

    # 维护循环
    runtime_maintenance_seconds: int = 30
    runtime_reconcile_grace_seconds: int = 120
    # 容器丢失后自动重建的最大次数（0 = 禁用自动重建，保持原「置失败」行为）
    runtime_rebuild_max_attempts: int = 3
    runtime_auto_close_idle: bool = True
    runtime_idle_timeout_seconds: int = 300
    runtime_idle_grace_seconds: int = 90

    # 调度 / 多节点
    runtime_scheduler_enabled: bool = False
    runtime_multi_node: bool = False
    runtime_max_sessions_per_actor: int = 1
    runtime_max_desktops_per_actor: int = 1
    runtime_max_headless_per_actor: int = 3
    runtime_max_sessions_per_node: int = 45
    runtime_node_heartbeat_seconds: int = 5
    runtime_node_offline_seconds: int = 20
    runtime_dispatch_timeout_seconds: int = 300
    runtime_dispatch_max_attempts: int = 3
    runtime_scheduler_workers: int = 4
    runtime_queue_max_wait_seconds: int = 1800

    # 节点注册 / 管理
    runtime_join_token: str = ""
    runtime_admin_token: str = ""
    runtime_control_url: str = ""
    runtime_node_name: str = ""
    runtime_node_endpoint: str = ""
    runtime_node_labels: str = ""

    # 浏览器可见路径前缀（反代场景，如 /unicore）；空表示根路径
    public_base: str = ""
    # 控制台静态页的来源（CORS）；本地演示默认放开
    cors_allow_origins: str = "*"
    # 单机演示：控制台把相对桌面 URL 拼到该地址上（生产配网关时留空）
    console_agent_base: str = ""

    # ---- 业务平台开放 API（批 3）----
    platform_api_enabled: bool = True
    # Idempotency-Key 保留时长
    idempotency_ttl_hours: int = 24
    # 平台 JWT 校验允许的时钟偏差（秒）
    platform_jwt_leeway_seconds: int = 60

    # ---- 回调 webhook（批 3）----
    webhook_enabled: bool = True
    webhook_poll_seconds: int = 5
    webhook_timeout_seconds: int = 10
    webhook_max_attempts: int = 6
    webhook_batch_size: int = 20


settings = Settings()
