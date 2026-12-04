-- Migration 060: cheap get_scrape_stats (D-02, operator dictamen 2026-10-06)
--
-- WHY: intermittent `POST /rest/v1/rpc/get_scrape_stats "HTTP/2 500"` noise. Diagnosis:
-- the original function (001_initial_schema.sql L197-215) stacks a distinct-submolt count
-- (COUNT over DISTINCT submolt) across the FULL 117,662-row moltbook_posts table on top of
-- the aggregate pass; under load that intermittently exceeds the PostgREST statement
-- timeout (interactive runtime ~1s). The only consumer is telemetry — processor
-- get_status() (agentpulse_processor.py L9527-9532), which is already fail-soft
-- (try/except -> logger.warning, no stack trace); the logged 500 line is httpx's INFO
-- request log from the postgrest client and disappears once the RPC stops timing out.
-- The processor is NOT touched by this change.
--
-- ONE SEMANTICS CHANGE (telemetry-only, documented here so nobody treats it as a
-- regression): `unique_submolts` now means distinct submolts over the TRAILING 7 DAYS,
-- not all time. Every other column is computed identically.
--
-- SIGNATURE / RETURN SHAPE: IDENTICAL to 001_initial_schema.sql — no arguments,
-- RETURNS TABLE (total_posts, posts_today, posts_this_week, unique_submolts,
-- unprocessed_posts), all BIGINT, same order — so no caller changes anywhere.
--
-- Also: migration 037 pinned this function's search_path; CREATE OR REPLACE resets
-- proconfig, so this migration re-pins it at the end.

-- Supporting index: serves the posts_today / posts_this_week range filters and makes
-- the 7-day windowed distinct an index-only scan. Plain CREATE INDEX (non-concurrent —
-- MCP apply runs inside a transaction; the brief lock on 117k rows is acceptable).
CREATE INDEX IF NOT EXISTS idx_moltbook_posts_scraped_at_submolt
    ON moltbook_posts (scraped_at, submolt);

CREATE OR REPLACE FUNCTION get_scrape_stats()
RETURNS TABLE (
    total_posts BIGINT,
    posts_today BIGINT,
    posts_this_week BIGINT,
    unique_submolts BIGINT,
    unprocessed_posts BIGINT
) AS $$
BEGIN
    RETURN QUERY
    SELECT
        COUNT(*)::BIGINT AS total_posts,
        COUNT(*) FILTER (WHERE scraped_at > NOW() - INTERVAL '1 day')::BIGINT AS posts_today,
        COUNT(*) FILTER (WHERE scraped_at > NOW() - INTERVAL '7 days')::BIGINT AS posts_this_week,
        (SELECT COUNT(DISTINCT submolt) FROM moltbook_posts WHERE scraped_at > NOW() - INTERVAL '7 days')::BIGINT AS unique_submolts,
        COUNT(*) FILTER (WHERE processed = FALSE)::BIGINT AS unprocessed_posts
    FROM moltbook_posts;
END;
$$ LANGUAGE plpgsql STABLE;

-- Re-pin search_path (migration 037 pattern — CREATE OR REPLACE reset it above).
ALTER FUNCTION public.get_scrape_stats() SET search_path = pg_catalog, public;
