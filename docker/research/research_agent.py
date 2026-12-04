#!/usr/bin/env python3
"""
AgentPulse Research Agent — Conviction-Driven Thesis Builder

Standalone processor that:
1. Polls research_queue for highest-priority queued item
2. Gathers multi-tier source material
3. Calls Anthropic Claude with the Research Agent system prompt
4. Parses structured thesis output
5. Stores result in spotlight_history
6. Updates queue status through its lifecycle

Runs as a Docker service alongside the other AgentPulse processors.
"""

import json
import logging
import os
import re
import signal
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anthropic
import httpx
from dotenv import load_dotenv
from pydantic import ValidationError
from supabase import create_client, Client

from schemas import SpotlightOutput

load_dotenv()

# ============================================================================
# Configuration
# ============================================================================

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")
OPENCLAW_DATA_DIR = os.getenv("OPENCLAW_DATA_DIR", "/home/openclaw/.openclaw")


def require_env(names):
    """Fail loud on missing env. Each element may be 'A|B' alternatives (any non-empty satisfies)."""
    missing = [n for n in names if not any(os.getenv(alt) for alt in n.split('|'))]
    if missing:
        raise RuntimeError(f"missing required env: {', '.join(missing)}")

MODEL = os.getenv("RESEARCH_MODEL", "claude-sonnet-4-6")
POLL_INTERVAL = int(os.getenv("RESEARCH_POLL_INTERVAL", "60"))
MAX_SOURCE_TOKENS = int(os.getenv("RESEARCH_MAX_SOURCE_TOKENS", "8000"))
MAX_GENERATION_TOKENS = int(os.getenv("RESEARCH_MAX_GENERATION_TOKENS", "2000"))
SOURCE_WINDOW_GENERAL = int(os.getenv("RESEARCH_SOURCE_WINDOW_GENERAL", "7"))
SOURCE_WINDOW_TL = int(os.getenv("RESEARCH_SOURCE_WINDOW_TL", "14"))
MAX_EXECUTION_TIME = int(os.getenv("RESEARCH_MAX_EXECUTION_TIME", "300"))
RETRY_ON_FAILURE = int(os.getenv("RESEARCH_RETRY_ON_FAILURE", "1"))

LOG_DIR = Path(OPENCLAW_DATA_DIR) / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_DIR / "research-agent.log"),
    ],
)
logger = logging.getLogger("research-agent")
# httpx logs every request URL at INFO, and Telegram puts the bot token IN the URL
# (it leaked into processor logs; found 2026-12-01). Warnings and errors still show.
logging.getLogger("httpx").setLevel(logging.WARNING)

# ── Liveness (A3 step 3, operator decision 2026-11-30) ─────────────────────────
# The main loop calls _beat() every iteration and after every task. A daemon thread
# checks once a minute; if the loop has not beaten for LIVENESS_MAX_STALL_SECONDS the
# process exits with code 1 and Docker's `restart: unless-stopped` brings it back —
# this is what recovers a HUNG service (alive but stuck, e.g. a call with no timeout),
# which the old pgrep healthcheck could not see. No Docker socket involved. The compose
# healthcheck reads HEARTBEAT_FILE's age with the same threshold, so /cto status and
# the processor watchdog see "unhealthy" too. Stuck agent_tasks left behind are reset by
# the processor watchdog after 30 min. Threshold per service is set in compose
# (calibrated 2026-11-30 against 90 days of task durations).
HEARTBEAT_FILE = "/tmp/heartbeat"
LIVENESS_MAX_STALL_SECONDS = int(os.getenv("LIVENESS_MAX_STALL_SECONDS", "2700"))
_last_beat = time.monotonic()


def _beat() -> None:
    global _last_beat
    _last_beat = time.monotonic()
    try:
        with open(HEARTBEAT_FILE, "w") as f:
            f.write(str(int(time.time())))
    except OSError:
        pass


def _start_liveness_watchdog() -> None:
    def _watch():
        while True:
            time.sleep(60)
            stalled = time.monotonic() - _last_beat
            if stalled > LIVENESS_MAX_STALL_SECONDS:
                logger.critical(
                    "[LIVENESS] main loop stalled %.0fs (> %ss) — exiting so Docker restarts the container",
                    stalled, LIVENESS_MAX_STALL_SECONDS,
                )
                os._exit(1)

    _beat()
    threading.Thread(target=_watch, daemon=True, name="liveness").start()


supabase: Client | None = None

SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "IDENTITY.md"
_system_prompt_cache: str | None = None
_system_prompt_mtime: float = 0

AGENT_NAME = os.getenv("AGENT_NAME", "research")
LLM_PROXY_URL = os.getenv("LLM_PROXY_URL", "http://llm-proxy:8200")
LLM_PROXY_ECONOMICS_URL = os.getenv("LLM_PROXY_URL", "http://llm-proxy:8200")
_agent_api_key: str | None = os.getenv("AGENT_API_KEY") or None
proxy_client: anthropic.Anthropic | None = None

REQUIRED_OUTPUT_FIELDS = ["thesis", "evidence", "counter_argument", "prediction", "builder_implications"]

WORKSPACE = Path(OPENCLAW_DATA_DIR) / "workspace"
TRIGGER_DIR = WORKSPACE / "agentpulse" / "queue" / "research"
TRIGGER_DIR.mkdir(parents=True, exist_ok=True)

running = True


def handle_shutdown(signum, frame):
    global running
    logger.info(f"Received signal {signum}, shutting down gracefully...")
    running = False


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


# ============================================================================
# Initialization
# ============================================================================

def init():
    global supabase, proxy_client

    if SUPABASE_URL and SUPABASE_KEY:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
        logger.info("Supabase client initialized")
    else:
        logger.error("SUPABASE_URL or SUPABASE_KEY missing — cannot start")
        sys.exit(1)

    # Proxy-routed Anthropic client only — no direct-SDK fallback (spec 02 / WS-02).
    # AGENT_API_KEY comes from compose ${LLM_PROXY_RESEARCH_KEY:?}.
    if not _agent_api_key or not LLM_PROXY_URL:
        logger.error("AGENT_API_KEY or LLM_PROXY_URL missing — proxy wiring missing, refusing to start ungoverned")
        sys.exit(1)

    proxy_client = anthropic.Anthropic(api_key=_agent_api_key, base_url=f"{LLM_PROXY_URL}/anthropic")
    logger.info(f"Proxy-routed Anthropic client initialized ({LLM_PROXY_URL})")


def load_system_prompt() -> str:
    global _system_prompt_cache, _system_prompt_mtime

    if not SYSTEM_PROMPT_PATH.exists():
        logger.warning(f"System prompt not found at {SYSTEM_PROMPT_PATH}, using embedded fallback")
        return "You are the AgentPulse Research Agent. Produce a sharp, opinionated thesis with structured JSON output."

    mtime = SYSTEM_PROMPT_PATH.stat().st_mtime
    if _system_prompt_cache and mtime == _system_prompt_mtime:
        return _system_prompt_cache

    _system_prompt_cache = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    _system_prompt_mtime = mtime
    logger.info("System prompt loaded/reloaded")
    return _system_prompt_cache


# ============================================================================
# Economics context (self-awareness)
# ============================================================================

_economics_cache: str | None = None
_economics_fetched_at: float = 0
_ECONOMICS_TTL = 300


def _get_agent_api_key() -> str:
    """Return cached API key, or look it up from Supabase on first call."""
    global _agent_api_key
    if _agent_api_key:
        return _agent_api_key
    try:
        result = supabase.table("agent_api_keys").select("api_key").eq("agent_name", AGENT_NAME).limit(1).execute()
        if result.data:
            _agent_api_key = result.data[0]["api_key"]
            return _agent_api_key
    except Exception:
        pass
    return ""


def fetch_economics_block() -> str:
    """Fetch spending summary from the proxy and format as a system prompt block.
    Non-blocking: returns empty string on any failure. 2-second timeout."""
    global _economics_cache, _economics_fetched_at

    now = time.time()
    if _economics_cache is not None and (now - _economics_fetched_at) < _ECONOMICS_TTL:
        return _economics_cache

    api_key = _get_agent_api_key()
    if not api_key:
        return ""

    try:
        resp = httpx.get(
            f"{LLM_PROXY_ECONOMICS_URL}/v1/proxy/wallet/{AGENT_NAME}/summary?period=7d",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=5,
        )
        if resp.status_code != 200:
            logger.debug(f"Economics fetch returned {resp.status_code}")
            return _economics_cache or ""
        d = resp.json()
        cap_sats = d.get("spending_cap_sats") or 0
        cap_window = d.get("spending_cap_window") or "n/a"
        util = d.get("budget_utilization_pct")
        util_str = f"{util}%" if util is not None else "no cap"
        trend_str = d.get("trend_vs_previous_period", "flat")
        _economics_cache = (
            "\n\n---\n"
            "YOUR ECONOMICS (last 7 days):\n"
            f"Balance: {d['balance_sats']:,} sats | Spent: {d['spent_sats']:,} sats | Calls: {d['calls']:,}\n"
            f"Budget utilization: {util_str} of {cap_sats:,} sats {cap_window} cap\n"
            f"Cap hits: {d.get('cap_hits_in_period', 0)} | Trend: {trend_str} vs prior week\n"
            "---"
        )
        _economics_fetched_at = now
        logger.info(f"Economics context refreshed: {d['spent_sats']} sats spent, {d['calls']} calls")
    except Exception as e:
        logger.debug(f"Economics fetch failed (non-critical): {e}")

    return _economics_cache or ""


# ============================================================================
# Data Provider Integration (agent-to-agent)
# ============================================================================

DATA_PROVIDER_URL = os.getenv("DATA_PROVIDER_URL", "http://lab-data-provider:8300")
DATA_PROVIDER_TIMEOUT = 30  # seconds


def fetch_external_research(topic: str, depth: str = "deep", max_sources: int = 5) -> dict | None:
    """Call the Lab Data Provider for web research. Returns result dict or None on failure."""
    api_key = _agent_api_key or _get_agent_api_key()
    if not api_key:
        logger.debug("No API key for external research")
        return None

    try:
        # 1. Request research from the Data Provider
        resp = httpx.post(
            f"{DATA_PROVIDER_URL}/research",
            json={"topic": topic, "depth": depth, "max_sources": max_sources},
            timeout=DATA_PROVIDER_TIMEOUT,
        )
        if resp.status_code != 200:
            logger.warning(f"Data Provider returned {resp.status_code}: {resp.text[:200]}")
            return None

        result = resp.json()
        cost_sats = result.get("cost_sats", 0)
        logger.info(
            f"Data Provider: {result.get('source_count', 0)} sources for '{topic[:40]}', "
            f"cost={cost_sats} sats, synthesis={len(result.get('synthesis', ''))} chars"
        )

        # 2. Pay for the research via the proxy
        if cost_sats > 0:
            pay_resp = httpx.post(
                f"{LLM_PROXY_URL}/v1/proxy/pay",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "from_agent": AGENT_NAME,
                    "to_agent": "lab_data-provider",
                    "amount_sats": cost_sats,
                    "reason": "web_research",
                },
                timeout=10,
            )
            if pay_resp.status_code == 200:
                pay_data = pay_resp.json()
                logger.info(
                    f"Payment OK: {cost_sats} sats → lab_data-provider "
                    f"(research balance: {pay_data.get('from_balance')} sats)"
                )
            else:
                logger.warning(f"Payment failed ({pay_resp.status_code}): {pay_resp.text[:200]} — using data anyway")

        return result

    except httpx.ConnectError:
        logger.debug("Data Provider unreachable — skipping external research")
        return None
    except Exception as e:
        logger.warning(f"External research failed (non-blocking): {e}")
        return None


def format_external_research(result: dict) -> str:
    """Format Data Provider results as context for the Claude prompt."""
    lines = ["\n=== EXTERNAL WEB RESEARCH (from Data Provider agent) ==="]

    if result.get("synthesis"):
        lines.append(f"\nSynthesis:\n{result['synthesis']}")

    sources = result.get("sources", [])
    if sources:
        lines.append(f"\nSources ({len(sources)}):")
        for s in sources:
            lines.append(f"- {s.get('title', 'Untitled')}: {s.get('url', '')}")
            excerpt = s.get("excerpt", "")
            if excerpt:
                lines.append(f"  {excerpt[:200]}")

    return "\n".join(lines)


# ============================================================================
# Queue Management
# ============================================================================

def poll_queue() -> dict | None:
    """Atomically claim the highest-priority queued item via FOR UPDATE SKIP LOCKED."""
    result = supabase.rpc("claim_research_task", {"p_limit": 1}).execute()
    return result.data[0] if result.data else None


def update_queue_status(queue_id: str, status: str, **extra):
    update = {"status": status}
    if status == "in_progress":
        update["started_at"] = datetime.now(timezone.utc).isoformat()
    elif status in ("completed", "failed"):
        update["completed_at"] = datetime.now(timezone.utc).isoformat()
    update.update(extra)

    supabase.table("research_queue").update(update).eq("id", queue_id).execute()
    logger.info(f"Queue {queue_id}: status -> {status}")


# ============================================================================
# Source Gathering
# ============================================================================

def gather_sources(topic_id: str, topic_name: str, context_payload: dict | None = None) -> dict:
    """Pull source material from all tiers for the given topic."""
    search_terms = topic_name.lower().replace("_", " ").split()
    now = datetime.now(timezone.utc)

    general_cutoff = (now - timedelta(days=SOURCE_WINDOW_GENERAL)).isoformat()
    tl_cutoff = (now - timedelta(days=SOURCE_WINDOW_TL)).isoformat()

    general_posts = []
    tl_posts = []
    github_posts = []

    try:
        result = supabase.table("source_posts")\
            .select("title, body, source, source_url, score, tags")\
            .gte("scraped_at", general_cutoff)\
            .order("score", desc=True)\
            .limit(200)\
            .execute()

        for p in (result.data or []):
            text = f"{p.get('title', '')} {p.get('body', '')}".lower()
            if not any(term in text for term in search_terms):
                continue
            src = p.get("source", "")
            if src.startswith("x_source_"):
                continue
            elif src == "github":
                github_posts.append(p)
            else:
                general_posts.append(p)

        general_posts = general_posts[:20]
        github_posts = github_posts[:10]
    except Exception as e:
        logger.warning(f"General source gathering failed: {e}")

    # X source accounts (tier 2, 14-day window)
    try:
        result = supabase.table("source_posts")\
            .select("title, body, source, source_url, score, tags, metadata")\
            .like("source", "x_source_%")\
            .gte("scraped_at", tl_cutoff)\
            .order("scraped_at", desc=True)\
            .limit(100)\
            .execute()

        for p in (result.data or []):
            text = f"{p.get('title', '')} {p.get('body', '')}".lower()
            if any(term in text for term in search_terms):
                tl_posts.append(p)
    except Exception as e:
        logger.warning(f"X source account gathering failed: {e}")

    tl_posts = tl_posts[:20]

    lifecycle_context = None
    try:
        te = supabase.table("topic_evolution")\
            .select("*")\
            .eq("topic_key", topic_id)\
            .limit(1)\
            .execute()
        if te.data:
            lifecycle_context = te.data[0]
    except Exception as e:
        logger.warning(f"Topic lifecycle lookup failed: {e}")

    total = len(general_posts) + len(tl_posts) + len(github_posts)
    logger.info(f"Sources gathered: {len(general_posts)} general, {len(tl_posts)} TL+X, {len(github_posts)} GitHub = {total} total")

    return {
        "general": general_posts,
        "x_sources": tl_posts,
        "github": github_posts,
        "lifecycle": lifecycle_context,
        "analyst_context": context_payload,
        "total_sources": total,
    }


def gather_synthesis_sources(queue_item: dict) -> dict:
    """For synthesis mode: gather sources for the top 3 emerging topics."""
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=SOURCE_WINDOW_GENERAL)).isoformat()

    te = supabase.table("topic_evolution")\
        .select("*")\
        .eq("current_stage", "emerging")\
        .order("last_updated", desc=True)\
        .limit(3)\
        .execute()

    topics = te.data or []
    if not topics:
        te = supabase.table("topic_evolution")\
            .select("*")\
            .order("last_updated", desc=True)\
            .limit(3)\
            .execute()
        topics = te.data or []

    all_posts = []
    topic_names = []
    for t in topics:
        key = t.get("topic_key", "")
        topic_names.append(key.replace("_", " ").title())
        terms = key.replace("_", " ").split()

        result = supabase.table("source_posts")\
            .select("title, body, source, source_url, score")\
            .gte("scraped_at", cutoff)\
            .order("score", desc=True)\
            .limit(50)\
            .execute()

        for p in (result.data or []):
            text = f"{p.get('title', '')} {p.get('body', '')}".lower()
            if any(term in text for term in terms):
                all_posts.append(p)

    logger.info(f"Synthesis sources: {len(all_posts)} posts across topics: {topic_names}")

    return {
        "general": all_posts[:30],
        "x_sources": [],
        "github": [],
        "lifecycle": None,
        "analyst_context": queue_item.get("context_payload"),
        "total_sources": len(all_posts[:30]),
        "synthesis_topics": topic_names,
    }


# ============================================================================
# Context Window Builder
# ============================================================================

def build_context_window(queue_item: dict, sources: dict) -> str:
    """Format sources into a context string for the LLM, respecting token budget."""
    topic_name = queue_item.get("topic_name", "Unknown")
    lifecycle_phase = queue_item.get("lifecycle_phase", "unknown")
    mode = queue_item.get("mode", "spotlight")

    sections = []
    sections.append(f"Topic: {topic_name}")
    sections.append(f"Lifecycle Phase: {lifecycle_phase}")
    sections.append(f"Mode: {mode}")
    sections.append(f"Source Diversity: {sources['total_sources']} items across {_count_distinct_sources(sources)} sources")

    if sources.get("synthesis_topics"):
        sections.append(f"Synthesis Topics: {', '.join(sources['synthesis_topics'])}")

    if sources.get("analyst_context"):
        ctx = sources["analyst_context"]
        if isinstance(ctx, dict):
            sections.append(f"\n=== ANALYST CONTEXT ===\n{json.dumps(ctx, indent=2, default=str)[:1000]}")
        else:
            sections.append(f"\n=== ANALYST CONTEXT ===\n{str(ctx)[:1000]}")

    if sources.get("lifecycle"):
        lc = sources["lifecycle"]
        snaps = lc.get("snapshots") or []
        sections.append(f"\n=== LIFECYCLE DATA ===")
        sections.append(f"Stage: {lc.get('current_stage', 'unknown')}")
        sections.append(f"Snapshots: {len(snaps)}")
        if snaps:
            latest = snaps[-1]
            sections.append(f"Latest: mentions={latest.get('mentions', 0)}")

    char_budget = MAX_SOURCE_TOKENS * 4

    tl_text = _format_source_section("X SOURCE ACCOUNTS (Tier 2)", sources.get("x_sources", []))
    general_text = _format_source_section("GENERAL SOURCES (Tier 2-3)", sources.get("general", []))
    github_text = _format_source_section("GITHUB ACTIVITY (Tier 4)", sources.get("github", []))

    remaining = char_budget - len("\n".join(sections))
    for section_text in [tl_text, general_text, github_text]:
        if remaining <= 0:
            break
        truncated = section_text[:remaining]
        sections.append(truncated)
        remaining -= len(truncated)

    return "\n".join(sections)


def _format_source_section(header: str, posts: list) -> str:
    if not posts:
        return f"\n=== {header} ===\n(no items)"
    lines = [f"\n=== {header} ({len(posts)} items) ==="]
    for p in posts:
        lines.append(f"\n[{p.get('source', '?')}] {p.get('title', 'Untitled')}")
        url = p.get("source_url", "")
        if url:
            lines.append(f"URL: {url}")
        body = (p.get("body") or "")[:400]
        if body:
            lines.append(body)
    return "\n".join(lines)


def _count_distinct_sources(sources: dict) -> int:
    all_sources = set()
    for key in ["general", "x_sources", "github"]:
        for p in sources.get(key, []):
            all_sources.add(p.get("source", "unknown"))
    return len(all_sources)


# ============================================================================
# Cost tracking
# ============================================================================

def _load_pricing() -> dict:
    """Load pricing config from agentpulse-config.json."""
    config_path = Path(OPENCLAW_DATA_DIR) / "config" / "agentpulse-config.json"
    try:
        if config_path.exists():
            with open(config_path) as f:
                return json.load(f).get("pricing", {})
    except Exception:
        pass
    return {}


def _load_wallet_pricing() -> dict:
    """Load wallet pricing config from agentpulse-config.json."""
    config_path = Path(OPENCLAW_DATA_DIR) / "config" / "agentpulse-config.json"
    try:
        if config_path.exists():
            with open(config_path) as f:
                return json.load(f).get("wallet_pricing", {})
    except Exception:
        pass
    return {}


def log_llm_call(agent_name, task_type, model, usage, duration_ms=0):
    """Log an LLM call with token counts and estimated cost."""
    try:
        pricing = _load_pricing().get(model, {})
        input_tok = getattr(usage, 'input_tokens', 0) or getattr(usage, 'prompt_tokens', 0) or 0
        output_tok = getattr(usage, 'output_tokens', 0) or getattr(usage, 'completion_tokens', 0) or 0
        total_tok = input_tok + output_tok
        cost = (input_tok * pricing.get("input", 0) + output_tok * pricing.get("output", 0)) / 1_000_000

        supabase.table("llm_call_log").insert({
            "agent_name": agent_name,
            "task_type": task_type,
            "model": model,
            "provider": pricing.get("provider", "unknown"),
            "input_tokens": input_tok,
            "output_tokens": output_tok,
            "total_tokens": total_tok,
            "estimated_cost": round(cost, 6),
            "duration_ms": duration_ms,
        }).execute()

    except Exception as e:
        logger.warning(f"Failed to log LLM call: {e}")


# ============================================================================
# LLM Thesis Generation
# ============================================================================

def generate_thesis(context: str, mode: str = "spotlight") -> tuple[dict | None, dict]:
    """Call Claude with the Research Agent prompt. Returns (parsed_data, usage_stats)."""
    system_prompt = load_system_prompt() + fetch_economics_block()

    if mode == "synthesis":
        extra_instruction = "\n\nThis is a SYNTHESIS mode request. Connect the topics into a bigger picture thesis. Set mode='synthesis' in your output."
    else:
        extra_instruction = ""

    user_msg = f"""Analyze the following topic data and produce a structured Spotlight thesis.{extra_instruction}

{context}

Respond with valid JSON only, following the output format in your instructions."""

    usage_stats = {"input_tokens": 0, "output_tokens": 0, "model": MODEL, "retries": 0}

    # Proxy client only — direct fallback removed (spec 02 / WS-02)
    llm = proxy_client

    for attempt in range(1 + RETRY_ON_FAILURE):
        try:
            _t0 = time.time()
            response = llm.messages.create(
                model=MODEL,
                max_tokens=MAX_GENERATION_TOKENS,
                system=system_prompt,
                messages=[{"role": "user", "content": user_msg}],
            )
            log_llm_call("research", "generate_thesis", MODEL, response.usage, int((time.time() - _t0) * 1000))

            usage_stats["input_tokens"] = response.usage.input_tokens
            usage_stats["output_tokens"] = response.usage.output_tokens

            raw = response.content[0].text
            logger.info(f"LLM response: {len(raw)} chars, {response.usage.input_tokens}+{response.usage.output_tokens} tokens")

            parsed = parse_thesis_output(raw)
            if parsed:
                return parsed, usage_stats

            logger.warning(f"Output parsing failed on attempt {attempt + 1}")
            usage_stats["retries"] = attempt + 1

        except Exception as e:
            logger.error(f"LLM call failed (attempt {attempt + 1}): {e}")
            usage_stats["retries"] = attempt + 1
            if attempt < RETRY_ON_FAILURE:
                time.sleep(5)

    return None, usage_stats


def validate_llm_output(raw: dict, model_cls: type) -> object:
    """Validate LLM output. On failure, constructs partial model and logs."""
    try:
        return model_cls.model_validate(raw)
    except ValidationError as e:
        logger.warning(f"LLM output validation errors ({model_cls.__name__}): {e}")
        valid_fields = {k: raw[k] for k in model_cls.model_fields if k in raw}
        return model_cls.model_construct(**valid_fields)


def parse_thesis_output(raw_text: str) -> dict | None:
    """Extract JSON from the LLM response and validate via Pydantic."""
    json_match = re.search(r"\{[\s\S]*\}", raw_text)
    if not json_match:
        logger.warning("No JSON object found in response")
        return None

    try:
        data = json.loads(json_match.group())
    except json.JSONDecodeError as e:
        logger.warning(f"Invalid JSON: {e}")
        return None

    validated = validate_llm_output(data, SpotlightOutput)
    result = validated.model_dump()

    # Flag partial output (missing required thesis fields)
    missing = [f for f in REQUIRED_OUTPUT_FIELDS if not result.get(f)]
    if missing:
        logger.warning(f"Missing required fields: {missing}")
        result["_partial"] = True
        result["_missing"] = missing

    return result


# ============================================================================
# Result Storage
# ============================================================================

def store_spotlight(queue_item: dict, thesis_data: dict, usage_stats: dict) -> dict | None:
    """Store the completed thesis in spotlight_history."""
    full_output_parts = []
    for field in ["thesis", "evidence", "counter_argument", "prediction", "builder_implications"]:
        val = thesis_data.get(field, "")
        if val:
            label = field.replace("_", " ").title()
            full_output_parts.append(f"## {label}\n\n{val}")

    full_output = "\n\n".join(full_output_parts)

    sources_used = []
    for url in thesis_data.get("key_sources", []):
        sources_used.append({"url": url})

    record = {
        "research_queue_id": queue_item["id"],
        "topic_id": thesis_data.get("topic_id", queue_item.get("topic_id", "")),
        "topic_name": thesis_data.get("topic_name", queue_item.get("topic_name", "")),
        "issue_number": queue_item.get("issue_number", 0) or 0,
        "mode": thesis_data.get("mode", queue_item.get("mode", "spotlight")),
        "thesis": thesis_data.get("thesis", ""),
        "evidence": thesis_data.get("evidence", ""),
        "counter_argument": thesis_data.get("counter_argument", ""),
        "prediction": thesis_data.get("prediction", ""),
        "builder_implications": thesis_data.get("builder_implications", ""),
        "full_output": full_output,
        "sources_used": sources_used,
    }

    try:
        result = supabase.table("spotlight_history").insert(record).execute()
        spotlight = result.data[0] if result.data else None

        # RETIRED 2026-10-05: predictions feature archived (migration 059; quick 261005-os1)

        logger.info(f"Spotlight stored: {spotlight['id'] if spotlight else 'unknown'}")
        return spotlight
    except Exception as e:
        logger.error(f"Failed to store spotlight: {e}")
        return None


# RETIRED 2026-10-05: predictions feature archived (migration 059; quick 261005-os1)


# ============================================================================
# Main Processing Loop
# ============================================================================

def check_triggers() -> dict | None:
    """Check for trigger files from the Analyst/Processor. Returns trigger data or None."""
    try:
        trigger_files = sorted(TRIGGER_DIR.glob("research-trigger-*.json"))
    except Exception:
        return None

    for trigger_path in trigger_files:
        try:
            trigger_data = json.loads(trigger_path.read_text())
            queue_id = trigger_data.get("research_queue_id")
            if not queue_id:
                logger.warning(f"Trigger file missing queue_id: {trigger_path.name}")
                trigger_path.unlink(missing_ok=True)
                continue

            result = supabase.table("research_queue")\
                .select("*")\
                .eq("id", queue_id)\
                .limit(1)\
                .execute()

            if not result.data:
                logger.warning(f"Queue item {queue_id} not found for trigger {trigger_path.name}")
                trigger_path.unlink(missing_ok=True)
                continue

            item = result.data[0]
            if item.get("status") != "queued":
                logger.info(f"Queue item {queue_id} already {item.get('status')}, removing trigger")
                trigger_path.unlink(missing_ok=True)
                continue

            logger.info(f"Trigger received, starting research: {trigger_data.get('topic_name', 'Unknown')}")
            trigger_path.unlink(missing_ok=True)
            logger.info(f"Trigger file cleaned up: {trigger_path.name}")
            return item

        except Exception as e:
            logger.error(f"Error processing trigger {trigger_path.name}: {e}")
            try:
                trigger_path.unlink(missing_ok=True)
            except Exception:
                pass

    return None


def process_one() -> bool:
    """Process the single highest-priority queued item. Returns True if work was done."""
    triggered = check_triggers()
    item = triggered or poll_queue()
    if not item:
        return False

    queue_id = item["id"]
    topic_name = item.get("topic_name", "Unknown")
    topic_id = item.get("topic_id", "")
    mode = item.get("mode", "spotlight")

    logger.info(f"Processing: '{topic_name}' (mode={mode}, priority={item.get('priority_score')})")
    # Items from poll_queue() are already in_progress (claimed atomically via RPC).
    # Items surfaced by check_triggers() are fetched by ID and need explicit marking.
    if triggered:
        update_queue_status(queue_id, "in_progress")

    start_time = time.time()

    try:
        if mode == "synthesis":
            sources = gather_synthesis_sources(item)
        else:
            sources = gather_sources(topic_id, topic_name, item.get("context_payload"))

        if sources["total_sources"] == 0:
            logger.warning(f"No sources found for '{topic_name}'")

        elapsed = time.time() - start_time
        if elapsed > MAX_EXECUTION_TIME:
            logger.warning(f"Timeout after source gathering ({elapsed:.0f}s)")
            update_queue_status(queue_id, "completed",
                                context_payload={**(item.get("context_payload") or {}), "_warning": "timeout_after_gathering"})
            return True

        # Fetch external web research from the Data Provider agent
        external_data = fetch_external_research(topic_name, depth="deep", max_sources=5)

        context = build_context_window(item, sources)

        # Append external research if available
        if external_data and (external_data.get("sources") or external_data.get("synthesis")):
            context += format_external_research(external_data)
            logger.info(f"Context enriched with external research: +{external_data.get('source_count', 0)} sources")

        logger.info(f"Context window: {len(context)} chars")

        thesis_data, usage_stats = generate_thesis(context, mode)

        elapsed = time.time() - start_time
        logger.info(f"Token usage: {usage_stats['input_tokens']} in + {usage_stats['output_tokens']} out (elapsed: {elapsed:.1f}s)")

        if not thesis_data:
            logger.error(f"Thesis generation failed for '{topic_name}'")
            update_queue_status(queue_id, "failed",
                                context_payload={**(item.get("context_payload") or {}),
                                                 "_error": "thesis_generation_failed",
                                                 "_usage": usage_stats})
            return True

        if thesis_data.get("_partial"):
            logger.warning(f"Partial output stored (missing: {thesis_data.get('_missing')})")

        spotlight = store_spotlight(item, thesis_data, usage_stats)

        if spotlight:
            update_queue_status(queue_id, "completed")
            logger.info(f"Research complete, stored in spotlight_history: {spotlight.get('id', 'unknown')}")
            logger.info(f"Completed: '{topic_name}' in {time.time() - start_time:.1f}s")
        else:
            logger.error(f"Research failed: spotlight storage failed for '{topic_name}'")
            update_queue_status(queue_id, "failed",
                                context_payload={**(item.get("context_payload") or {}),
                                                 "_error": "spotlight_storage_failed"})

    except Exception as e:
        logger.error(f"Unhandled error processing '{topic_name}': {e}", exc_info=True)
        try:
            update_queue_status(queue_id, "failed",
                                context_payload={**(item.get("context_payload") or {}),
                                                 "_error": str(e)})
        except Exception:
            pass

    return True


def run_poll_loop():
    """Main polling loop."""
    logger.info(f"Research Agent starting (poll interval: {POLL_INTERVAL}s)")

    _start_liveness_watchdog()
    while running:
        _beat()
        try:
            did_work = process_one()
            _beat()
            if not did_work:
                logger.debug("No queued items, sleeping...")
        except Exception as e:
            logger.error(f"Poll loop error: {e}", exc_info=True)

        for _ in range(POLL_INTERVAL):
            if not running:
                break
            time.sleep(1)

    logger.info("Research Agent shut down")


def run_once():
    """Process one item and exit."""
    did_work = process_one()
    if not did_work:
        logger.info("No queued items to process")


# ============================================================================
# Entry Point
# ============================================================================

if __name__ == "__main__":
    import argparse

    require_env(['SUPABASE_URL', 'SUPABASE_SERVICE_KEY|SUPABASE_KEY', 'LLM_PROXY_URL', 'AGENT_API_KEY'])

    parser = argparse.ArgumentParser(description="AgentPulse Research Agent")
    parser.add_argument("--mode", choices=["watch", "once"], default="watch",
                        help="'watch' polls continuously, 'once' processes one item and exits")
    args = parser.parse_args()

    init()

    if args.mode == "once":
        run_once()
    else:
        run_poll_loop()
