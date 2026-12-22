BEGIN;
ALTER TABLE registry
  ADD COLUMN IF NOT EXISTS project varchar(100),
  ADD COLUMN IF NOT EXISTS credential text,
  ADD COLUMN IF NOT EXISTS health jsonb NOT NULL DEFAULT '{}';
ALTER TABLE image_version ALTER COLUMN image_ref TYPE text;
ALTER TABLE template_release ALTER COLUMN image_ref TYPE text;
ALTER TABLE instance ALTER COLUMN image_ref TYPE text,
  ADD COLUMN IF NOT EXISTS image_digest varchar(80);

CREATE UNIQUE INDEX IF NOT EXISTS uq_registry_artifact
    ON image_version(registry_id, repository, digest) WHERE source='registry';

CREATE TABLE IF NOT EXISTS image_pull_task (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    version_id uuid NOT NULL REFERENCES image_version(id),
    node_key varchar(100) NOT NULL,
    image_ref text NOT NULL,
    status varchar(20) NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_pull_active ON image_pull_task(node_key,image_ref)
    WHERE status IN ('queued','pulling');
ALTER TABLE instance ADD COLUMN IF NOT EXISTS pull_task_id uuid REFERENCES image_pull_task(id);
COMMIT;
