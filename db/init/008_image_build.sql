BEGIN;
-- 镜像构建任务：Dockerfile 构建 → 推送 Harbor → 自动生成镜像版本草稿。
CREATE TABLE IF NOT EXISTS image_build (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name varchar(120) NOT NULL,
    registry_id uuid NOT NULL REFERENCES registry(id) ON DELETE CASCADE,
    repository varchar(300) NOT NULL,
    tag varchar(128) NOT NULL,
    version varchar(40) NOT NULL,
    base_image_version_id uuid NOT NULL REFERENCES image_version(id),
    base_image_ref text NOT NULL,
    instructions text NOT NULL DEFAULT '',
    allow_network boolean NOT NULL DEFAULT false,
    description text,
    image_name varchar(120) NOT NULL,
    status varchar(20) NOT NULL DEFAULT 'queued',
    log text NOT NULL DEFAULT '',
    digest varchar(80),
    size_bytes bigint,
    image_id uuid REFERENCES image(id),
    image_version_id uuid REFERENCES image_version(id),
    error text,
    created_by varchar(100) NOT NULL DEFAULT 'console',
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_image_build_status ON image_build (status, created_at);
CREATE INDEX IF NOT EXISTS ix_image_build_created ON image_build (created_at DESC);
COMMIT;
