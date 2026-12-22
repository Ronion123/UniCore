BEGIN;
-- 平台使用手册（SOP）文档：按模块组织的使用手册，内容为 JSON blocks（段落/步骤/截图+标注）。
CREATE TABLE IF NOT EXISTS guide_doc (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug varchar(80) NOT NULL UNIQUE,
    title varchar(160) NOT NULL,
    module varchar(60) NOT NULL DEFAULT '',
    summary text,
    sort_order integer NOT NULL DEFAULT 0,
    status varchar(16) NOT NULL DEFAULT 'published',
    content jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_guide_doc_order ON guide_doc (sort_order, created_at);
COMMIT;
