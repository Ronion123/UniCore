BEGIN;
ALTER TABLE workshop_save
    ADD COLUMN IF NOT EXISTS validation_session_id uuid REFERENCES session(id),
    ADD COLUMN IF NOT EXISTS validation_confirmed_at timestamptz,
    ADD COLUMN IF NOT EXISTS template_id uuid REFERENCES template(id),
    ADD COLUMN IF NOT EXISTS template_release_id uuid REFERENCES template_release(id);
COMMIT;
