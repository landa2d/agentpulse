-- 057_security_hardening.sql — advisor-driven lockdown (quick 260930-sb0, 2026-09-30)
--
-- Fixes the ACTIONABLE findings from the Supabase security advisors; explicitly
-- documents the deliberate patterns the linter flags but that stay as-is:
--   * 20× "RLS enabled, no policy" (INFO) — the house lockdown pattern (044/051):
--     RLS-on + zero policies = zero rows for anon; service_role bypasses. Intentional.
--   * security-definer views `signals_feed` / `indicators_public` — the deliberate
--     anon surfaces (column whitelist IS the exposure boundary, 051 header). Stay.
--   * `subscribe`/`unsubscribe` anon-executable SECURITY DEFINER — intentional: the
--     public website's only write path (app.js rpc calls). Stay.
--   * pgvector in `public` (WARN) — deferred: moving the extension rewrites the
--     embeddings column type references; not worth the risk for a lint INFO-class win.
--
-- Verified before this migration: every backend service resolves
-- SUPABASE_SERVICE_KEY first (service_role, bypasses RLS) — the RLS enables below
-- cannot break them. The website (anon) touches none of the objects below.

-- ── (1) SECURITY DEFINER RPCs wrongly executable by anon/authenticated ────────
-- promote_block_edition promotes/renumbers editions; the anon key ships inside the
-- public website JS — leaving this executable by anon is an unauthenticated
-- editorial-mutation hole. gsd_drift_audit is internal tooling.
REVOKE EXECUTE ON FUNCTION public.promote_block_edition(uuid, uuid, integer, text) FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION public.promote_block_edition(uuid, uuid, integer, text) TO service_role;
REVOKE EXECUTE ON FUNCTION public.gsd_drift_audit() FROM PUBLIC, anon, authenticated;
GRANT  EXECUTE ON FUNCTION public.gsd_drift_audit() TO service_role;

-- ── (2) Pin search_path on flagged functions (mutable-search_path WARN) ───────
-- Guard bodies reference only OLD/NEW + RAISE; claim_agent_task reads public tables.
ALTER FUNCTION public.claim_agent_task(text, integer)            SET search_path = public;
ALTER FUNCTION public.editorial_directives_guard()               SET search_path = public;
ALTER FUNCTION economy_map.block_body_versions_append_only()     SET search_path = economy_map, public;
ALTER FUNCTION economy_map.timeline_entries_append_only()        SET search_path = economy_map, public;

-- ── (3) RLS on API-exposed tables that had none (ERROR) ───────────────────────
-- House pattern: enable + zero policies (anon sees nothing), explicit revokes for
-- legacy default-privilege grants. edition_evals carries judge feedback on
-- UNPUBLISHED drafts; prepass tracking is service telemetry; lab.* are dead
-- experimental tables (no repo consumer, last write 2026-03).
ALTER TABLE public.edition_evals               ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.edition_evals             FROM anon, authenticated;
ALTER TABLE public.newsletter_prepass_tracking ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.newsletter_prepass_tracking FROM anon, authenticated;
ALTER TABLE lab.experiments                    ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON lab.experiments                  FROM anon, authenticated;
ALTER TABLE lab.kv                             ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON lab.kv                           FROM anon, authenticated;
