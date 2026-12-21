-- ============================================================================
-- 005_rebuild_attempts.sql — 容器丢失对账重建计数
-- 2026-12-21
-- 实例容器丢失（如 docker 重启）后由对账重置为 queued 重新调度；
-- rebuild_attempts 限制重建次数，避免死循环。
-- ============================================================================

BEGIN;

ALTER TABLE instance
  ADD COLUMN IF NOT EXISTS rebuild_attempts INTEGER NOT NULL DEFAULT 0;

COMMIT;
