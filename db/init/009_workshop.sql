BEGIN;
CREATE TABLE IF NOT EXISTS workshop_task (
    id uuid PRIMARY KEY,
    name varchar(120) NOT NULL,
    request_key varchar(200) NOT NULL UNIQUE,
    request_hash varchar(64) NOT NULL,
    base_template_id uuid NOT NULL REFERENCES template(id),
    base_release_id uuid NOT NULL REFERENCES template_release(id),
    base_image_version_id uuid NOT NULL REFERENCES image_version(id),
    base_digest varchar(80) NOT NULL,
    session_id uuid NOT NULL UNIQUE REFERENCES session(id),
    closed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_workshop_created ON workshop_task (created_at DESC);
COMMIT;
