-- ============================================================================
-- 004_registry.sql — 镜像仓库（Docker Registry v2 / Harbor 兼容）
-- 2026-12-21
--
-- registry：仓库连接配置（管理端维护；内网开发先明文存账密，生产改 secret 引用）
-- image_version 增加来源字段：registry_id / repository / arch / source
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS registry (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code        VARCHAR(40) NOT NULL UNIQUE,
    name        VARCHAR(120) NOT NULL,
    type        VARCHAR(20) NOT NULL DEFAULT 'docker',  -- docker / harbor / oci
    endpoint    VARCHAR(300) NOT NULL,
    username    VARCHAR(120),
    password    VARCHAR(300),
    insecure    BOOLEAN NOT NULL DEFAULT false,
    status      VARCHAR(20) NOT NULL DEFAULT 'active',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE image_version
  ADD COLUMN IF NOT EXISTS registry_id UUID REFERENCES registry(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS repository VARCHAR(300),
  ADD COLUMN IF NOT EXISTS arch VARCHAR(64),
  ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'manual';

CREATE INDEX IF NOT EXISTS ix_image_version_registry ON image_version (registry_id);

COMMIT;
