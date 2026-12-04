# Test Baseline

Source of truth for what the test suite does on a clean run. It replaces the 2026-10-20
baseline (592 passed / 40 failed / 5 errors, run on the production host), which is kept in
the tag `archive/pre-showcase-2026-12-02`.

- **Date:** 2026-12-02
- **Where:** developer Mac, in a clean venv. No `config/.env` and no secrets in the
  environment. CI runs the same thing (`.github/workflows/ci.yml`).
- **Python:** 3.12.16, the same version as the service images.
- **pytest:** 9.2.0. **pytest-asyncio:** 1.5.0. **ruff:** 0.17.6.

## Environment

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r tests/requirements-dev.txt \
    $(printf -- '-r %s ' docker/*/requirements.txt)
```

## Command

```bash
.venv/bin/python -m pytest tests/ -q -p no:cacheprovider --timeout=120 -rs
```

No `--ignore` flags any more. Live tests protect themselves (see below), so the whole
directory is safe to run anywhere, including the production host.

## Result

```
592 passed, 12 skipped in ~1s
```

| Outcome | Count |
|---|---|
| passed | 592 |
| failed | 0 |
| errors | 0 |
| xfailed | 0 |
| skipped | 12, all listed below |

Every test file also passes **when run on its own**. This was checked file by file on
2026-12-02. Before that day, 9 files only passed because an earlier file happened to set
`OPENCLAW_DATA_DIR`. `conftest.py` now sets it for the whole session.

## The 12 skips

| Count | Where | Why |
|---|---|---|
| 6 | `test_1a_source_ingestion`, `test_1b_schema`, `test_1d_radar_section`, `test_integration_phase1`, `test_newsletter_quality`, `test_phase2_integration` (whole modules) | **LIVE.** They create real Supabase clients with the service key (production writes) and/or call LLM providers directly. They are skipped at import unless `AGENTPULSE_LIVE_TESTS=1` |
| 4 | `test_llm_proxy.py` integration classes (`@pytest.mark.integration`) | Real OpenAI/Anthropic round-trips, which cost money. Gated by the same variable in `conftest.py` |
| 2 | `test_05_intake.py` | Its own older opt-in (`INTK05_LIVE_DB=1`) and the Supabase credentials it needs |

**Opting in** (`AGENTPULSE_LIVE_TESTS=1`) runs against real services, and on the
production host that means production data. Do it deliberately.

## What changed on 2026-12-02 (from 40 failures + 5 errors to 0)

No production code was changed to make a test pass. Every fix was to an out-of-date test:

| Tests | Cause | Fix |
|---|---|---|
| ~29 async tests | `pytest-asyncio` was not installed | Added to `requirements-dev.txt` |
| 9 in `test_llm_proxy.py` (429 instead of 200/500/504) | The tests predate the fail-loud governance gate (spec 02): an agent with no `agent_wallets_v2` row is now rejected with 429 | Autouse fixture stubs `check_governance` → allow. These tests cover auth, routing and refunds, not governance |
| 4 in `test_llm_proxy.py`, 1 in `test_07_synthesis.py` | Model id renamed `claude-sonnet-4-20250514` → `claude-sonnet-4-6` | Updated the id |
| `test_deepseek_typical_usage` | DeepSeek pricing updated to $0.27 / $1.10 per 1M | Expected 4 sats (was 1) |
| 2 in `test_schemas.py` | `ProactiveAnalysisInput` contract changed on 2026-03-23 to `{anomalies, budget}`, which is what the processor sends | Rewrote the 4 tests for the current contract |
| 9 files failing in isolation | Service modules create `/home/openclaw/.openclaw` at import | `conftest.py` points `OPENCLAW_DATA_DIR` at a temp dir |
| 8 × F821 in the integration tests | `import httpx` was missing, so they would have crashed when run live | Added the import |
| Live tests ran by default | The `--run-integration` hooks lived in a test module, where pytest never reads them | Moved the gate to `conftest.py` |
| `test_36_backfill.py` | Its script was retired with phase 36 | Removed (kept in the archive tag) |

New since the old baseline: `tests/test_llm_proxy_key_revocation.py` (3 tests for the proxy
cache-eviction fix of 2026-12-02).
