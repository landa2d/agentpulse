-- Migration 047: promote_block_edition — atomic promotion of the block-pipeline
-- A/B shadow row to the public edition series (quick task 260706-lim).
--
-- Backs the owner-gated `/newsletter_promote <edition#> [confirm]` Telegram
-- command (gato_brain `handle_newsletter_promote`). Replaces the operator's
-- error-prone MANUAL SQL promotion workflow, which missed the migration-046
-- `do_not_publish` COLUMN and blocked edition #34's auto-publish on 2026-07-06.
--
-- SQL-FIRST — the operator/orchestrator applies this via MCP after DDL review
-- (project ref your-project-ref). The APPLY is an orchestrator-owned MCP
-- step, NOT the authoring task. Do NOT apply this from a worktree and do NOT
-- run `supabase db push`. Until this is applied, the command's confirm path
-- 404s on the missing RPC (expected).
--
-- ============================================================================
-- 1. BRIDGE SCOPE (operator-approved + LOCKED 2026-07-06)
-- ============================================================================
-- This command is designed to be RETIRED when `block_pipeline.enabled=true`
-- cuts the block pipeline over to primary. Cut-over criteria:
--   (1) two consecutive Fridays with symmetric evals on both paths, no crashes;
--   (2) block pipeline Phase D fabrications entirely stop-list FPs on both weeks;
--   (3) block fact-base persistence shipped;
--   (4) block pipeline angles meet the "editing not rewriting" threshold;
--   (5) live-proof of the block-primary eval path.
--
-- POST-FLIP SUCCESS CRITERIA (added 2026-09-14, operator-approved — the five
-- criteria above and §4-P5's "two clean Fridays" are ALL entry conditions;
-- nothing defined what working looks like AFTER the switch. Same discipline:
-- what is measured, for how many cycles, who rules it, what forces a revert):
--   (P-A) MEASURE: the block-primary edition publishes end-to-end with zero
--         manual intervention (no /newsletter_promote, no operator SQL) and
--         eval verdict clean or stop-list-FP-only.
--         WINDOW: the first TWO post-flip Friday cycles. Mechanical — CC
--         computes at each cycle close.
--   (P-B) MEASURE: tier-1 GENUINE name-drop count of each published edition.
--         BASELINE: the RANGE observed on the two entry Fridays (2026-09-18
--         and 2026-09-25) — recorded as a range, n=2, a thin base by
--         construction. NOT a single point: a one-observation baseline
--         (edition 111 = 7) is exactly the single-measurement error that
--         cost the map two revisions in September.
--         DIRECTION, EXPLICIT: ABOVE the range = the writer name-dropping
--         beyond sources again — the regression the gate spent months
--         holding editions for; presumption of FAIL, ruled by the evaluator.
--         WITHIN the range = pass. BELOW the range = the intended direction
--         (Rule 18 is prevention) — but a collapse to ~0 alongside
--         genericized prose is homogenization wearing a good number: flag
--         and check against P-D before celebrating. Out-of-range in EITHER
--         direction is a FINDING to examine, never a silent auto-verdict.
--   (P-C) MEASURE: pipeline hygiene — exactly one public edition per number,
--         no orphaned held shadows, no stray '[BLOCK PIPELINE A/B]' rows.
--         WINDOW: same two cycles. Mechanical — CC computes.
--   (P-D) MEASURE: the same editing-not-rewriting metric used by entry
--         criterion (4), computed on the PUBLISHED editions — not on the
--         block's output in isolation. Use the IDENTICAL metric and
--         threshold as (4) so entry and exit are directly comparable; do
--         not invent a new one. WINDOW: the same two cycles.
--         This is the only criterion that measures the benefit the flip was
--         FOR. If P-A..P-C pass and P-D fails, the flip is technically
--         healthy and pointless — a DISTINCT outcome with its own name in
--         the flip todo (SANO-PERO-INUTIL), never a silent pass.
--   RULING: P-A and P-C are mechanical — CC computes and presents at each
--   cycle close. P-B and P-D carry judgment ("genuine"; the editing
--   threshold): the operator rules them, per cycle, before the next Friday starts.
--   The final call after cycle two is the operator's.
--   OUTCOMES: PASS / EXTEND / REVERT — three states, not two (entry has its
--   own reassess clause below; exit gets one too, or the first marginal
--   result forces a binary nobody wants to take):
--     EXTEND = one more observation cycle, at most ONCE, with the reason
--     written in the flip todo. Two consecutive EXTENDs = REVERT.
--   REVERT TRIGGERS (revert = enabled=false + rebuild, config-only; the
--   P1-branch/RPC deletions are code, recoverable from git) — ANY of:
--     (a) a publish failure that requires manual recovery to ship;
--     (b) a genuine fabrication reaches the public series;
--     (c) silence: ONE cycle with nothing published = WARNING (operator
--         paged, logged as a finding — an alarm that can only fire once the
--         window is already spent warns of nothing); TWO consecutive silent
--         cycles = REVERT.
--   /newsletter_promote retires ONLY after the first post-flip cycle passes
--   P-A..P-D (split retirement, operator-locked 2026-09-13 with R5): the
--   revert path and the escape hatch never disappear in the same week.
--
-- Target flip: 2026-08-01 — SUPERSEDED 2026-09-13: the flip window is now
-- "first session after clean Fridays 2026-09-18 AND 2026-09-25" (six-week
-- plan docs/plan-6-semanas.md week 2, + R5 in .planning/ROADMAP.md §v2.6).
-- If those Fridays don't come clean, the two-Friday clock restarts; the
-- original keeper-scope reassessment clause stands.
--
-- ============================================================================
-- 2. DEFINITIVE SHADOW-MARKER INVENTORY (6)
-- ============================================================================
-- The block-pipeline A/B shadow row carries SIX markers; promotion must account
-- for every one of them (this inventory is the durable record):
--   1. status = 'held'
--   2. title prefix '[BLOCK PIPELINE A/B]' on title AND title_impact
--   3. do_not_publish COLUMN (canonical home since migration 046, 2026-07-02)
--   4. data_snapshot.do_not_publish (retired pre-046 location)
--   5. data_snapshot.ab_comparison
--   6. content_telegram absent (NOT a hold marker — see limitation below)
-- HISTORY NOTE: migration 046 moved do_not_publish's canonical home from
-- data_snapshot to the column; the operator's manual promotion workflow
-- tracked the OLD location and missed the column, which blocked edition #34's
-- auto-publish on 2026-07-06. This RPC clears both homes atomically.
--
-- ============================================================================
-- 3. KNOWN LIMITATION (decided 2026-07-06)
-- ============================================================================
-- Promoted rows have no content_telegram; publish falls back to
-- content_markdown[:4000]. Generating content_telegram at promotion time would
-- duplicate that fallback byte-for-byte, so it is deliberately NOT done at
-- bridge scope; a proper Telegram digest is keeper/LLM work.
--
-- ============================================================================
-- 4. SEVEN-PROBLEM CUTOVER PLAN (confirmed 2026-07-27, quick 260727-gky)
-- ============================================================================
-- CONTEXT: edition #37 auto-published 2026-07-27 as the SINGLE-PASS draft
-- (76 ungrounded, 43 tier-1 fabrications, resurrected Prediction Tracker)
-- while the same week's block_v1 shadow had 9 ungrounded / 1 stop-list FP and
-- a stronger angle. Root cause: scheduled_auto_publish_newsletter selects the
-- newest draft/pending row; the shadow is always status='held', so the
-- single-pass primary always wins. Operator archive-substituted the published
-- row (2b47061e) post-hoc; the email is unrecoverable.
--
-- The plan to close the cutover, in dependency order (session map below):
--
-- P1 — [SHIPPED 2026-07-28, quick 260728-im2] Auto-publish prefers block_v1
--      shadow (VERSION A of the cutover; the
--      preference flip, NOT the enabled=true flip). When a shadow with the
--      primary's edition_number exists at auto-publish time, the processor
--      calls THIS RPC (all six markers handled atomically), then publishes
--      the promoted row. No shadow → single-pass fallback unchanged.
--      Bridge scope; processor-only; newsletter container untouched.
--      NOTE: machine-invoked promotion clears do_not_publish unconditionally
--      (RPC semantics were designed for a human who just reviewed). Until P6
--      lands, a genuinely eval-held shadow would still auto-ship — same
--      posture as today's report-only single-pass, but named. The auto-publish
--      notification must therefore include the shadow's eval verdict labels.
-- P2 — [SHIPPED 2026-09-13, S2/S3 one newsletter rebuild] RESCOPED per the diagnostic-first
--      lock: the 429→held path DOES NOT EXIST in current code (gate routes 4xx→unverified
--      w/ retry; poller holds only on non-empty fabrication) — the July finding conflated
--      co-occurring flags. Actual FP mechanisms found and fixed (edition-111 forensic,
--      offline repro 23→8 tier1, all 8 survivors genuine ungrounded name-drops):
--      (1) asymmetric extractor recall — corpus fallback grounds any candidate present
--      verbatim in the handed material; (2) template/label junk — label-colon rule,
--      sub-topic-marker rule, trailing-punct strip, sub-fragment dedupe; (3) reversed-form
--      numeric strict-match → false_positive_candidates (per (b) below); (4) cross-edition
--      duplicated_stat template allowlist (N days/N mentions). Golden 104 re-locked at the
--      new contract (verdict unchanged). NOTE: single-pass drafts will STILL hold when the
--      writer name-drops beyond sources (Salesforce Agentforce / Google Agentspace class —
--      the P7 tells); that is the gate working, not FP. See todo
--      2026-07-04-writer-grounding-constraint.md.
--      Original scope kept for the record: (a) http_429 on URL verification must not degrade to
--      held_fabrication (soft-flag "unverifiable this cycle" + one retry with
--      backoff); (b) numeric-verbatim strict-match scoped narrowly or dropped
--      (3 consecutive FP weeks: editions 35/36/37; findings logged in those
--      editions' data_snapshot.eval_findings_for_cc). CAUTION: the
--      deterministic gate already documents 429→"unverified", so the observed
--      hard-hold path is NON-OBVIOUS — root-cause before patching.
--      DIAGNOSTIC-FIRST (LOCKED 2026-07-28): Session 2 OPENS with root-cause
--      on the eval_findings_for_cc payloads of editions 35/36/37 BEFORE any
--      code patch. If root cause lands in a different code path than the
--      calibration fix described here, surface the finding and RESCOPE the
--      session — do not force the original scope.
--      SEQUENCING CORRECTION (2026-07-27): this is newsletter-container CODE
--      (deterministic_gate.py + poller wiring), so it only takes effect at a
--      newsletter rebuild — it RIDES THE SAME REBUILD as P3. Prereq for P6
--      and for cutover criterion 1 (noise-free symmetric evals).
-- P3 — [SHIPPED 2026-09-13, same rebuild as P2] build_eval_fact_base() projection
--      (entities/statistics/dates/quotes/arxiv_ids/source_urls) persisted into
--      data_snapshot.eval_fact_base at INSERT time in save_newsletter (pre-insert, no
--      update race), both fact-base paths. First populated row lands with the next
--      generation cycle. Original scope: persist an eval-relevant projection of the
--      blocks (entities, quotes, arXiv IDs, source URLs) into
--      data_snapshot.eval_fact_base at generation time. Newsletter-container
--      change; rides the next scheduled newsletter rebuild (with P2).
--      Unblocks cutover criteria 3 and 5, and P6 forensics.
-- P4 — Voice rule enforcement: surface edition 36's
--      data_snapshot.voice_rule_going_forward at review time (Gato checklist)
--      or via the judge layer post-calibration. Not urgent; drift compounds.
-- P5 — The block_pipeline.enabled=true flip (cutover criteria in section 1).
--      Criteria 1/2/4 holding since edition 33; criterion 3 = P3; criterion 5
--      needs 3. ALSO requires two consecutive clean Fridays AFTER P1 is live.
--      At the flip, retire: /newsletter_promote, the P1 auto-promote branch
--      in the processor, and this RPC (per section 1).
--      AMENDED 2026-09-13/14: the /newsletter_promote retirement is SPLIT one
--      week later (R5), and POST-FLIP success criteria P-A..P-D with
--      PASS/EXTEND/REVERT ruling now live in section 1.
-- P6 — [SHIPPED 2026-09-13, processor rebuild] Verdict guard live in
--      scheduled_auto_publish_newsletter, BEFORE the promote RPC, on the SHADOW's verdict
--      (amended design). ARMED ONLY for verdicts persisted after the P2-calibrated
--      newsletter container went live (P6_GATE_ARMED_AFTER = 2026-09-13T05:00Z) — pre-P2
--      verdicts carry the documented FP classes and keep the promoted-anyway-with-notice
--      behavior. Refusal = nothing published + operator page + /newsletter_promote escape
--      hatch (no single-pass fallback — edition-37 posture). Original scope:
--      refuse to publish (and page the operator)
--      on eval verdict held_fabrication. Requires P2 first (else the gate
--      fires on FPs). DESIGN AMENDED (operator-approved 2026-07-28): the gate
--      sits BEFORE promotion — evaluated on the SHADOW's verdict — not only
--      before publish. This closes the auto-promote-and-ship-a-real-
--      fabrication window that P1 opens (machine-invoked promotion clears
--      do_not_publish unconditionally). Ships with P5 or immediately after.
-- P7 — Operator review checklist (operator-authored, not CC): promote block
--      over single-pass, returned-Prediction-Tracker check, title-body match,
--      UTM strip, voice rule, recurring fabricated-enterprise tells
--      (Datadog / New Relic / Salesforce / Microsoft / Amazon).
-- P8 — [ADDED 2026-07-28] Per-agent governed-call heartbeat monitoring.
--      INCIDENT: the analyst has had ZERO settled LLM calls since 2026-06-12
--      (the day the proxy-governance wiring shipped, quick 260612-kh9) — 46
--      days of ~650 401-Unauthorized/day ("Invalid API key": the container's
--      baked-in ap_ key predates a config/.env rotation), while the container
--      reported healthy and its jobs "completed" as silent no-ops ("20
--      checked, 0 flagged, ~0 tokens"). Its gpt-4o-mini fallback 401s too.
--      gato's last settled call is 2026-07-06 (suspect — verify); newsletter/
--      processor/research settle normally. The EXISTING run_health_checks()
--      (every 30 min, Telegram alert + cooldown) pings /v1/proxy/health, so
--      proxy UPTIME is covered — per-agent auth/no-op failure is the blind
--      spot. FIX (separate session): (1) recreate stale-keyed containers so
--      current .env keys bake in, then verify one settled call per agent via
--      wallet_transactions; (2) add a scheduled processor job alerting when an
--      ACTIVE agent's newest wallet_transactions llm_call row exceeds its
--      cadence window (data already exists; fail-loud, cooldown like health
--      checks). One mechanism would have caught this incident, the v2.3 eval
--      packaging outage, and any proxy downtime. Independent of P1–P7; can
--      ship any time; does NOT gate the cutover.
--
-- SESSION MAP: S1=P1 (design approved 2026-07-28, executed quick 260728-im2)
-- → S2/S3=P2+P3 (authored as SEPARATE sessions but SHIP TOGETHER at one
-- newsletter rebuild — LOCKED 2026-07-28; neither takes effect alone while
-- the container is calibration-frozen) → S4=P5(+P6, after two clean post-P1
-- Fridays) → S5+=P4. All bridge-over-keeper.
--
-- ============================================================================
-- Atomicity contract: the plpgsql function body is ONE transaction — any
-- RAISE EXCEPTION rolls back EVERYTHING (partial promotion is impossible,
-- T-PROM-02). SECURITY DEFINER with a pinned search_path (T-PROM-03 — the
-- transfer_between_agents RPC broke on an empty search_path; never repeat it).

CREATE OR REPLACE FUNCTION promote_block_edition(
    p_shadow_id uuid,
    p_primary_id uuid,
    p_new_edition_number int,
    p_reason text
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_shadow newsletters%ROWTYPE;
    v_primary newsletters%ROWTYPE;
BEGIN
    -- Validation 1: shadow row exists AND is actually a shadow.
    SELECT * INTO v_shadow FROM newsletters WHERE id = p_shadow_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'promote_block_edition: shadow row % not found', p_shadow_id;
    END IF;
    IF NOT (
        v_shadow.data_snapshot->>'ab_comparison' = 'true'
        OR v_shadow.title LIKE '[BLOCK PIPELINE A/B]%'
    ) THEN
        RAISE EXCEPTION
            'promote_block_edition: row % is not a block-pipeline A/B shadow (no ab_comparison marker, no [BLOCK PIPELINE A/B] title prefix)',
            p_shadow_id;
    END IF;

    -- Validation 2: primary row exists.
    SELECT * INTO v_primary FROM newsletters WHERE id = p_primary_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'promote_block_edition: primary row % not found', p_primary_id;
    END IF;

    -- Validation 3: the target public edition number is not already published.
    IF EXISTS (
        SELECT 1 FROM newsletters
        WHERE edition_number = p_new_edition_number AND status = 'published'
    ) THEN
        RAISE EXCEPTION
            'promote_block_edition: edition number % is already used by a published row',
            p_new_edition_number;
    END IF;

    -- Mutation A: promote the shadow row to the public edition series.
    -- Strips the '[BLOCK PIPELINE A/B] ' prefix (21 chars + trailing space →
    -- substring from 22), clears BOTH do_not_publish homes (column + retired
    -- data_snapshot key), drops ab_comparison, and stamps the promotion
    -- metadata using the operator's EXISTING manual-promotion key names
    -- (promoted_at / promotion_reason / promoted_from_held /
    -- replaces_single_pass_draft) — do not rename them.
    -- Deliberately NOT touched: do_not_publish_reason (the publish gate reads
    -- only the boolean + status; a stale reason string is cosmetic).
    UPDATE newsletters SET
        title = CASE
            WHEN title LIKE '[BLOCK PIPELINE A/B] %' THEN substring(title from 22)
            ELSE title
        END,
        title_impact = CASE
            WHEN title_impact LIKE '[BLOCK PIPELINE A/B] %' THEN substring(title_impact from 22)
            ELSE title_impact  -- NULL stays NULL; unprefixed stays as-is
        END,
        edition_number = p_new_edition_number,
        status = 'draft',
        do_not_publish = false,
        data_snapshot = (data_snapshot - 'ab_comparison' - 'do_not_publish')
            || jsonb_build_object(
                'promoted_at', now(),
                'promotion_reason', p_reason,
                'promoted_from_held', true,
                'replaces_single_pass_draft', p_primary_id::text
            )
    WHERE id = p_shadow_id;

    -- Mutation B: supersede the single-pass primary.
    UPDATE newsletters SET
        status = 'held',
        data_snapshot = data_snapshot
            || jsonb_build_object('superseded_by', p_shadow_id::text)
    WHERE id = p_primary_id;

    RETURN jsonb_build_object(
        'shadow_id', p_shadow_id,
        'new_edition_number', p_new_edition_number,
        'primary_id', p_primary_id,
        'primary_status', 'held'
    );
END;
$$;

COMMENT ON FUNCTION promote_block_edition(uuid, uuid, int, text) IS
    'Atomic bridge-scope promotion of the block-pipeline A/B shadow row to the public edition series; supersedes the single-pass primary. Backs /newsletter_promote (quick 260706-lim). Retire at block_pipeline.enabled=true cut-over (target 2026-08-01).';
