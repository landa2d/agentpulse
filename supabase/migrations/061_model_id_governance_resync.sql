-- ============================================================================
-- Migration 061: Resync governance rows to the current Claude model id +
--                deactivate dormant agents
-- ============================================================================
-- DATE: 2026-10-20
-- AUDIT REFERENCE: Wave-0 live-defect audit 2026-10-20 (quick task 261020-uc5).
--
-- WHY: Governance tables still carry an OLD / EOL-keyed Claude model id (the
-- dated `claude-sonnet-4-20250514` and an EOL downgrade_map key) instead of the
-- current `claude-sonnet-4-6`. The reference memory warns that ONE Claude model
-- id is hardcoded across 10+ files + governance allowed_models with no central
-- constant — an EOL swap 404s every Claude call at once. These rows are the
-- governance half of that lockstep swap. Two code_% / rivalscope agents are also
-- dormant and should not stay active in the registry.
--
-- APPLY ORDER (orchestrator-owned): the ORCHESTRATOR applies this via the
-- Supabase MCP tool (NOT psql, NOT the Supabase CLI). The EXECUTOR writes this
-- repo file ONLY and does NOT apply it to the live database. Each statement is a
-- plain idempotent UPDATE — safe to re-run; re-applying is a no-op once the rows
-- already carry the target values.
--
-- NUMBERING NOTE: 060 is the last applied migration; 054 is deliberately absent
-- (like 043). 061 is the next free number. This is a brand-new file — no applied
-- migration (029 / 034 / any other) is edited by this change.
-- ============================================================================

-- (1) gato's downgrade_map still keyed to the EOL Claude model id (confirmed
--     still EOL-keyed in live today). Resync to claude-sonnet-4-6 -> deepseek-chat.
UPDATE agent_wallets_v2
   SET downgrade_map = '{"claude-sonnet-4-6": "deepseek-chat"}'::jsonb
 WHERE agent_name = 'gato';

-- (2) rivalscope's allowed_models still carries the dated claude-sonnet-4-20250514
--     (confirmed in live today). Resync the array to the current model id.
UPDATE agent_registry
   SET allowed_models = ARRAY['deepseek-chat','claude-sonnet-4-6']
 WHERE agent_name = 'rivalscope';

-- (3) Deactivate the dormant code_* agents that have never been seen
--     (10 rows live today). NOTE: the column is last_seen_at, NOT last_seen.
--     The underscore in the LIKE pattern is escaped so it matches a literal '_'.
UPDATE agent_registry
   SET is_active = false
 WHERE agent_name LIKE 'code\_%'
   AND is_active
   AND last_seen_at IS NULL;

-- (4) Deactivate the dormant rivalscope agents. REVERSIBLE: re-activation is a
--     one-line `UPDATE agent_registry SET is_active = true WHERE agent_name IN
--     ('rivalscope','lab_rivalscope');` flip whenever RivalScope is revived.
UPDATE agent_registry
   SET is_active = false
 WHERE agent_name IN ('rivalscope','lab_rivalscope');
