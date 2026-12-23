ALTER TABLE registry ADD COLUMN IF NOT EXISTS workshop_default boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX IF NOT EXISTS uq_registry_workshop_default
    ON registry (workshop_default) WHERE workshop_default;
