-- UniCore 批 3：模板层 + 业务平台接入 + 回调
-- 幂等：全部 IF NOT EXISTS，可重复执行。

BEGIN;

-- ============================ 模板 ============================
CREATE TABLE IF NOT EXISTS template (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code          VARCHAR(80) NOT NULL UNIQUE,
    name          VARCHAR(120) NOT NULL,
    description   TEXT,
    runtime_type  VARCHAR(32) NOT NULL DEFAULT 'docker',
    status        VARCHAR(20) NOT NULL DEFAULT 'draft',
    created_by    VARCHAR(100),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at    TIMESTAMPTZ,
    CONSTRAINT ck_template_status CHECK (status IN ('draft', 'published', 'disabled'))
);
CREATE INDEX IF NOT EXISTS ix_template_status ON template (status) WHERE deleted_at IS NULL;

-- ============================ 业务平台 ============================
CREATE TABLE IF NOT EXISTS platform (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            VARCHAR(60) NOT NULL UNIQUE,
    name            VARCHAR(120) NOT NULL,
    callback_url    VARCHAR(500),
    webhook_secret  VARCHAR(128),
    status          VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_platform_status CHECK (status IN ('active', 'disabled'))
);

CREATE TABLE IF NOT EXISTS platform_credential (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id     UUID NOT NULL REFERENCES platform(id) ON DELETE CASCADE,
    kid             VARCHAR(80) NOT NULL,
    public_key_pem  TEXT NOT NULL,
    algorithm       VARCHAR(16) NOT NULL DEFAULT 'RS256',
    status          VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at      TIMESTAMPTZ,
    CONSTRAINT ck_platform_credential_status CHECK (status IN ('active', 'revoked'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_credential_kid ON platform_credential (platform_id, kid);

CREATE TABLE IF NOT EXISTS platform_quota (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id     UUID NOT NULL UNIQUE REFERENCES platform(id) ON DELETE CASCADE,
    max_sessions    INTEGER NOT NULL DEFAULT 100,
    max_desktops    INTEGER NOT NULL DEFAULT 50,
    max_headless    INTEGER NOT NULL DEFAULT 100,
    max_cpu         INTEGER NOT NULL DEFAULT 0,
    max_memory_mb   INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_platform_quota_nonneg CHECK (
        max_sessions >= 0 AND max_desktops >= 0 AND max_headless >= 0
        AND max_cpu >= 0 AND max_memory_mb >= 0
    )
);

-- ============================ 模板发布与授权 ============================
CREATE TABLE IF NOT EXISTS template_release (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id       UUID NOT NULL REFERENCES template(id) ON DELETE CASCADE,
    version           VARCHAR(40) NOT NULL,
    image_version_id  UUID REFERENCES image_version(id) ON DELETE SET NULL,
    image_ref         VARCHAR(300) NOT NULL,
    image_digest      VARCHAR(80),
    cpu               INTEGER NOT NULL DEFAULT 4,
    memory_mb         INTEGER NOT NULL DEFAULT 8192,
    runtime_class     VARCHAR(24) NOT NULL DEFAULT 'interactive_desktop',
    allow_reset       BOOLEAN NOT NULL DEFAULT FALSE,
    notes             TEXT,
    status            VARCHAR(20) NOT NULL DEFAULT 'draft',
    published_at      TIMESTAMPTZ,
    created_by        VARCHAR(100),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_template_release_status CHECK (status IN ('draft', 'published', 'disabled')),
    CONSTRAINT ck_template_release_class CHECK (runtime_class IN ('interactive_desktop', 'headless', 'batch'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_template_release ON template_release (template_id, version);
CREATE INDEX IF NOT EXISTS ix_template_release_status ON template_release (template_id, status);

CREATE TABLE IF NOT EXISTS template_authorization (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id  UUID NOT NULL REFERENCES template(id) ON DELETE CASCADE,
    platform_id  UUID NOT NULL REFERENCES platform(id) ON DELETE CASCADE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_template_authorization ON template_authorization (template_id, platform_id);

-- ============================ 幂等记录 ============================
CREATE TABLE IF NOT EXISTS idempotency_record (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    platform_id      UUID NOT NULL REFERENCES platform(id) ON DELETE CASCADE,
    idempotency_key  VARCHAR(200) NOT NULL,
    session_no       VARCHAR(40) NOT NULL,
    request_hash     VARCHAR(64) NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at       TIMESTAMPTZ NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_idempotency_platform_key ON idempotency_record (platform_id, idempotency_key);
CREATE INDEX IF NOT EXISTS ix_idempotency_expires ON idempotency_record (expires_at);

-- ============================ 回调队列 ============================
CREATE TABLE IF NOT EXISTS webhook_event (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id         VARCHAR(64) NOT NULL UNIQUE,
    platform_id      UUID NOT NULL REFERENCES platform(id) ON DELETE CASCADE,
    event            VARCHAR(40) NOT NULL,
    session_no       VARCHAR(40) NOT NULL,
    payload          JSONB NOT NULL DEFAULT '{}'::jsonb,
    status           VARCHAR(16) NOT NULL DEFAULT 'pending',
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  TIMESTAMPTZ,
    last_error       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_webhook_event_due ON webhook_event (status, next_attempt_at);

-- ============================ session 增列 ============================
ALTER TABLE session
  ADD COLUMN IF NOT EXISTS template_release_id UUID REFERENCES template_release(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS platform_id UUID REFERENCES platform(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_session_platform ON session (platform_id, status) WHERE deleted_at IS NULL;

COMMIT;
