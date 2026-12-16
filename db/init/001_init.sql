-- UniCore 运行时服务 · 初始 schema（批 1）
-- 目标：PostgreSQL 16（gen_random_uuid() 为内置函数，无需 pgcrypto）
-- 幂等：全部 IF NOT EXISTS，可重复执行。
-- 来源：embodied-sim-platform 的 runtime_* 表演化而来，见 docs/design/0007。

BEGIN;

-- ============================ 节点 ============================
CREATE TABLE IF NOT EXISTS runtime_node (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name                VARCHAR(100) NOT NULL UNIQUE,
    endpoint            VARCHAR(300) NOT NULL,
    token_hash          VARCHAR(64) NOT NULL,
    labels              JSONB NOT NULL DEFAULT '{}'::jsonb,
    cpu_total           INTEGER NOT NULL,
    memory_mb_total     INTEGER NOT NULL,
    disk_gb_total       INTEGER NOT NULL DEFAULT 0,
    cpu_allocated       INTEGER NOT NULL DEFAULT 0,
    memory_mb_allocated INTEGER NOT NULL DEFAULT 0,
    status              VARCHAR(20) NOT NULL DEFAULT 'online',
    last_heartbeat_at   TIMESTAMPTZ,
    last_error          TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_runtime_node_status CHECK (status IN ('online', 'offline', 'draining')),
    CONSTRAINT ck_runtime_node_alloc CHECK (cpu_allocated >= 0 AND memory_mb_allocated >= 0)
);
CREATE INDEX IF NOT EXISTS ix_runtime_node_status ON runtime_node (status, last_heartbeat_at);

-- ============================ 镜像目录 ============================
CREATE TABLE IF NOT EXISTS image (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name          VARCHAR(120) NOT NULL,
    description   TEXT,
    runtime_type  VARCHAR(32) NOT NULL DEFAULT 'docker',
    base_os       VARCHAR(64),
    desktop       VARCHAR(64),
    status        VARCHAR(20) NOT NULL DEFAULT 'draft',
    created_by    VARCHAR(100),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at    TIMESTAMPTZ,
    CONSTRAINT ck_image_status CHECK (status IN ('draft', 'published', 'disabled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_image_name ON image (lower(name)) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS ix_image_status ON image (status) WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS image_version (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    image_id      UUID NOT NULL REFERENCES image(id) ON DELETE CASCADE,
    version       VARCHAR(40) NOT NULL,
    image_ref     VARCHAR(300) NOT NULL,
    digest        VARCHAR(80),
    size_bytes    BIGINT NOT NULL DEFAULT 0,
    os_release    VARCHAR(120),
    extras        JSONB NOT NULL DEFAULT '{}'::jsonb,
    desktop_user  VARCHAR(40),
    notes         TEXT,
    status        VARCHAR(20) NOT NULL DEFAULT 'draft',
    published_at  TIMESTAMPTZ,
    created_by    VARCHAR(100),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_image_version_status CHECK (status IN ('draft', 'published', 'disabled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_image_version ON image_version (image_id, version);
CREATE INDEX IF NOT EXISTS ix_image_version_status ON image_version (image_id, status);

-- ============================ 资源规格 ============================
CREATE TABLE IF NOT EXISTS resource_profile (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name         VARCHAR(120) NOT NULL,
    cpu          INTEGER NOT NULL,
    memory_mb    INTEGER NOT NULL,
    description  TEXT,
    enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    is_default   BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at   TIMESTAMPTZ
);

-- ============================ 会话 ============================
CREATE TABLE IF NOT EXISTS session (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_no        VARCHAR(40) NOT NULL UNIQUE,
    name              VARCHAR(200) NOT NULL,
    external_user_id  VARCHAR(100) NOT NULL,
    external_ref      JSONB NOT NULL DEFAULT '{}'::jsonb,
    template_code     VARCHAR(120),
    status            VARCHAR(20) NOT NULL DEFAULT 'pending',
    ttl_seconds       INTEGER NOT NULL DEFAULT 7200,
    expires_at        TIMESTAMPTZ,
    created_by        VARCHAR(100) NOT NULL DEFAULT 'local',
    closed_at         TIMESTAMPTZ,
    closed_reason     VARCHAR(32),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at        TIMESTAMPTZ,
    CONSTRAINT ck_session_status CHECK (status IN ('pending', 'active', 'closed', 'expired', 'failed'))
);
CREATE INDEX IF NOT EXISTS ix_session_external_user
    ON session (external_user_id, status) WHERE deleted_at IS NULL;

-- ============================ 工作区 ============================
CREATE TABLE IF NOT EXISTS workspace (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_no  VARCHAR(40) NOT NULL UNIQUE,
    session_id    UUID REFERENCES session(id) ON DELETE SET NULL,
    storage_key   VARCHAR(300) NOT NULL,
    quota_gb      INTEGER NOT NULL DEFAULT 20,
    retain_until  TIMESTAMPTZ,
    status        VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at    TIMESTAMPTZ,
    CONSTRAINT ck_workspace_status CHECK (status IN ('active', 'archived', 'deleted'))
);
CREATE INDEX IF NOT EXISTS ix_workspace_session ON workspace (session_id);

-- ============================ 实例 ============================
CREATE TABLE IF NOT EXISTS instance (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    instance_no         VARCHAR(40) NOT NULL UNIQUE,
    session_id          UUID NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    name                VARCHAR(200) NOT NULL,
    runtime_type        VARCHAR(32) NOT NULL DEFAULT 'docker',
    image_version_id    UUID REFERENCES image_version(id) ON DELETE SET NULL,
    image_ref           VARCHAR(300) NOT NULL,
    node_id             UUID REFERENCES runtime_node(id) ON DELETE SET NULL,
    runtime_ref         VARCHAR(200),
    cpu                 INTEGER NOT NULL DEFAULT 4,
    memory_mb           INTEGER NOT NULL DEFAULT 8192,
    cpu_request         INTEGER,
    memory_mb_request   INTEGER,
    runtime_class       VARCHAR(24) NOT NULL DEFAULT 'interactive_desktop',
    quota_units         INTEGER NOT NULL DEFAULT 1,
    workspace_id        UUID REFERENCES workspace(id) ON DELETE SET NULL,
    host_port           INTEGER,
    status              VARCHAR(20) NOT NULL DEFAULT 'queued',
    queued_at           TIMESTAMPTZ,
    scheduled_at        TIMESTAMPTZ,
    placement_attempts  INTEGER NOT NULL DEFAULT 0,
    ttl_seconds         INTEGER NOT NULL DEFAULT 7200,
    expires_at          TIMESTAMPTZ,
    ttl_paused          BOOLEAN NOT NULL DEFAULT FALSE,
    started_at          TIMESTAMPTZ,
    stopped_at          TIMESTAMPTZ,
    last_error          TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at          TIMESTAMPTZ,
    CONSTRAINT ck_instance_class CHECK (runtime_class IN ('interactive_desktop', 'headless', 'batch')),
    CONSTRAINT ck_instance_requests CHECK (
        (cpu_request IS NULL OR cpu_request > 0)
        AND (memory_mb_request IS NULL OR memory_mb_request > 0)
    ),
    CONSTRAINT ck_instance_quota_units CHECK (quota_units > 0)
);
CREATE INDEX IF NOT EXISTS ix_instance_status ON instance (status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_instance_session ON instance (session_id);
CREATE INDEX IF NOT EXISTS ix_instance_queue ON instance (created_at) WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS ix_instance_node ON instance (node_id, status) WHERE deleted_at IS NULL;

-- ============================ 实例事件 ============================
CREATE TABLE IF NOT EXISTS instance_event (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    instance_id  UUID NOT NULL REFERENCES instance(id) ON DELETE CASCADE,
    event        VARCHAR(40) NOT NULL,
    actor        VARCHAR(100) NOT NULL DEFAULT 'local',
    detail       JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_instance_event_instance ON instance_event (instance_id, created_at DESC);

-- ============================ 实例快照 ============================
CREATE TABLE IF NOT EXISTS instance_snapshot (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    instance_id  UUID NOT NULL REFERENCES instance(id) ON DELETE CASCADE,
    reason       VARCHAR(32),
    sha256       VARCHAR(64),
    size         BIGINT NOT NULL DEFAULT 0,
    meta         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by   VARCHAR(100),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_instance_snapshot_instance ON instance_snapshot (instance_id, created_at DESC);

COMMIT;
