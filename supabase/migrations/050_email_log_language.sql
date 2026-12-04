-- Migration 050: email_log.language — additive per-send language column (D-08).
--
-- SQL-FIRST — the operator/orchestrator applies this via the Supabase MCP tool
-- (`apply_migration`, project ref your-project-ref) after DDL review. The
-- APPLY is an orchestrator-owned MCP step, NOT the authoring task. Do NOT apply
-- this from a worktree and do NOT push it through the Supabase CLI push path —
-- the live apply is MCP-only (worktree-unsafe).
--
-- ORDERING CONSTRAINT (D-08 / D-93): migration 050 MUST land on the live database
-- BEFORE the Phase 03/04 processor rebuild that writes `email_log.language`.
-- Build/type checks pass without the apply — that is a FALSE POSITIVE; the live
-- apply is mandatory and blocks the processor deploys. Until this is applied, any
-- processor write of `email_log.language` would 42703 on the missing column.
--
-- Additive + re-runnable by construction: ADD COLUMN IF NOT EXISTS. A second
-- apply is a no-op. `email_log` is a PUBLIC-schema table (migration 019), so the
-- statement is UNqualified — no isolated-schema profile header applies here (that
-- pattern is only for the isolated map schema, never for public tables).

-- ============================================================================
-- email_log.language — additive column WITH CHECK + automatic backfill
-- ============================================================================
-- Purpose: today `email_log` (019:7-19) records `mode` + `edition_number` but has
-- no language axis, so `retry_failed_emails()` (Plan 04) cannot know whether a
-- failed send was Spanish or English and would replay in the wrong language.
--
-- D-39 posture — NOT NULL DEFAULT 'en' (mirrors how 048:49-51 backfilled
-- `subscribers.language`): the DEFAULT backfills EVERY existing `email_log` row to
-- 'en' automatically (no separate UPDATE) so the Plan 04 retry read
-- `entry.get('language', 'en')` always resolves against a real, non-NULL value.
--
-- The inline CHECK is the STRUCTURAL enforcement (memory: "structural over
-- application"): a tampered / out-of-domain write (e.g. 'fr') fails the insert at
-- the DB, not in application code. The processor only ever writes 'en'/'es'
-- derived from `subscribers.language`.
ALTER TABLE email_log
    ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'en'
    CHECK (language IN ('en','es'));
