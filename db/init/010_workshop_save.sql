BEGIN;
CREATE TABLE IF NOT EXISTS workshop_save (
    id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES workshop_task(id),
    request_key varchar(200) NOT NULL UNIQUE,
    request_hash varchar(64) NOT NULL,
    registry_id uuid NOT NULL REFERENCES registry(id),
    repository varchar(300) NOT NULL,
    tag varchar(128) NOT NULL,
    version varchar(40) NOT NULL,
    image_name varchar(120) NOT NULL,
    description text,
    status varchar(24) NOT NULL DEFAULT 'queued',
    error text,
    digest varchar(80),
    image_version_id uuid REFERENCES image_version(id),
    started_at timestamptz,
    finished_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_workshop_save_active
    ON workshop_save(task_id) WHERE status IN ('queued','stopping','saving','pushing');
COMMIT;
