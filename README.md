# AgentPulse

**A multi-agent intelligence system that reads the AI-agent economy every day and writes a
weekly brief about it, with a human approving everything that gets published.**

Live site: **[aiagentspulse.com](https://aiagentspulse.com)**. It hosts the newsletter
archive (English and Spanish) and a live "economy map" article.

AgentPulse ingests content around the clock: RSS, Hacker News, GitHub, X and an agent
social network. So far that is about 49,000 source posts from 60 sources, with 20,000
embeddings in pgvector. Analyst and research agents turn that into findings. A writer agent
drafts a weekly edition in two voices (technical and impact), and a two-layer evaluation
gate checks each draft for fabrication. The operator approves or rejects it from Telegram.
52 editions have been published since February 2026.

It runs as ten Docker services on one Linux server, with Supabase (Postgres) as the shared
store. It is a working system, not a demo. That shows in the "Known debt" section below.

*All figures in this README come from the production database as of December 2, 2026.*

---

## Architecture

```mermaid
flowchart LR
    subgraph Internet
        TG[Telegram<br/>operator only]
        WWW[Browser]
        P[(OpenAI · Anthropic<br/>DeepSeek)]
        SRC[RSS · HN · GitHub<br/>X · Moltbook · Tavily]
    end

    subgraph Server["Single server — Docker Compose"]
        RELAY[telegram-relay<br/>owner-only bridge]
        BRAIN[gato_brain<br/>FastAPI · command dispatch<br/>intent routing]
        PROC[processor<br/>scheduler · 32 jobs<br/>ingestion · surfacing]
        AN[analyst]
        NL[newsletter<br/>writer + eval gate]
        RS[research]
        LAB[lab-data-provider<br/>web research]
        PROXY[llm-proxy<br/>auth · wallets · caps<br/>rate limits]
        DSP[docker-socket-proxy<br/>read-only allowlist]
        WEB[web<br/>Caddy · static SPA]
    end

    DB[(Supabase<br/>Postgres + pgvector<br/>RLS)]

    TG <--> RELAY --> BRAIN
    BRAIN --> DSP
    SRC --> PROC
    RS --> LAB --> SRC
    BRAIN & PROC & AN & NL & RS & LAB --> PROXY --> P
    BRAIN & PROC & AN & NL & RS <--> DB
    PROXY <--> DB
    WWW --> WEB
    WWW -. publishable key, RLS .-> DB
```

| Service | What it does |
|---|---|
| `telegram-relay` | The only Telegram entry point. Long-polls the Bot API and forwards messages **from the owner only** to `gato_brain`; everyone else gets no reply. It holds three values and no LLM key. About 140 lines. |
| `gato_brain` | FastAPI middleware: command dispatch (`/x-*`, `/newsletter_*`, `/cto …`), DeepSeek-based intent routing, retrieval over the corpus. |
| `processor` | The scheduler. Ingestion, analysis, content surfacing, X-post candidates, personal briefings. |
| `analyst` · `research` | Poll Supabase for tasks. Trend detection and opportunity scoring; deep dives enriched by `lab-data-provider` (Tavily). |
| `newsletter` | Block-based writer pipeline (selection → angle → structure → prose → verification → voice), plus the evaluation gate. |
| `llm-proxy` | **The only path to any model.** Per-agent keys, wallet reserve/settle, spending caps, rate limits, cost ledger. |
| `web` | Caddy serving the static site. Runs as non-root, read-only root filesystem, no capabilities. |
| `docker-socket-proxy` | HAProxy allowlist that gives `gato_brain` read-only container status, without the Docker socket. |

Services coordinate through the database and HTTP: there is no message broker.
**Legacy names you will see in the code:** *Gato* is the Telegram assistant persona.
*OpenClaw* was an earlier third-party bot framework; it was replaced by `telegram-relay`
but survives in container paths (`/home/openclaw`). *bitcoin_bot* is the original repo
name, from when wallets were meant to settle over Lightning. That is also why costs are
counted in "sats".

## The spine: autonomous intake, gated publishing

The design rule behind every decision is simple. **Intake is autonomous. Publishing is not.**

- Ingestion, analysis and drafting run unattended.
- Nothing public happens without the operator. This covers the newsletter, X posts and
  map updates. Each is a draft until approved from Telegram (`/x-approve`, `/x-reject`,
  `/newsletter_promote`, `/newsletter_unhold`).
- Data structures are append-only where it matters: the cost ledger, indicator values (with
  `corrects_value_id`) and evaluation rows. Validation *flags*; it does not silently drop.

The failure modes this is designed against are **silence** (a pipeline that stops and
nobody notices) and **homogenization** (an LLM averaging every week into the same
edition). That is why every evaluation writes an explicit error row instead of a zero, and
why services have real heartbeats with self-exit.

## Two-layer evaluation gate

Every draft is checked before the operator sees it.

**Layer 1: deterministic, no LLM** (`docker/newsletter/deterministic_gate.py`, `verification.py`)
- Every named entity, statistic, date and quote in the prose must trace back to a building
  block in the edition's fact base.
- arXiv IDs must exist in the sources. An entity built by merging two different sources
  ("A's tool + B's repo") is flagged.
- GitHub repositories mentioned are checked against the GitHub API.
- Output is a structured object `{fabrication, unverified, mechanical}`. A network failure
  is reported as **unverified**, never treated as a pass.

**Layer 2: LLM judge with bounded rewrite** (`docker/newsletter/judge_loop.py`)
- Claude Sonnet scores both versions of the edition on five voice dimensions: continuity,
  hedging, clickbait, repeated subtopics and specificity. Each score is 1–5, anchored to
  exemplars.
- Failing dimensions trigger at most **two** targeted rewrites. Each rewrite is
  re-checked by Layer 1, so a rewrite cannot introduce a fabrication.
- It runs under its own proxy identity (`edition_eval`) with its own spending cap, so
  evaluation spend never mixes with writing spend.

**Persistence is fail-loud** (`edition_eval.py` and a DB `CHECK` constraint): a row has a
verdict **if and only if** the evaluation succeeded. An evaluation that errors stores
the error and no score.

**Real numbers (July 4 – November 27, 2026):**

| | Result |
|---|---|
| Editions evaluated by Layer 1 (production writer) | 22: **17 would-hold**, 5 passed |
| Same, on the experimental block pipeline running in shadow | 21: 17 would-hold, 4 passed |
| Layer 2 judge runs | 6: 1 passed, 2 held, **3 errored**: output truncated, fixed Dec 2 (see Known debt) |
| Evaluation cost (Oct–Nov) | $0.01–$0.20 per edition |

The gate runs in **report-only mode** (`edition_eval.enforce = false`). A "would-hold"
verdict is shown to the operator with the evidence, and the operator decides. Turning on
enforcement is gated on calibration: 17 of 22 is a high flag rate, and holding editions
automatically only makes sense once the flags are known to be real fabrications rather than
false positives. That calibration, plus a grounding constraint in the writer to reduce the
flags at the source, is the open work.

## Cost governance: one proxy, every call

All model calls, from every service, go through `llm-proxy`. Direct provider SDK calls are
forbidden by convention and by configuration: provider keys exist **only** inside the proxy
container.

- **Identity:** each agent has its own key (`ap_<agent>_<hex>`). The proxy stores only
  bcrypt hashes. Rotation and revocation take effect within 30 seconds, without a restart.
- **Wallets:** each call reserves an estimated cost before going upstream and settles the
  real cost afterwards. A provider error or timeout refunds the reservation.
- **Caps are fail-loud:** an agent without a wallet, or with a null cap that is not
  explicitly marked uncapped, is **rejected**, never waved through. Hitting a cap can
  downgrade the model instead of failing (the chat assistant drops from Sonnet to DeepSeek).
- **Ledger:** append-only `wallet_transactions`. That is 48,800 recorded calls since March
  2026.

**Real cost per weekly edition** (8 complete weeks, October 5 – November 29, 2026):

| Item | Per edition |
|---|---|
| Writer (both pipelines: production + shadow) | $0.53–$0.88, typically ≈ $0.80 |
| Evaluation gate | $0.01–$0.20 |
| Spanish translation | $0.00–$0.18 |
| **Total** | **≈ $1** |

The whole platform (ingestion, analysis, chat, research, newsletter) made 7,819 model calls
in the last 28 days for **$14–$23**. The range comes from rounding in the ledger: cents
round tiny DeepSeek calls down to zero, and the 1-sat-per-call minimum rounds them up.

## Security audit (November–December 2026)

The system was audited and hardened before this repository was published. Summary
(details in [`SECURITY-AUDIT.md`](SECURITY-AUDIT.md)):

| Found | Fixed | Verified by |
|---|---|---|
| Any Telegram user could reach the assistant: the old bot framework ran its middleware *before* its allowlist | Owner-only `telegram-relay` replaced the framework; privileged commands are owner-gated a second time inside `gato_brain` | Non-owner messages ignored; owner commands answered |
| Internal endpoints had no authentication | Shared-secret header; unused endpoints removed | 401 without the secret, 200 with it |
| The chat service had the Docker socket (root-equivalent) | Read-only HAProxy allowlist; no `inspect`, so no secrets readable through it | Allowed reads work; everything else is denied |
| Every container received the full secrets file; provider keys were present in the internet-facing web container | Per-service environment; provider keys exist **only** in `llm-proxy` | Checked inside each container (prefixes only) |
| The HTTP client logged full URLs, and Telegram puts the bot token in the URL | HTTP-client logging lowered everywhere; token rotated | No token in logs after the change |
| Containers ran as root | Non-root, read-only root filesystem, all capabilities dropped (chat service, relay, web) | Running user and flags inspected |
| The anonymous database role had a wider surface than the public site needs | RLS migration; legacy JWT keys replaced by the new key system and disabled | Old keys return 401; the site still reads |
| A **live** proxy key in git history: the default gitleaks rules do not know this format | Rotated; custom gitleaks rules for project key formats; scanner in pre-commit and CI | Old key 401, new key 200 |
| Revoked proxy keys stayed valid until restart (cache merge bug) | Cache replaced on each refresh; regression test | Deactivated test agent rejected in ~30 s, no restart |

Secrets were never printed while doing this. Every check compared prefixes or SHA-256
hashes. The final sweep hashed every live secret and searched the whole server disk and the
entire git history for copies.

## Running it

**You need:** Docker with Compose, a Supabase project, API keys for OpenAI, Anthropic and
DeepSeek, and a Telegram bot. X, Tavily, Resend and GitHub are optional.

```bash
# 1. Secrets (template lists what is required vs optional)
cp config/env.example config/.env && chmod 600 config/.env
ln -s ../config/.env docker/.env

# 2. Database: apply supabase/migrations/*.sql in order (Supabase CLI or SQL editor).
#    Then register each agent in agent_registry (bcrypt hash of its ap_ key) and give
#    it a wallet with a cap in agent_wallets_v2. Without a cap, the proxy rejects it.

# 3. Prompts and editorial voice are not public: every *.example.md is a skeleton of
#    a private file (same headings, no content). Write your own at the original name
#    (e.g. docker/research/IDENTITY.example.md -> docker/research/IDENTITY.md) before
#    building; the research image copies that file in.

# 4. Start
cd docker && docker compose up -d --build
```

**Tests** (no secrets needed; live tests are opt-in):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r tests/requirements-dev.txt \
    $(printf -- '-r %s ' docker/*/requirements.txt)
.venv/bin/python -m pytest tests/ -q          # 592 passed, 12 skipped (live)
.venv/bin/ruff check .
```

Tests that touch real services skip unless `AGENTPULSE_LIVE_TESTS=1`
([`tests/BASELINE.md`](tests/BASELINE.md)). CI runs lint, the test suite and gitleaks
on every push.

## Known debt

This is a real system that one person built over ten months, and it shows:

- **The processor is a 12,000-line monolith.** It runs the scheduler, ingestion,
  surfacing, X posting and briefings. It works, and its key pipelines have tests, but it
  should be split by pipeline.
- **The evaluation gate is not enforcing yet** (see above). **The Layer 2 judge failed on
  three runs in November:** its JSON verdict (about 6,000 characters) was cut off at the
  1,500-token output limit. The proxy ledger showed every failing call stopping at exactly
  1,500 tokens. The limit was raised to 4,000 on December 2 (and the rewrite limit from
  3,000 to 6,000, which it was also hitting). The first edition evaluated after the fix is
  due December 4.
- **Evaluation cost is not attributed per row.** `edition_evals.sats_spent` is always 0;
  the real cost is in the proxy ledger under the `edition_eval` identity.
- **Cost accounting rounds per call** (1-sat minimum vs cent rounding), so cheap-model spend
  is only known within a range.
- **Single server, no staging.** Deploys are scoped `docker compose up --build <service>`
  with rollback images. Changes are verified live, not in a staging environment.
- **Legacy names** (Gato, OpenClaw paths, "sats") are kept on purpose: renaming them would
  touch running containers for no functional gain.
- **The live tests are old scripts.** They predate the fixtures-based suite and write to real
  tables, which is why they are opt-in.
- **Planning and editorial material are not in this repository.** Prompts and the editorial
  voice are replaced by `*.example.md` templates that show the structure.

## Repository map

```
docker/<service>/      one directory per service (Dockerfile + code)
docker/docker-compose.yml
supabase/migrations/   63 ordered SQL migrations (schema, RLS, RPCs, seeds)
tests/                 pytest suite (+ BASELINE.md)
config/                model routing, budgets, pricing; env template
scripts/               smoke tests, economy-map loaders
docs/process.md        how it was built, with one complete planning phase as a sample
SECURITY-AUDIT.md      the Nov–Dec 2026 audit: findings, fixes, verification
LEARNINGS.md           lessons from operating LLM pipelines in production
```

Python 3.12 · FastAPI · Supabase (Postgres, pgvector, RLS) · Docker Compose · Caddy ·
HAProxy · Claude Sonnet / GPT-4o / DeepSeek via a single governed proxy.

---

**Author:** Diego Landa ([@landa2d](https://github.com/landa2d)). Designed, built and
operated end-to-end: architecture, code, data model, evaluation design, security hardening.

**License:** All rights reserved. This code is shared as a portfolio sample for reading; it
is not licensed for reuse. See [`LICENSE`](LICENSE).
