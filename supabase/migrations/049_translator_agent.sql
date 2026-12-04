-- Migration 049: governed `translator` proxy identity + $5 hard-capped wallet
--                + D-04 translation-metadata columns (es_source_hash / es_translated_at back-fill)
-- Phase 35 (v2.4 Translation Pipeline) — Plan 02 (Translator Identity).
--
-- This migration provisions the SOLE sanctioned transport identity for translation
-- LLM calls, in ONE sectioned, idempotent (re-runnable) file:
--   - SECTION 1: the governed `translator` proxy agent (agent_registry + agent_wallets_v2)
--                with its $5 hard-capped, reject-on-cap wallet, pinned to claude-sonnet-4-6
--                (TRANS-03 / D-01). Cloned from migration 045 §2 (edition_eval template).
--   - SECTION 2: the D-04 source-change-detection metadata columns — `es_source_hash TEXT`
--                on all four translatable tables, PLUS `es_translated_at TIMESTAMPTZ` back-filled
--                onto the three economy_map tables migration 048 left UNSTAMPED (048 added
--                es_translated_at to `newsletters` ONLY). Without the stamp columns, Plans 03/04's
--                `es_translated_at=now()` PATCH and the `should_translate()` skip-if-stamped gate
--                400 in live PostgREST for the block/timeline paths (D-04, T-35-13).
--
-- SQL-FIRST — the operator/orchestrator applies this via the Supabase MCP tool after DDL
-- review (project ref your-project-ref). The SECTION 1 api_key_hash is left as the literal
-- bcrypt-hash PLACEHOLDER here; the orchestrator mints the real ap_translator_<…> key,
-- substitutes the real bcrypt hash (the committed hash is then the audit record of the live
-- key), and MCP-applies the whole file. Do NOT apply this from a worktree and do NOT run
-- `supabase db push`. The real key lives ONLY in the untracked config/.env (LLM_PROXY_TRANSLATOR_KEY).
--
-- CR-01 (the load-bearing rule): the wallet ON CONFLICT re-asserts GOVERNANCE FIELDS ONLY —
-- never balance_sats / total_deposited_sats. Refilling the balance on a re-apply would desync
-- the ledger invariant (balance = total_deposited - total_spent) after the agent has spent, since
-- total_spent_sats is not reset. 045:103-115 / 029:28-30 are the precedent. First-apply still
-- seeds balance via the INSERT VALUES.
--
-- The es_source_hash + economy_map es_translated_at columns are translation-METADATA (system-
-- written change-detection stamps), NOT operator-authored content — they are therefore EXEMPT
-- from the write-once posture Phase 33 flagged for the `_es` content columns (RESEARCH Q3:
-- application-layer idempotency via should_translate() is the overwrite guard; trigger-level
-- write-once is a deliberately-deferred later backend-hardening pass). All ALTERs are additive +
-- re-runnable (ADD COLUMN IF NOT EXISTS), matching 048's house style.

-- ═══════════════════════════════════════════════════════
-- SECTION 1 — Governed `translator` proxy agent seed (TRANS-03 / D-01)
-- ═══════════════════════════════════════════════════════
-- A 7th capped, reject-on-cap agent joining the existing six (analyst/processor/research/
-- newsletter/gato/edition_eval). ALL translation LLM calls run under this identity
-- (LLM_PROXY_TRANSLATOR_KEY), NEVER the processor's own agent key. Both INSERTs upsert via the
-- 029/045 on-conflict-do-update idempotency pattern so a re-apply re-asserts the canonical
-- values rather than erroring.

-- The api_key_hash below is the literal PLACEHOLDER. The orchestrator mints the real
-- ap_translator_<…> key + its bcrypt hash and substitutes it here at key-mint time; the
-- committed hash is then the audit record of the live key.
INSERT INTO agent_registry (agent_name, agent_type, api_key_hash, access_tier, allowed_models, rate_limit_rpm, is_active)
VALUES (
    'translator',
    'internal',
    '$2b$12$ZsTEBE.SjbSfSb58W4yZGOFEH5F.Zw519tEFXem0rzWWEILGI/3ua',   -- bcrypt hash of the minted live key (audit record — real key ONLY in untracked config/.env)
    'internal',
    ARRAY['claude-sonnet-4-6'],   -- PINNED (joins the lockstep model-id set — EOL = swap everywhere)
    10,
    TRUE
)
ON CONFLICT (agent_name) DO UPDATE SET
    api_key_hash = EXCLUDED.api_key_hash,
    allowed_models = EXCLUDED.allowed_models,
    is_active = TRUE;

-- $5 hard-capped, reject-on-cap wallet (D-01): allow_negative=FALSE, a positive
-- spending_cap_sats=5000 weekly (satisfies the migration-034 agent_wallets_v2_cap_or_uncapped
-- CHECK since 5000 > 0), uncapped=FALSE, on_cap_behavior='reject'. $5 = 5000 sats at
-- SATS_PER_USD=1000 — mirrors the edition_eval cap exactly. A runaway translate-retry loop
-- hard-stops at the cap; reject is a SAFE failure (proxy 402/429 → the hook surfaces a distinct
-- alert and NEVER auto-retries, never overdraws — T-35-05). Uses the EXTENDED post-034 column
-- list so the governance columns are populated explicitly.
INSERT INTO agent_wallets_v2 (agent_name, balance_sats, total_deposited_sats, allow_negative,
                              spending_cap_sats, spending_cap_window, uncapped, on_cap_behavior, downgrade_map)
VALUES (
    'translator',
    5000,
    5000,
    FALSE,
    5000,
    'weekly',
    FALSE,
    'reject',
    '{}'::jsonb
)
-- CR-01: re-apply re-asserts ONLY the governance fields (caps, behavior, allow_negative,
-- downgrade_map) — NEVER balance_sats / total_deposited_sats. Resetting the balance on conflict
-- would refill the wallet and desync the ledger invariant after the agent has spent, since
-- total_spent_sats is not reset. First-apply still seeds balance via the INSERT VALUES above.
ON CONFLICT (agent_name) DO UPDATE SET
    allow_negative = EXCLUDED.allow_negative,
    spending_cap_sats = EXCLUDED.spending_cap_sats,
    spending_cap_window = EXCLUDED.spending_cap_window,
    uncapped = EXCLUDED.uncapped,
    on_cap_behavior = EXCLUDED.on_cap_behavior,
    downgrade_map = EXCLUDED.downgrade_map;

-- ═══════════════════════════════════════════════════════
-- SECTION 2 — D-04 translation-metadata columns (es_source_hash + es_translated_at back-fill)
-- ═══════════════════════════════════════════════════════
-- es_source_hash TEXT: the sha256 (over \x00-separated English source fields; for newsletters,
-- ONE hash across the 4 fields) stored alongside es_translated_at so should_translate() can skip
-- when the English source is unchanged AND re-translate only when it drifts. Deterministic —
-- re-publishing identical content never re-spends (D-04). Per-table column, consistent with
-- 048's per-table `_es` / `es_translated_at` shape. economy_map tables MUST be schema-qualified.

-- 2a. es_source_hash — all four translatable tables (newsletters + the three economy_map tables).
ALTER TABLE newsletters                      ADD COLUMN IF NOT EXISTS es_source_hash TEXT;
ALTER TABLE economy_map.blocks               ADD COLUMN IF NOT EXISTS es_source_hash TEXT;
ALTER TABLE economy_map.block_body_versions  ADD COLUMN IF NOT EXISTS es_source_hash TEXT;
ALTER TABLE economy_map.timeline_entries     ADD COLUMN IF NOT EXISTS es_source_hash TEXT;

-- 2b. es_translated_at STAMP — the three economy_map tables migration 048 left UNSTAMPED.
-- 048 line 25 added es_translated_at to `newsletters` ONLY (do NOT re-add it here — 048 owns it).
-- Without these three, Plans 03/04's block/timeline `_es` writes stamp a non-existent column and
-- the skip-if-stamped gate 400s in live PostgREST (T-35-13). TIMESTAMPTZ matches 048's newsletters stamp.
ALTER TABLE economy_map.blocks               ADD COLUMN IF NOT EXISTS es_translated_at TIMESTAMPTZ;
ALTER TABLE economy_map.block_body_versions  ADD COLUMN IF NOT EXISTS es_translated_at TIMESTAMPTZ;
ALTER TABLE economy_map.timeline_entries     ADD COLUMN IF NOT EXISTS es_translated_at TIMESTAMPTZ;
