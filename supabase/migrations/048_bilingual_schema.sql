-- Migration 048: bilingual schema — add Spanish (_es) mirror columns, a
-- per-subscriber language, and a language-aware subscribe RPC (SCHEMA-01).
--
-- SQL-FIRST — the operator/orchestrator applies this via MCP after DDL review
-- (project ref your-project-ref). The APPLY is an orchestrator-owned MCP
-- step, NOT the authoring task. Do NOT apply this from a worktree and do NOT
-- run `supabase db push`. Until this is applied, downstream Phase 34 reads NULL
-- / 404s on the missing columns (expected).
--
-- Additive + re-runnable by construction: every column uses ADD COLUMN IF NOT
-- EXISTS, the RPC is DROP FUNCTION IF EXISTS + CREATE OR REPLACE. Zero visitor
-- impact — the live site is visually unchanged until Phase 34 uses the columns.
-- Ships schema + RPC atomically in ONE file (never split — domain lock).

-- ============================================================================
-- 1. newsletters — _es mirror columns + es_translated_at stamp
-- ============================================================================
-- Mirrors the base/_impact sibling columns (011: title_impact, content_markdown_impact).
-- All nullable TEXT (NULL = untranslated marker); es_translated_at is the only
-- explicit idempotency stamp (TIMESTAMPTZ, matching published_at/created_at).
ALTER TABLE newsletters ADD COLUMN IF NOT EXISTS title_es TEXT;
ALTER TABLE newsletters ADD COLUMN IF NOT EXISTS title_impact_es TEXT;
ALTER TABLE newsletters ADD COLUMN IF NOT EXISTS content_markdown_es TEXT;
ALTER TABLE newsletters ADD COLUMN IF NOT EXISTS content_markdown_impact_es TEXT;
ALTER TABLE newsletters ADD COLUMN IF NOT EXISTS es_translated_at TIMESTAMPTZ;

-- ============================================================================
-- 2. economy_map.* — _es mirror columns (SCHEMA-QUALIFIED — mandatory)
-- ============================================================================
-- economy_map is an isolated schema (CLAUDE.md constraint); names MUST be
-- schema-qualified. The base columns are TEXT NOT NULL (033); the _es mirrors
-- are TEXT nullable — NULL = untranslated marker and preserves existing rows.
-- ADD COLUMN is DDL and does NOT fire the block_body_versions/timeline_entries
-- append-only triggers; trigger interaction on _es writes is a Phase 35 concern.
ALTER TABLE economy_map.blocks               ADD COLUMN IF NOT EXISTS title_es TEXT;
ALTER TABLE economy_map.blocks               ADD COLUMN IF NOT EXISTS subtitle_es TEXT;
ALTER TABLE economy_map.blocks               ADD COLUMN IF NOT EXISTS live_tension_es TEXT;
ALTER TABLE economy_map.block_body_versions  ADD COLUMN IF NOT EXISTS body_md_es TEXT;
ALTER TABLE economy_map.timeline_entries     ADD COLUMN IF NOT EXISTS what_shifted_es TEXT;
ALTER TABLE economy_map.timeline_entries     ADD COLUMN IF NOT EXISTS why_it_mattered_es TEXT;

-- ============================================================================
-- 3. subscribers.language — additive column WITH CHECK + automatic backfill
-- ============================================================================
-- Direct sibling of mode_preference (011). NOT NULL DEFAULT 'en' backfills every
-- existing row to 'en' automatically (success criterion 2) — no separate UPDATE.
-- The inline CHECK is the STRUCTURAL enforcement that lets the RPC skip in-RPC
-- language validation (D-03): a tampered p_language='fr' fails the insert here.
ALTER TABLE subscribers
    ADD COLUMN IF NOT EXISTS language TEXT NOT NULL DEFAULT 'en'
    CHECK (language IN ('en','es'));

-- ============================================================================
-- 4. subscribe RPC — DROP + recreate with a 3rd defaulted p_language param
-- ============================================================================
-- D-01: DROP + recreate (NOT an overload pair — a 2-arg + 3-arg-with-default
-- coexistence makes 2-arg calls ambiguous and PostgREST rejects them). The live
-- 2-arg caller at docker/web/site/app.js:732 keeps working with zero coordinated
-- deploy — the DEFAULT 'en' fills p_language. Grants don't survive DROP, so the
-- new 3-arg signature is re-granted to anon below.
DROP FUNCTION IF EXISTS subscribe(TEXT, TEXT);

CREATE OR REPLACE FUNCTION subscribe(p_email TEXT, p_mode TEXT, p_language TEXT DEFAULT 'en')
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER                          -- 022 rationale: anon lacks SELECT for ON CONFLICT
SET search_path = pg_catalog, public      -- 037/047 hardening: never join the empty-search_path 42P01 bug class
AS $$
BEGIN
    INSERT INTO subscribers (email, mode_preference, status, language)
    VALUES (p_email, p_mode, 'active', p_language)
    ON CONFLICT (email) DO UPDATE SET
        mode_preference = p_mode,
        status = 'active',
        unsubscribed_at = NULL,
        language = p_language;             -- D-02: last-write-wins, same as mode_preference
END;
$$;

-- Grants don't survive DROP — re-grant EXECUTE to anon on the NEW 3-arg signature.
GRANT EXECUTE ON FUNCTION subscribe(TEXT, TEXT, TEXT) TO anon;
