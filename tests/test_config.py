"""配置守卫：Settings 必须包含 Agent / 控制面在运行时读取的全部字段。

背景：启动批 2 演示栈时发现 `settings.runtime_agent_id` 漏配，导致 Agent 容器
`/healthz` 503 —— 单测绕过了 `__init__` 没抓到。这个测试防止同类回归。
"""

from __future__ import annotations

from app.config import Settings, settings


def test_settings_has_all_attributes_used_by_agent_and_control_plane():
    required = [
        # 控制面 / Agent 共用
        "database_url",
        "api_prefix",
        "admin_prefix",
        "public_base",
        "runtime_enabled",
        "runtime_agent_url",
        "runtime_agent_token",
        "runtime_agent_id",
        "runtime_access_secret",
        "runtime_access_ttl_seconds",
        # Agent 侧
        "runtime_data_dir",
        "runtime_host_data_dir",
        "runtime_network",
        "runtime_network_internal",
        "runtime_vnc_port",
        "runtime_vnc_resolution",
        "runtime_allowed_images",
        "runtime_default_image",
        "runtime_control_url",
        "runtime_join_token",
        "runtime_node_name",
        "runtime_node_endpoint",
        "runtime_node_labels",
        "runtime_node_heartbeat_seconds",
        # 控制面调度 / 维护
        "runtime_scheduler_enabled",
        "runtime_multi_node",
        "runtime_max_sessions_per_actor",
        "runtime_max_desktops_per_actor",
        "runtime_max_headless_per_actor",
        "runtime_max_sessions_per_node",
        "runtime_node_offline_seconds",
        "runtime_dispatch_timeout_seconds",
        "runtime_dispatch_max_attempts",
        "runtime_queue_max_wait_seconds",
        "runtime_maintenance_seconds",
        "runtime_reconcile_grace_seconds",
        "runtime_default_ttl_minutes",
        "runtime_max_ttl_minutes",
        "runtime_cpu",
        "runtime_memory_mb",
        "runtime_headless_cpu",
        "runtime_headless_memory_mb",
        # 批 3：平台开放 API 与回调
        "platform_api_enabled",
        "idempotency_ttl_hours",
        "platform_jwt_leeway_seconds",
        "webhook_enabled",
        "webhook_poll_seconds",
        "webhook_timeout_seconds",
        "webhook_max_attempts",
        "webhook_batch_size",
    ]
    missing = [name for name in required if not hasattr(settings, name)]
    assert missing == [], f"Settings 缺少字段：{missing}"


def test_settings_can_be_instantiated_from_environment(monkeypatch):
    monkeypatch.setenv("RUNTIME_AGENT_ID", "agent-1")
    fresh = Settings()
    assert fresh.runtime_agent_id == "agent-1"
