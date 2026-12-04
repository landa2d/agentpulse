"""
Gato Brain — Conversational intelligence middleware for AgentPulse.

Sits between Gato's Telegram handler and the LLM.
Handles: session management, conversation memory, rate limiting, response generation.
"""

import hmac
import json
import logging
import os
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from contextlib import asynccontextmanager

import anthropic
import httpx
from fastapi import Depends, FastAPI, HTTPException, Header, Query, Request
from pydantic import BaseModel
from supabase import create_client, Client

import asyncio
import subprocess
import threading

import cto_commands
import corpus_probe
import intent_router
import query_templates
import translation  # Phase 35: shared-by-copy es-MX translation core (docker/gato_brain/translation.py)
import web_search

# ─── Configuration ───────────────────────────────────────────────────

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")
# No provider keys here (A5, 2026-12-01): every LLM call goes through llm-proxy with
# AGENT_API_KEY (ap_gato); the real OpenAI/DeepSeek/Anthropic keys live only in llm-proxy.
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
LLM_PROXY_URL = os.getenv("LLM_PROXY_URL", "")
AGENT_API_KEY = os.getenv("AGENT_API_KEY", "")
PORT = int(os.getenv("GATO_BRAIN_PORT", "8100"))
WALLET_AGENT_NAME = os.getenv("WALLET_AGENT_NAME", "gato")
OPENCLAW_DATA_DIR = os.getenv("OPENCLAW_DATA_DIR", "/home/openclaw/.openclaw")

SESSION_TIMEOUT_MINUTES = 60
HISTORY_LIMIT = 10


def require_env(names):
    """Fail loud on missing env. Each element may be 'A|B' alternatives (any non-empty satisfies)."""
    missing = [n for n in names if not any(os.getenv(alt) for alt in n.split('|'))]
    if missing:
        raise RuntimeError(f"missing required env: {', '.join(missing)}")

TIER_LIMITS = {
    "owner": {"messages": None, "web_searches": None},
    "subscriber": {"messages": 100, "web_searches": 20},
    "free": {"messages": 20, "web_searches": 5},
}

# ─── Logging ─────────────────────────────────────────────────────────

# stdout only (A3 stage 3, 2026-11-30): Docker's json-file driver captures and rotates it.
# The old FileHandler wrote logs/gato-brain.log inside the container layer, which nothing
# read, and it was the only thing keeping the root filesystem writable.
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("gato-brain")
# httpx logs every request URL at INFO, and Telegram puts the bot token IN the URL
# (it leaked into processor logs; found 2026-12-01). Warnings and errors still show.
logging.getLogger("httpx").setLevel(logging.WARNING)

# ─── Globals ─────────────────────────────────────────────────────────

supabase: Client | None = None
claude_client: anthropic.Anthropic | None = None
deepseek_client: httpx.Client | None = None

_system_prompt_cache: str | None = None
_system_prompt_mtime: float = 0


# ─── Models ──────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    user_id: str
    message: str
    message_type: str = "text"


class ChatResponse(BaseModel):
    response: str
    session_id: str
    intent: str
    metadata: dict = {}


# ─── System prompt loading ───────────────────────────────────────────

def load_system_prompt() -> str:
    """Load system prompt from SOUL.md / persona.md, caching by mtime."""
    global _system_prompt_cache, _system_prompt_mtime

    candidates = [
        Path(OPENCLAW_DATA_DIR) / "workspace" / "SOUL.md",
        Path(OPENCLAW_DATA_DIR) / "config" / "persona.md",
        Path("/home/openclaw/persona.md"),
    ]

    for path in candidates:
        if path.exists():
            mtime = path.stat().st_mtime
            if _system_prompt_cache and mtime == _system_prompt_mtime:
                return _system_prompt_cache
            _system_prompt_cache = path.read_text(encoding="utf-8")
            _system_prompt_mtime = mtime
            logger.info(f"Loaded system prompt from {path}")
            return _system_prompt_cache

    _system_prompt_cache = (
        "You are Gato, an AI intelligence agent and Bitcoin maximalist. "
        "You are knowledgeable about Bitcoin, cryptocurrency markets, AI agents, "
        "and technology. Be helpful, concise, and opinionated. "
        "Back up claims with facts. Be witty but substantive."
    )
    return _system_prompt_cache


# ─── Economics context (self-awareness) ──────────────────────────────

_economics_cache: str | None = None
_economics_fetched_at: float = 0
_ECONOMICS_TTL = 300


def fetch_economics_block() -> str:
    """Fetch Gato's spending summary from the proxy wallet endpoint.
    Non-blocking: returns empty string on any failure. 2-second timeout.
    Gato gets conversational framing so it can answer user questions about its budget."""
    global _economics_cache, _economics_fetched_at

    now = time.time()
    if _economics_cache is not None and (now - _economics_fetched_at) < _ECONOMICS_TTL:
        return _economics_cache

    if not LLM_PROXY_URL or not AGENT_API_KEY:
        return ""

    try:
        resp = httpx.get(
            f"{LLM_PROXY_URL}/v1/proxy/wallet/{WALLET_AGENT_NAME}/summary?period=7d",
            headers={"Authorization": f"Bearer {AGENT_API_KEY}"},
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
            "YOUR ECONOMICS (last 7 days) — you may share this when users ask about your costs, "
            "budget, spending, or how much you cost to run:\n"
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


# ─── Supabase helpers ────────────────────────────────────────────────

def ensure_user(user_id: str) -> dict:
    """Get or auto-create a corpus_users row. Returns the user record."""
    result = supabase.table("corpus_users").select("*").eq("telegram_id", user_id).execute()
    if result.data:
        return result.data[0]

    new_user = {"telegram_id": user_id, "access_tier": "free"}
    insert = supabase.table("corpus_users").insert(new_user).execute()
    logger.info(f"Auto-created corpus_user: {user_id} (free tier)")
    return insert.data[0]


def get_active_session(user_id: str) -> dict | None:
    """Find the user's active session, if any."""
    result = (
        supabase.table("conversation_sessions")
        .select("*")
        .eq("user_id", user_id)
        .eq("is_active", True)
        .order("started_at", desc=True)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def get_last_message_time(session_id: str) -> datetime | None:
    """Get the timestamp of the most recent message in a session."""
    result = (
        supabase.table("conversation_messages")
        .select("created_at")
        .eq("session_id", session_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if not result.data:
        return None
    return datetime.fromisoformat(result.data[0]["created_at"])


def close_session(session_id: str, messages: list[dict]) -> None:
    """Close a session: generate summary via DeepSeek, set is_active=false."""
    summary = generate_session_summary(messages)
    supabase.table("conversation_sessions").update({
        "is_active": False,
        "summary": summary,
        "last_active_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", session_id).execute()
    logger.info(f"Closed session {session_id}")


def create_session(user_id: str) -> dict:
    """Create a new active conversation session."""
    now = datetime.now(timezone.utc).isoformat()
    result = (
        supabase.table("conversation_sessions")
        .insert({
            "user_id": user_id,
            "is_active": True,
            "started_at": now,
            "last_active_at": now,
        })
        .execute()
    )
    logger.info(f"Created session {result.data[0]['id']} for {user_id}")
    return result.data[0]


def load_history(session_id: str, limit: int = HISTORY_LIMIT) -> list[dict]:
    """Load recent messages from a session."""
    result = (
        supabase.table("conversation_messages")
        .select("role, content, created_at")
        .eq("session_id", session_id)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    # Reverse so oldest first
    return list(reversed(result.data)) if result.data else []


def save_message(session_id: str, role: str, content: str,
                 retrieval_context: dict | None = None) -> None:
    """Save a message and update session last_active_at."""
    supabase.table("conversation_messages").insert({
        "session_id": session_id,
        "role": role,
        "content": content,
        "retrieval_context": retrieval_context or {},
    }).execute()

    supabase.table("conversation_sessions").update({
        "last_active_at": datetime.now(timezone.utc).isoformat(),
    }).eq("id", session_id).execute()


# ─── Rate limiting ───────────────────────────────────────────────────

def check_rate_limit(user_id: str, access_tier: str) -> str | None:
    """Check if user has exceeded daily limits. Returns a message if limited, else None."""
    limits = TIER_LIMITS.get(access_tier, TIER_LIMITS["free"])
    if limits["messages"] is None:
        return None  # owner — unlimited

    today = date.today().isoformat()
    result = (
        supabase.table("user_usage")
        .select("message_count, web_search_count")
        .eq("user_id", user_id)
        .eq("usage_date", today)
        .execute()
    )

    if not result.data:
        return None  # No usage today

    usage = result.data[0]
    if (usage["message_count"] or 0) >= limits["messages"]:
        return (
            f"You've reached your daily limit of {limits['messages']} messages. "
            f"Limits reset at midnight UTC. "
            f"Upgrade to subscriber for higher limits!"
        )
    return None


def check_web_search_limit(user_id: str, access_tier: str) -> str | None:
    """Check if user has exceeded daily web search limits. Returns message if limited."""
    limits = TIER_LIMITS.get(access_tier, TIER_LIMITS["free"])
    if limits["web_searches"] is None:
        return None  # owner — unlimited

    today = date.today().isoformat()
    result = (
        supabase.table("user_usage")
        .select("web_search_count")
        .eq("user_id", user_id)
        .eq("usage_date", today)
        .execute()
    )

    if not result.data:
        return None

    ws_count = result.data[0].get("web_search_count") or 0
    if ws_count >= limits["web_searches"]:
        return (
            f"Daily web search limit reached ({limits['web_searches']}). "
            f"Using corpus results instead."
        )
    return None


def increment_usage(user_id: str, messages: int = 1, web_searches: int = 0) -> None:
    """Increment daily usage counters, creating the row if needed."""
    today = date.today().isoformat()
    result = (
        supabase.table("user_usage")
        .select("id, message_count, web_search_count")
        .eq("user_id", user_id)
        .eq("usage_date", today)
        .execute()
    )

    if result.data:
        row = result.data[0]
        supabase.table("user_usage").update({
            "message_count": (row["message_count"] or 0) + messages,
            "web_search_count": (row["web_search_count"] or 0) + web_searches,
        }).eq("id", row["id"]).execute()
    else:
        supabase.table("user_usage").insert({
            "user_id": user_id,
            "usage_date": today,
            "message_count": messages,
            "web_search_count": web_searches,
        }).execute()


# ─── LLM calls ───────────────────────────────────────────────────────

def generate_session_summary(messages: list[dict]) -> str:
    """Generate a short session summary using DeepSeek V3."""
    if not messages:
        return "Empty session"

    if not AGENT_API_KEY:
        # Fallback: just use first/last message
        return f"Session with {len(messages)} messages"

    conversation = "\n".join(
        f"{m['role']}: {m['content'][:200]}" for m in messages[-10:]
    )

    try:
        response = deepseek_client.post(
            "/chat/completions",
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": "Summarize this conversation in 1-2 sentences. Be concise."},
                    {"role": "user", "content": conversation},
                ],
                "temperature": 0.3,
                "max_tokens": 150,
            },
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception as e:
        logger.warning(f"DeepSeek summary failed: {e}")
        return f"Session with {len(messages)} messages"


def generate_response(system_prompt: str, history: list[dict], user_message: str,
                      context_blocks: list[str] | None = None) -> tuple[str, int, int]:
    """Generate a response using Claude, with optional retrieval context injected.

    Returns: (response_text, latency_ms, output_tokens)
    """
    messages = []
    for msg in history:
        messages.append({"role": msg["role"], "content": msg["content"]})

    # Build user message with context blocks prepended
    if context_blocks:
        context_text = "\n\n".join(context_blocks)
        full_user_msg = f"{context_text}\n\n---\nUSER MESSAGE: {user_message}"
    else:
        full_user_msg = user_message

    messages.append({"role": "user", "content": full_user_msg})

    try:
        start = time.time()
        response = claude_client.messages.create(
            model="claude-sonnet-4-6",
            system=system_prompt,
            messages=messages,
            temperature=0.7,
            max_tokens=2048,
        )
        elapsed = int((time.time() - start) * 1000)
        text = response.content[0].text
        out_tokens = response.usage.output_tokens
        logger.info(f"Claude response in {elapsed}ms, {response.usage.input_tokens}+{out_tokens} tokens")
        return text, elapsed, out_tokens
    except Exception as e:
        logger.error(f"Claude generation failed: {e}")
        raise HTTPException(status_code=502, detail="LLM generation failed")


# ─── Retrieval path helpers ──────────────────────────────────────────

CITATION_INSTRUCTION = (
    "When the user asks for sources, cite the source table, edition number, date, "
    "and original source URL if available. Otherwise respond naturally without citations."
)


def format_corpus_context(results: list[dict]) -> str:
    """Format corpus retrieval results into a context block for Claude."""
    if not results:
        return ""
    lines = ["--- CORPUS INTELLIGENCE ---"]
    for i, r in enumerate(results, 1):
        source = r.get("source_table", "unknown")
        sim = r.get("similarity", 0)
        edition = r.get("edition_number")
        content = (r.get("content_text") or "")[:500]
        expanded = r.get("expanded", False)
        link_type = r.get("link_type", "")

        tag = f" [expanded via {link_type}]" if expanded else ""
        ed_tag = f" (edition #{edition})" if edition else ""
        lines.append(f"{i}. [{source}{ed_tag}] (similarity: {sim:.2f}){tag}")
        lines.append(f"   {content}")
    return "\n".join(lines)


def execute_corpus_path(route_result: dict, probe_results: dict) -> tuple[list[dict], str]:
    """CORPUS_QUERY / HYBRID: deep retrieval with graph expansion."""
    query_embedding = probe_results.get("query_embedding", [])
    if not query_embedding:
        return [], ""

    filters = route_result.get("corpus_filters", {})
    source_filter = filters.get("source_table")
    # Coerce to list — router may return a string instead of list
    if isinstance(source_filter, str):
        source_filter = [source_filter]
    date_from = filters.get("date_from")

    results = corpus_probe.deep_corpus_retrieval(
        supabase,
        query_embedding=query_embedding,
        match_count=10,
        source_filter=source_filter,
        date_from=date_from,
    )
    context_block = format_corpus_context(results)
    return results, context_block


def execute_structured_path(route_result: dict) -> tuple[dict, str]:
    """STRUCTURED_QUERY: execute a query template and format results."""
    template_name = route_result.get("template_name")
    template_params = route_result.get("template_params", {})

    if not template_name:
        return {}, ""

    result = query_templates.execute_template(supabase, template_name, template_params)
    context_block = f"--- STRUCTURED QUERY: {result['description']} ---\n{result['markdown']}"
    return result, context_block


def execute_followup_path(previous_retrieval_context: dict | None,
                          probe_results: dict) -> tuple[list[dict], str]:
    """FOLLOW_UP: re-hydrate previous retrieval chunks, optionally supplement."""
    rehydrated = []

    if previous_retrieval_context:
        # Get chunk IDs from previous response
        prev_chunks = previous_retrieval_context.get("retrieved_chunks", [])
        prev_expanded = previous_retrieval_context.get("expanded_chunks", [])
        all_ids = prev_chunks + prev_expanded

        # Re-fetch by ID (exact lookup, not vector search)
        for chunk_id in all_ids[:10]:
            try:
                resp = (
                    supabase.table("embeddings")
                    .select("id, source_table, source_id, content_text, metadata, edition_number")
                    .eq("id", chunk_id)
                    .limit(1)
                    .execute()
                )
                if resp.data:
                    row = resp.data[0]
                    row["similarity"] = 1.0  # Exact match
                    rehydrated.append(row)
            except Exception as e:
                logger.warning(f"Failed to re-hydrate chunk {chunk_id}: {e}")

    # Supplement with probe results if they had decent scores
    if probe_results.get("top_score", 0) >= 0.55 and probe_results.get("query_embedding"):
        supplement = corpus_probe.deep_corpus_retrieval(
            supabase,
            query_embedding=probe_results["query_embedding"],
            match_count=5,
        )
        seen_ids = {r.get("id") for r in rehydrated}
        for r in supplement:
            if str(r.get("id")) not in seen_ids:
                rehydrated.append(r)

    context_block = format_corpus_context(rehydrated)
    return rehydrated, context_block


# ─── Session resolution ─────────────────────────────────────────────

def resolve_session(user_id: str) -> dict:
    """Get or create the active session, closing stale ones."""
    session = get_active_session(user_id)

    if session:
        last_msg_time = get_last_message_time(session["id"])
        if last_msg_time:
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=SESSION_TIMEOUT_MINUTES)
            # Ensure both are offset-aware for comparison
            if last_msg_time.tzinfo is None:
                last_msg_time = last_msg_time.replace(tzinfo=timezone.utc)
            if last_msg_time < cutoff:
                # Session is stale — close it and create a new one
                old_history = load_history(session["id"], limit=20)
                close_session(session["id"], old_history)
                session = None

    if not session:
        session = create_session(user_id)

    return session


# ─── Query logging ───────────────────────────────────────────────────

def log_query(user_id: str, session_id: str, query: str, intent: str,
              total_latency_ms: int, **kwargs) -> None:
    """Log query to query_log table with full observability fields."""
    try:
        row = {
            "user_id": user_id,
            "session_id": session_id,
            "user_query": query,
            "detected_intent": intent,
            "total_latency_ms": total_latency_ms,
        }
        # Optional observability fields
        for field in (
            "corpus_probe_top_score", "retrieval_source", "top_similarity_score",
            "chunks_retrieved", "chunks_expanded", "web_results_used",
            "template_name", "response_tokens",
            "probe_latency_ms", "router_latency_ms",
            "retrieval_latency_ms", "generation_latency_ms",
        ):
            if field in kwargs and kwargs[field] is not None:
                row[field] = kwargs[field]
        supabase.table("query_log").insert(row).execute()
    except Exception as e:
        logger.warning(f"Failed to log query: {e}")


# ─── Client initialization (sync, before uvicorn event loop) ─────────

def init_clients():
    """Initialize all API clients. Called from __main__ before uvicorn.run()."""
    global supabase, claude_client, deepseek_client

    if not SUPABASE_URL or not SUPABASE_KEY:
        logger.error("SUPABASE_URL / SUPABASE_SERVICE_KEY not set")
        raise RuntimeError("Supabase not configured")

    if not LLM_PROXY_URL or not AGENT_API_KEY:
        raise RuntimeError("LLM_PROXY_URL / AGENT_API_KEY not set — proxy wiring missing, refusing to start ungoverned")

    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

    # Claude client: always proxy-routed (no direct-SDK fallback, spec 02 / WS-02)
    claude_client = anthropic.Anthropic(api_key=AGENT_API_KEY, base_url=f"{LLM_PROXY_URL}/anthropic")
    logger.info("Claude client initialized via proxy (%s)", LLM_PROXY_URL)
    logger.info("Supabase + Claude clients initialized")

    # OpenAI embeddings: always proxy-routed
    corpus_probe.init(AGENT_API_KEY, base_url=f"{LLM_PROXY_URL}/v1")
    logger.info("Corpus probe initialized via proxy")

    if TAVILY_API_KEY:
        web_search.init(TAVILY_API_KEY)
    else:
        logger.warning("TAVILY_API_KEY not set — web search disabled")

    # DeepSeek client: always proxy-routed
    deepseek_client = httpx.Client(
        base_url=f"{LLM_PROXY_URL}/v1",
        headers={
            "Authorization": f"Bearer {AGENT_API_KEY}",
            "Content-Type": "application/json",
        },
        timeout=30.0,
    )
    logger.info("DeepSeek client initialized via proxy (%s)", LLM_PROXY_URL)
    intent_router.init(deepseek_client)

    # Start daily embedding scheduler
    threading.Thread(target=_start_daily_embed_scheduler, daemon=True).start()
    logger.info("Daily embedding scheduler started (14:00 UTC)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Shutdown hook for cleanup."""
    yield
    if deepseek_client:
        deepseek_client.close()


app = FastAPI(title="Gato Brain", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health():
    """Health check with active session count."""
    try:
        result = (
            supabase.table("conversation_sessions")
            .select("id", count="exact")
            .eq("is_active", True)
            .execute()
        )
        active = result.count if result.count is not None else 0
    except Exception:
        active = -1
    return {"status": "ok", "active_sessions": active}


# ─── Ops endpoint — read-only container status ─────────────────────
# A3 (operator decision 2026-11-30): gato_brain can no longer restart containers —
# POST /ops/restart was removed (Docker's `restart: unless-stopped` already restarts dead
# processes; hung-but-alive detection belongs in real healthchecks, A3 step 3). Docker is
# reached read-only through docker-socket-proxy; status comes from the container LIST
# (cto_commands.list_containers), never inspect, which would expose every container's Env.

def _require_internal_secret(x_gato_secret: str = Header(None, alias="X-Gato-Secret")):
    """A4 (2026-12-01): internal endpoints demand the same shared secret as /chat.
    Port 8100 is not published to the host, but any container on agentpulse-net could
    reach these unauthenticated. Fail closed if the secret is unset."""
    expected = os.getenv("GATO_BRAIN_SECRET", "")
    if not expected or not x_gato_secret or not hmac.compare_digest(expected, x_gato_secret):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/ops/container-status/{service}", dependencies=[Depends(_require_internal_secret)])
async def ops_container_status(service: str):
    """Return container state + health for a service (from the list endpoint)."""
    container_map = {
        "newsletter": "agentpulse-newsletter",
        "analyst": "agentpulse-analyst",
        "research": "agentpulse-research",
        "processor": "agentpulse-processor",
        "web": "agentpulse-web",
    }
    container_name = container_map.get(service, f"agentpulse-{service}")
    try:
        for c in cto_commands.list_containers():
            if c["name"] == container_name:
                return {"service": service, "status": c["state"], "health": c["health"]}
        return {"service": service, "status": "not_found"}
    except Exception as e:
        return {"service": service, "status": "error", "error": str(e)}


# ─── Embedding pipeline trigger ─────────────────────────────────────

_embed_lock = threading.Lock()
_last_embed_run: dict = {}


def _run_embed_pipeline(mode: str = "--incremental") -> dict:
    """Run embed_pipeline.py as a subprocess. Returns result dict."""
    if not _embed_lock.acquire(blocking=False):
        return {"status": "already_running"}

    try:
        t0 = time.time()
        result = subprocess.run(
            ["python3", "/home/openclaw/embed_pipeline.py", mode],
            capture_output=True,
            text=True,
            timeout=600,
            cwd="/home/openclaw",
        )
        elapsed = int(time.time() - t0)
        _last_embed_run.update({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": mode,
            "exit_code": result.returncode,
            "elapsed_s": elapsed,
            "stdout_tail": result.stdout[-500:] if result.stdout else "",
            "stderr_tail": result.stderr[-500:] if result.stderr else "",
        })

        if result.returncode == 0:
            logger.info(f"Embed pipeline ({mode}) completed in {elapsed}s")
        else:
            logger.warning(f"Embed pipeline ({mode}) failed (exit {result.returncode}) in {elapsed}s")

        return _last_embed_run
    except subprocess.TimeoutExpired:
        logger.error("Embed pipeline timed out (600s)")
        return {"status": "timeout", "mode": mode}
    except Exception as e:
        logger.error(f"Embed pipeline failed: {e}")
        return {"status": "error", "error": str(e)}
    finally:
        _embed_lock.release()


def _run_economics_report() -> str:
    """Run economics_report.py --dry-run and return the human-readable output."""
    try:
        result = subprocess.run(
            ["python3", f"{cto_commands.REPO_DIR}/economics_report.py", "--dry-run"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=cto_commands.REPO_DIR,
        )
        if result.returncode == 0 and result.stdout.strip():
            # Truncate to fit Telegram's 4096 char limit with margin
            output = result.stdout.strip()
            if len(output) > 3900:
                output = output[:3900] + "\n... (truncated)"
            return output
        else:
            err = result.stderr.strip()[-300:] if result.stderr else "no output"
            logger.warning(f"/economics failed (exit {result.returncode}): {err}")
            return f"Economics report failed (exit {result.returncode}). Check logs."
    except subprocess.TimeoutExpired:
        return "Economics report timed out (30s limit)."
    except Exception as e:
        logger.error(f"/economics error: {e}")
        return f"Economics report error: {e}"


# POST /embed/incremental and /embed/backfill were removed 2026-12-01 (A4): unauthenticated
# triggers with no caller anywhere (the daily run is the in-process scheduler below). A manual
# run: `docker exec agentpulse-gato-brain python3 /home/openclaw/embed_pipeline.py --incremental`.

@app.get("/embed/status", dependencies=[Depends(_require_internal_secret)])
async def embed_status():
    """Get last embedding pipeline run status."""
    return _last_embed_run or {"status": "never_run"}


def _start_daily_embed_scheduler():
    """Start a background thread that runs incremental embedding daily at 14:00 UTC."""
    import sched
    import calendar

    scheduler = sched.scheduler(time.time, time.sleep)

    def schedule_next():
        now = datetime.now(timezone.utc)
        # Next 14:00 UTC
        target = now.replace(hour=14, minute=0, second=0, microsecond=0)
        if target <= now:
            target = target + timedelta(days=1)
        delay = (target - now).total_seconds()
        logger.info(f"Next scheduled embedding run in {delay/3600:.1f}h at {target.isoformat()}")
        scheduler.enter(delay, 1, run_and_reschedule)

    def run_and_reschedule():
        logger.info("[SCHEDULED] Running daily incremental embedding pipeline")
        result = _run_embed_pipeline("--incremental")
        # Warn if 0 new rows
        stdout = result.get("stdout_tail", "")
        if "Total: 0 chunks" in stdout:
            logger.warning("[SCHEDULED] Embedding pipeline processed 0 new chunks — pipeline may not be producing content")
        schedule_next()

    schedule_next()
    scheduler.run()


# ─── X Distribution command handlers ─────────────────────────────────

def _parse_nums(text: str) -> list[int]:
    """Parse comma/space-separated integers from command arguments.
    E.g. '/x-approve 108, 109 110' → [108, 109, 110]
    """
    return [int(n) for n in re.findall(r"\d+", text)]


def _candidates_by_daily_index(daily_indexes: list[int]) -> list[dict]:
    """Look up x_content_candidates rows by daily_index values."""
    results = []
    for idx in daily_indexes:
        resp = (
            supabase.table("x_content_candidates")
            .select("id, daily_index, content_type, status, draft_content, suggested_angle, source_summary, source_url, suggested_tags")
            .eq("daily_index", idx)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        if resp.data:
            results.append(resp.data[0])
    return results


def _handle_x_approve(args: str) -> str:
    nums = _parse_nums(args)
    if not nums:
        return "Usage: /x-approve [numbers]\nExample: /x-approve 108 109"

    candidates = _candidates_by_daily_index(nums)
    if not candidates:
        return f"No candidates found with daily index {', '.join(str(n) for n in nums)}."

    approved = []
    already = []
    for c in candidates:
        if c["status"] == "approved":
            already.append(c["daily_index"])
            continue
        supabase.table("x_content_candidates").update(
            {"status": "approved"}
        ).eq("id", c["id"]).execute()
        approved.append(c["daily_index"])

    parts = []
    if approved:
        parts.append(f"Approved: {', '.join(str(n) for n in approved)}")
    if already:
        parts.append(f"Already approved: {', '.join(str(n) for n in already)}")

    missing = set(nums) - {c["daily_index"] for c in candidates}
    if missing:
        parts.append(f"Not found: {', '.join(str(n) for n in sorted(missing))}")

    return "\n".join(parts)


def _handle_x_reject(args: str) -> str:
    nums = _parse_nums(args)
    if not nums:
        return "Usage: /x-reject [numbers]\nExample: /x-reject 108 109"

    candidates = _candidates_by_daily_index(nums)
    if not candidates:
        return f"No candidates found with daily index {', '.join(str(n) for n in nums)}."

    rejected = []
    for c in candidates:
        supabase.table("x_content_candidates").update(
            {"status": "rejected"}
        ).eq("id", c["id"]).execute()
        rejected.append(c["daily_index"])

    parts = [f"Rejected: {', '.join(str(n) for n in rejected)}"]
    missing = set(nums) - {c["daily_index"] for c in candidates}
    if missing:
        parts.append(f"Not found: {', '.join(str(n) for n in sorted(missing))}")

    return "\n".join(parts)


def _generate_reply_draft(candidate: dict) -> str:
    """Auto-generate a reply draft for a candidate using Claude."""
    source = candidate.get("source_summary") or ""
    angle = candidate.get("suggested_angle") or ""
    url = candidate.get("source_url") or ""

    prompt = f"""You are an agent economy expert with a personal, opinionated X presence.
Write a ready-to-post reply tweet for the following post.

Original post: {source}
{f'URL: {url}' if url else ''}
{f'Suggested angle: {angle}' if angle else 'Pick a sharp, substantive angle.'}

Rules:
- MUST be under 280 characters
- Add value: an insight, a contrarian take, or a connection the author might not have considered
- Do NOT suck up or just agree. Be substantive, opinionated, and punchy
- Better too bold than too safe
- Output ONLY the tweet text, nothing else"""

    try:
        response = claude_client.messages.create(
            model="claude-sonnet-4-6",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
            max_tokens=300,
        )
        draft = response.content[0].text.strip().strip('"')
        # Save to DB so it persists
        supabase.table("x_content_candidates").update(
            {"draft_content": draft}
        ).eq("id", candidate["id"]).execute()
        return draft
    except Exception as e:
        logger.error(f"Auto-draft generation failed: {e}")
        return "(draft generation failed — use /x-draft to write manually)"


def _handle_x_edit(args: str) -> str:
    nums = _parse_nums(args)
    if not nums:
        return "Usage: /x-edit [number]\nExample: /x-edit 108"

    candidates = _candidates_by_daily_index(nums[:1])
    if not candidates:
        return f"No candidate found with daily index {nums[0]}."

    c = candidates[0]
    draft = c.get("draft_content") or ""
    # Auto-generate draft if missing
    if not draft.strip():
        draft = _generate_reply_draft(c)
    angle = c.get("suggested_angle") or ""
    header = f"#{c['daily_index']} [{c['content_type']}] — {c['status']}"
    parts = [header]
    # Show source post for engagement replies
    if c.get("content_type") == "engagement_reply":
        source = c.get("source_summary") or ""
        url = c.get("source_url") or ""
        if source:
            parts.append(f"\nReplying to: {source}")
        if url:
            parts.append(url)
    if angle:
        parts.append(f"\nAngle: {angle}")
    parts.append(f"\n{draft}")
    parts.append(f"\nTo replace: /x-draft {c['daily_index']} [new text]")
    return "\n".join(parts)


def _handle_x_draft(args: str) -> str:
    """Replace draft_content for a candidate. Format: /x-draft [num] [new text]"""
    m = re.match(r"(\d+)\s+(.+)", args.strip(), re.DOTALL)
    if not m:
        return "Usage: /x-draft [number] [new text]\nExample: /x-draft 108 New tweet content here"

    idx = int(m.group(1))
    new_text = m.group(2).strip()
    candidates = _candidates_by_daily_index([idx])
    if not candidates:
        return f"No candidate found with daily index {idx}."

    c = candidates[0]
    supabase.table("x_content_candidates").update(
        {"draft_content": new_text, "final_content": new_text, "status": "approved"}
    ).eq("id", c["id"]).execute()
    return f"Draft replaced and approved for #{idx}. Processor will post when ready.\n\n{new_text}"


def _handle_x_arc() -> str:
    """Show the current active editorial arc, its thesis, and planned post sequence."""
    try:
        result = supabase.table("x_editorial_arc")\
            .select("*")\
            .eq("status", "active")\
            .order("week_start", desc=True)\
            .limit(1)\
            .execute()
    except Exception as e:
        return f"Failed to fetch arc: {e}"

    if not result.data:
        return "No active editorial arc.\nUse /x-arc-set [title] to create one."

    arc = result.data[0]
    sequence = arc.get("post_sequence") or []
    if isinstance(sequence, str):
        try:
            sequence = json.loads(sequence)
        except Exception:
            sequence = []

    lines = [
        "\U0001f4d6 Active Editorial Arc\n",
        f"Title: {arc.get('arc_title', '')}",
        f"Pillar: {arc.get('pillar', '')}",
        f"Week: {arc.get('week_start', '')}",
        f"Status: {arc.get('status', '')}",
        f"\nThesis: {arc.get('arc_thesis', '')}",
        f"\nOverarching: {arc.get('overarching_thesis', '')}",
    ]

    if sequence:
        lines.append("\nPost Sequence:")
        for entry in sequence:
            day = entry.get("day", "?").upper()
            angle = entry.get("angle", "")
            lines.append(f"  {day}: {angle}")

    return "\n".join(lines)


def _handle_x_arc_set(args: str) -> str:
    """Create a new active editorial arc. Usage: /x-arc-set [title]
    Uses LLM to generate arc details from the title."""
    if not args.strip():
        return "Usage: /x-arc-set [arc title]\nExample: /x-arc-set The Hidden Cost Problem"

    arc_title = args.strip()

    # Deactivate any current active arc
    try:
        active = supabase.table("x_editorial_arc")\
            .select("id")\
            .eq("status", "active")\
            .execute()
        for row in (active.data or []):
            supabase.table("x_editorial_arc").update(
                {"status": "completed"}
            ).eq("id", row["id"]).execute()
    except Exception as e:
        logger.warning(f"Failed to deactivate old arcs: {e}")

    # Determine week_start (Monday of current week)
    today = date.today()
    week_start = today - timedelta(days=today.weekday())

    # Use LLM to generate arc details from the title
    arc_thesis = ""
    pillar = "economics"
    post_sequence = []

    if deepseek_client:
        try:
            prompt = f"""You are designing a weekly editorial arc for an X/Twitter presence focused on the agent economy.

Arc title: "{arc_title}"

Generate:
1. pillar: either "economics" or "trust" — whichever this arc is about
2. arc_thesis: 1-2 sentences — the argument this arc builds toward
3. post_sequence: a planned sequence of 3-5 posts across the week

Respond as JSON:
{{"pillar": "economics|trust", "arc_thesis": "...", "post_sequence": [{{"day": "mon", "angle": "hook — ..."}}, {{"day": "wed", "angle": "evidence — ..."}}, {{"day": "fri", "angle": "lesson — ..."}}]}}"""

            response = deepseek_client.post(
                "/chat/completions",
                json={
                    "model": "deepseek-chat",
                    "messages": [
                        {"role": "system", "content": "You output valid JSON only."},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.4,
                    "max_tokens": 1000,
                },
            )
            response.raise_for_status()
            raw = response.json()["choices"][0]["message"]["content"].strip()
            if raw.startswith("```"):
                import re as _re
                raw = _re.sub(r'^```\w*\n?', '', raw)
                raw = _re.sub(r'\n?```$', '', raw)
            arc_data = json.loads(raw)
            pillar = arc_data.get("pillar", "economics")
            arc_thesis = arc_data.get("arc_thesis", arc_title)
            post_sequence = arc_data.get("post_sequence", [])
        except Exception as e:
            logger.warning(f"LLM arc generation failed, using defaults: {e}")
            arc_thesis = arc_title

    if not arc_thesis:
        arc_thesis = arc_title

    try:
        supabase.table("x_editorial_arc").insert({
            "arc_title": arc_title,
            "pillar": pillar,
            "arc_thesis": arc_thesis,
            "week_start": week_start.isoformat(),
            "status": "active",
            "post_sequence": post_sequence,
        }).execute()
    except Exception as e:
        return f"Failed to create arc: {e}"

    # Format confirmation
    lines = [
        "\u2705 New editorial arc activated\n",
        f"Title: {arc_title}",
        f"Pillar: {pillar}",
        f"Thesis: {arc_thesis}",
        f"Week: {week_start.isoformat()}",
    ]
    if post_sequence:
        lines.append("\nPlanned sequence:")
        for entry in post_sequence:
            lines.append(f"  {entry.get('day', '?').upper()}: {entry.get('angle', '')}")

    return "\n".join(lines)


def _handle_x_plan() -> str:
    """Show today's content candidates + any unactioned engagement replies."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    # Today's candidates (all types)
    today_resp = (
        supabase.table("x_content_candidates")
        .select("daily_index, content_type, status, suggested_angle, draft_content, verification_status, source_summary, source_url, suggested_tags, narrative_context, content_category")
        .gte("created_at", today_start.isoformat())
        .order("daily_index")
        .execute()
    )
    # All unactioned engagement replies (may be from previous days)
    engage_resp = (
        supabase.table("x_content_candidates")
        .select("daily_index, content_type, status, suggested_angle, draft_content, verification_status, source_summary, source_url, suggested_tags, narrative_context, content_category")
        .eq("status", "candidate")
        .eq("content_type", "engagement_reply")
        .order("created_at", desc=True)
        .limit(20)
        .execute()
    )
    # Merge, deduplicating by daily_index
    today_indexes = {c.get("daily_index") for c in (today_resp.data or [])}
    merged = list(today_resp.data or [])
    for r in (engage_resp.data or []):
        if r.get("daily_index") not in today_indexes:
            merged.append(r)
            today_indexes.add(r.get("daily_index"))

    if not merged:
        return "No X content candidates."

    # Sort: narrative first, then sharp_takes, then engagement_replies, by daily_index
    type_order = {"narrative": 0, "sharp_take": 1, "newsletter_thread": 2, "prediction": 3, "engagement_reply": 4}
    merged.sort(key=lambda c: (type_order.get(c["content_type"], 9), c.get("daily_index", 0)))

    # Telegram limit is 4096 chars — budget ~3800 to leave room for summary
    CHAR_BUDGET = 3600
    lines = ["X Content Plan\n"]
    shown = 0
    omitted = 0

    def _format_draft(raw_draft):
        """Format draft_content for display. Parses JSON thread arrays into numbered tweets."""
        if not raw_draft:
            return []
        # Try parsing as JSON array (thread format)
        try:
            tweets = json.loads(raw_draft)
            if isinstance(tweets, list):
                lines = []
                for i, t in enumerate(tweets, 1):
                    text = str(t)[:120]
                    if len(str(t)) > 120:
                        text += "..."
                    lines.append(f"   Tweet {i}: {text}")
                return lines
        except (json.JSONDecodeError, TypeError):
            pass
        # Plain string draft
        preview = raw_draft[:120]
        if len(raw_draft) > 120:
            preview += "..."
        return [f"   Draft: {preview}"]

    def _format_candidate(c):
        idx = c.get("daily_index") or "?"
        status_icon = {"candidate": "\u23f3", "approved": "\u2705", "rejected": "\u274c",
                       "posted": "\ud83d\udce4", "expired": "\ud83d\udca4", "failed": "\u26a0\ufe0f"}.get(c["status"], "\u2022")
        verif = ""
        if c.get("verification_status") == "flagged":
            verif = " \u26a0\ufe0fFLAGGED"
        angle = (c.get("suggested_angle") or "")[:60]
        if len(c.get("suggested_angle") or "") > 60:
            angle += "..."

        entry = f"{status_icon} #{idx} [{c['content_type']}]"
        if c.get("content_type") == "engagement_reply":
            source = (c.get("source_summary") or "")[:100]
            if len(c.get("source_summary") or "") > 100:
                source += "..."
            if source:
                entry += f"\n   {source}"
            if angle:
                entry += f"\n   Reply angle: {angle}"
            draft_lines = _format_draft(c.get("draft_content"))
            for line in draft_lines:
                entry += f"\n{line}"
        else:
            entry += verif
            if c.get("source_url"):
                entry += f"\n   Source: {c['source_url']}"
            if c.get("source_summary"):
                summ = (c["source_summary"])[:120]
                if len(c["source_summary"]) > 120:
                    summ += "..."
                entry += f"\n   Summary: {summ}"
            if angle:
                entry += f"\n   Angle: {angle}"
            draft_lines = _format_draft(c.get("draft_content"))
            for line in draft_lines:
                entry += f"\n{line}"
            if c.get("narrative_context"):
                nc = (c["narrative_context"])[:80]
                if len(c["narrative_context"]) > 80:
                    nc += "..."
                entry += f"\n   Arc: {nc}"
        return entry

    def _append_section(candidates, header, lines, shown, omitted):
        if not candidates:
            return shown, omitted
        lines.append(header)
        for c in candidates:
            entry = _format_candidate(c)
            if len("\n".join(lines)) + len(entry) + 200 > CHAR_BUDGET:
                omitted = len(merged) - shown
                return shown, omitted
            lines.append(entry)
            shown += 1
        return shown, omitted

    narrative = [c for c in merged if c.get("content_type") == "narrative"]
    takes = [c for c in merged if c.get("content_type") in ("sharp_take", "newsletter_thread", "prediction")]
    engage = [c for c in merged if c.get("content_type") == "engagement_reply"]

    shown, omitted = _append_section(narrative, "\U0001f4d6 NARRATIVE (today's arc post):", lines, shown, omitted)
    if not omitted:
        shown, omitted = _append_section(takes, "\n\U0001f525 TAKES:", lines, shown, omitted)
    if not omitted:
        # Build engage header — reference today's arc angle if a narrative post exists
        engage_header = "\n\U0001f4ac ENGAGE:"
        if narrative:
            # Extract angle summary from the narrative candidate's source_summary
            arc_angle = ""
            for n in narrative:
                ss = n.get("source_summary") or ""
                if ss.startswith("[ARC] "):
                    # Format: "[ARC] Arc Title: angle text"
                    parts = ss.split(": ", 1)
                    arc_angle = parts[1] if len(parts) > 1 else ss[6:]
                    break
            if arc_angle:
                # Truncate angle for header
                if len(arc_angle) > 50:
                    arc_angle = arc_angle[:50] + "..."
                engage_header = f"\n\U0001f4ac ENGAGE (related to today's arc: {arc_angle}):"
        shown, omitted = _append_section(engage, engage_header, lines, shown, omitted)

    # Summary counts
    statuses = [c["status"] for c in merged]
    summary = f"\n{len(merged)} candidates \u2014 "
    summary += f"{statuses.count('candidate')} pending, "
    summary += f"{statuses.count('approved')} approved, "
    summary += f"{statuses.count('posted')} posted"
    if omitted:
        summary += f"\n({omitted} more not shown)"
    lines.append(summary)
    return "\n".join(lines)


def _handle_x_posted() -> str:
    """Show posts posted today."""
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    resp = (
        supabase.table("x_content_candidates")
        .select("daily_index, content_type, draft_content, posted_at, x_post_id")
        .eq("status", "posted")
        .gte("posted_at", today_start.isoformat())
        .order("posted_at")
        .execute()
    )
    if not resp.data:
        return "No posts published today."

    lines = ["Posted Today\n"]
    for c in resp.data:
        idx = c.get("daily_index") or "?"
        preview = (c.get("draft_content") or "")[:100]
        post_id = c.get("x_post_id") or ""
        lines.append(f"📤 #{idx} [{c['content_type']}]")
        if preview:
            lines.append(f"   {preview}")
        if post_id:
            lines.append(f"   https://x.com/i/status/{post_id}")
    return "\n".join(lines)


def _handle_x_budget() -> str:
    """Show X API spend for current week."""
    today = date.today()
    # Monday of current week
    week_start = today - timedelta(days=today.weekday())
    resp = (
        supabase.table("x_api_budget")
        .select("operation_type, estimated_cost, request_count")
        .eq("week_start", week_start.isoformat())
        .execute()
    )
    if not resp.data:
        return f"No X API spend this week (week of {week_start.isoformat()})."

    total_cost = sum(float(r.get("estimated_cost") or 0) for r in resp.data)
    total_requests = sum(r.get("request_count") or 0 for r in resp.data)

    lines = [f"X API Budget — Week of {week_start.isoformat()}\n"]
    by_op: dict[str, dict] = {}
    for r in resp.data:
        op = r["operation_type"]
        if op not in by_op:
            by_op[op] = {"cost": 0.0, "requests": 0}
        by_op[op]["cost"] += float(r.get("estimated_cost") or 0)
        by_op[op]["requests"] += r.get("request_count") or 0

    for op, data in sorted(by_op.items()):
        lines.append(f"  {op}: ${data['cost']:.4f} ({data['requests']} requests)")

    lines.append(f"\nTotal: ${total_cost:.4f} / $5.00 ({total_requests} requests)")
    remaining = max(0, 5.0 - total_cost)
    lines.append(f"Remaining: ${remaining:.4f}")
    return "\n".join(lines)


def _handle_x_watch(args: str) -> str:
    """Add an X handle to the watchlist. Format: /x-watch handle [category]"""
    parts = args.strip().split(None, 1)
    if not parts:
        return "Usage: /x-watch [handle] [category]\nExample: /x-watch @elonmusk tech"

    handle = parts[0].lstrip("@")
    category = parts[1] if len(parts) > 1 else None

    row = {"x_handle": handle, "active": True}
    if category:
        row["category"] = category

    try:
        supabase.table("x_watchlist").upsert(row, on_conflict="x_handle").execute()
        cat_msg = f" (category: {category})" if category else ""
        return f"Added @{handle} to watchlist{cat_msg}."
    except Exception as e:
        logger.warning(f"x-watch failed: {e}")
        return f"Failed to add @{handle}: {e}"


def _handle_x_unwatch(args: str) -> str:
    """Remove an X handle from the watchlist."""
    handle = args.strip().lstrip("@")
    if not handle:
        return "Usage: /x-unwatch [handle]\nExample: /x-unwatch @elonmusk"

    supabase.table("x_watchlist").update(
        {"active": False}
    ).eq("x_handle", handle).execute()
    return f"Removed @{handle} from watchlist."


def _handle_x_watchlist() -> str:
    """Show active watchlist entries."""
    resp = (
        supabase.table("x_watchlist")
        .select("x_handle, display_name, category, priority")
        .eq("active", True)
        .order("priority", desc=True)
        .execute()
    )
    if not resp.data:
        return "Watchlist is empty."

    lines = ["X Watchlist\n"]
    for w in resp.data:
        name = w.get("display_name") or ""
        cat = f" [{w['category']}]" if w.get("category") else ""
        pri = f" (priority: {w['priority']})" if w.get("priority") else ""
        display = f"@{w['x_handle']}"
        if name:
            display += f" ({name})"
        lines.append(f"  {display}{cat}{pri}")

    lines.append(f"\n{len(resp.data)} accounts watched")
    return "\n".join(lines)


def handle_x_command(message: str) -> str:
    """Dispatch /x-* commands to their handlers."""
    msg = message.strip()
    # Split into command and args
    parts = msg.split(None, 1)
    cmd = parts[0].lower()
    args = parts[1] if len(parts) > 1 else ""

    try:
        if cmd == "/x-approve":
            return _handle_x_approve(args)
        elif cmd == "/x-reject":
            return _handle_x_reject(args)
        elif cmd == "/x-edit":
            return _handle_x_edit(args)
        elif cmd == "/x-draft":
            return _handle_x_draft(args)
        elif cmd == "/x-plan":
            return _handle_x_plan()
        elif cmd == "/x-posted":
            return _handle_x_posted()
        elif cmd == "/x-budget":
            return _handle_x_budget()
        elif cmd == "/x-watch":
            return _handle_x_watch(args)
        elif cmd == "/x-unwatch":
            return _handle_x_unwatch(args)
        elif cmd == "/x-watchlist":
            return _handle_x_watchlist()
        elif cmd == "/x-arc":
            return _handle_x_arc()
        elif cmd == "/x-arc-set":
            return _handle_x_arc_set(args)
        else:
            return f"Unknown X command: {cmd}\nAvailable: /x-plan, /x-approve, /x-reject, /x-edit, /x-draft, /x-posted, /x-budget, /x-watch, /x-unwatch, /x-watchlist, /x-arc, /x-arc-set"
    except Exception as e:
        logger.error(f"X command failed: {cmd} — {e}")
        return f"Command failed: {e}"


# ─── economy_map READ-ONLY surface (/map-* commands, Phase 6) ──────────
#
# D-09 read-only-by-construction boundary: this surface exposes ONLY GET
# methods against economy_map. There is intentionally NO insert/update/delete
# method, NO httpx write call, and NO schema-WRITE profile header anywhere
# below. The ONLY economy_map verb used is httpx.get with the schema-READ
# header Accept-Profile: economy_map. The processor's
# economy_map_insert_timeline_entry (schema-WRITE profile + httpx write verb) is
# the anti-example this surface must never mirror. A DB-level read-only role is
# deferred to Phase 9 (D-09); until then the wrapper enforces read-only by
# construction and a code-review gate (Task 4) proves zero write verbs.
#
# gato_brain holds the service_role key (SUPABASE_KEY, :38) which bypasses RLS.
# This is mandatory here: the anon RLS policy hides block_slug='unsorted' and
# non-published drafts (033:373-376), both of which /map-pending must read. The
# service_role read path is confined to these gated /map-* handlers.

# Canonical maturity enum order (033:46-52) → 5-segment pill stage. Mirrors the
# web renderer's MATURITY_STAGE map (app.js:38); RNDR-04 — blocks.maturity is the
# one source of truth, never recomputed here.
MATURITY_STAGE = {
    "nascent": 1,
    "emerging": 2,
    "contested": 3,
    "consolidating": 4,
    "mature": 5,
}

# Tier headers for /map-status grouping (mirrors app.js:41 TIER_LABELS, D-01).
TIER_LABELS = {
    "substrate": "SUBSTRATE",
    "behavior": "BEHAVIOR",
    "frame": "FRAME",
}

# Maturity pill glyphs (D-02): 5-segment fill + word label. These are the exact
# glyphs in the operator-approved /map-status preview (06-CONTEXT.md D-01/D-02).
# The locked contract is the 5-segment fill + word label, not the glyph bytes.
_PILL_FILLED = "◉"  # ◉
_PILL_EMPTY = "○"   # ○


def maturity_pill(maturity: str) -> str:
    """Render a maturity enum value as a 5-segment fill pill + word label (D-02).

    e.g. maturity_pill("emerging") -> "◉◉○○○ emerging". Mirrors the web pill:
    stage = MATURITY_STAGE.get(maturity, 1) (the `|| 1` guard for an unknown enum,
    app.js:38) — an unrecognised value renders as a stage-1 pill, never raises.
    """
    stage = MATURITY_STAGE.get(maturity, 1)
    pill = _PILL_FILLED * stage + _PILL_EMPTY * (5 - stage)
    return f"{pill} {maturity}"


def _economy_map_get(table: str, params: dict, *, count_exact: bool = False) -> httpx.Response:
    """Issue a single GET against economy_map via PostgREST (read-only by construction).

    Sets the service_role headers (apikey + Authorization: Bearer = SUPABASE_KEY)
    and the schema-READ header Accept-Profile: economy_map. Filter values are passed
    through `params` (URL-encoded by httpx) — never f-string-interpolated into the
    query path (threat T-06-04). When count_exact is set, requests an exact count via
    the Prefer header + Content-Range response. This is the ONLY economy_map verb in
    the /map-* surface: httpx.get only. No write verb, no schema-WRITE profile.
    """
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Accept-Profile": "economy_map",
    }
    if count_exact:
        headers["Prefer"] = "count=exact"
    return httpx.get(
        f"{SUPABASE_URL}/rest/v1/{table}",
        params=params,
        headers=headers,
        timeout=10,
    )


# Allowlist of economy_map RPCs this helper may invoke. fn is interpolated into the
# request URL path, so it must never be caller-controlled (code-review WR-01 hardening):
# both call sites pass string literals today, but the allowlist makes that structural so
# a future refactor threading user input can never reach an arbitrary PostgREST endpoint.
_ECONOMY_MAP_RPC_ALLOWLIST = frozenset({
    "publish_block_version",
    "reject_block_version",
    # Phase 10 operator write commands (migration 040 RPC names — verbatim):
    "reassign_timeline_entry",        # /map-assign (D-04/D-05)
    "insert_manual_timeline_entry",   # /map-entry  (D-06)
    "set_block_live_tension",         # /map-tension (D-08)
    "enqueue_synth_request",          # /map-synth enqueue (D-01/D-03)
})

# Input-validation allowlist for block slugs (migration 033 seed). Every operator write
# command validates its <block_slug> against this seven-block frozenset BEFORE any RPC,
# rejecting 'unsorted' and any unknown slug with a typed error (D-05/D-10, threat T-10-08).
_ECONOMY_MAP_BLOCK_SLUGS = frozenset({
    "identity-trust",
    "memory-context",
    "payments-settlement",
    "autonomy-control",
    "governance-accountability",
    "psychology-disposition",
    "regulation-legal",
})


def _economy_map_rpc(fn: str, params: dict) -> httpx.Response:
    """POST a parameterized RPC against economy_map via PostgREST (the ONLY write surface).

    Mirrors _economy_map_get's service_role headers but uses the schema-WRITE header
    Content-Profile: economy_map (NOT Accept-Profile) and the /rpc/<fn> endpoint. The
    caller-supplied `params` dict is passed as parameterized JSON `json=params` — its
    values are NEVER interpolated into the URL path or body (threat T-09-07/T-10-07).
    `fn` is checked against an allowlist BEFORE it reaches the URL (WR-01) because `fn`
    IS interpolated into the path. The Phase 9 RPCs (publish/reject) RETURN void;
    Phase 10 RPCs (reassign/insert/enqueue) RETURN a uuid as a 200 JSON body and
    set_block_live_tension RETURNS void — the (200, 204) check covers both; callers
    needing the return value read resp.json(). On any non-2xx this RAISES RuntimeError
    carrying resp.text so the DB's typed RAISE is preserved for the case-(c) match
    (fail-loud — a failed write must never read as a benign no-op, threat T-09-09/T-10-09).
    NEVER uses supabase-py .rpc()/.schema()/.in_().
    """
    if fn not in _ECONOMY_MAP_RPC_ALLOWLIST:
        raise ValueError(f"economy_map rpc {fn!r} is not in the allowlist")
    resp = httpx.post(
        f"{SUPABASE_URL}/rest/v1/rpc/{fn}",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Content-Profile": "economy_map",
        },
        json=params,
        timeout=10,
    )
    if resp.status_code not in (200, 204):
        raise RuntimeError(
            f"economy_map rpc {fn} failed ({resp.status_code}): {resp.text}"
        )
    return resp


# ─── Phase 35: es-MX translation — block-approve hook + _es PATCH + fail-soft alert ──
# gato_brain forwards its command responses back over Telegram (it does not push
# messages the way the processor's send_telegram does), but the translation hook is a
# fire-and-forget side effect AFTER the approve response is decided — so it needs its own
# operator-notify path for a fail-soft alert. Mirror code_commands._send_telegram's Bot
# API idiom (httpx here, not requests). The alert is best-effort: it never raises.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_OWNER_ID = os.getenv("TELEGRAM_OWNER_ID", "")

# The economy_map tables that carry translation _es columns. Mirrors the processor's
# _ECONOMY_MAP_ES_TABLES allowlist (Plan 03) — `table` is interpolated into the PATCH
# URL path, so it must never be caller-controlled (parity with _ECONOMY_MAP_RPC_ALLOWLIST).
_ECONOMY_MAP_ES_TABLES = frozenset({
    "timeline_entries",
    "block_body_versions",
    "blocks",
})


def _now_iso() -> str:
    """UTC now as an ISO-8601 string for the es_translated_at stamp (mirrors the
    datetime.now(timezone.utc).isoformat() idiom already used throughout gato_brain)."""
    return datetime.now(timezone.utc).isoformat()


def _translate_alert(msg: str) -> None:
    """Best-effort operator Telegram alert for a fail-soft translation event.

    Mirrors code_commands._send_telegram (Bot API sendMessage) but uses httpx (the idiom
    already imported here) and NEVER raises — a translation alert must not turn into a
    second failure. Also logs at error level so the `[TRANSLATE]` grep label threads into
    the gato-brain log stream. NEVER logs the translator key (T-35-06)."""
    logger.error(msg)
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_OWNER_ID:
        return
    try:
        body = msg if len(msg) <= 4000 else msg[:4000] + "\n\n... (truncated)"
        httpx.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_OWNER_ID, "text": body},
            timeout=10,
        )
    except Exception as e:  # never raise out of an alert
        logger.error(f"[TRANSLATE] operator alert push failed: {e}")


def _economy_map_patch_es(table: str, row_id: str, fields: dict) -> httpx.Response:
    """PATCH the _es/stamp columns on an economy_map row via direct PostgREST.

    Copied by-value from the processor's _economy_map_patch_es (Plan 03) — translation.py
    is not importable across containers, and neither is the processor's helper. Uses the
    schema-WRITE header Content-Profile: economy_map (NOT the supabase-py schema/in-list
    builders, which silent-fail against economy_map). `table` is allowlisted BEFORE it
    reaches the URL path (parity with _economy_map_rpc's fn allowlist); `row_id` is passed
    as a parameterized id=eq.<row_id> filter (URL-encoded by httpx, never interpolated into
    the body). Raises RuntimeError on any non-2xx (fail-loud). `fields` carries only the
    machine-translated _es columns + es_translated_at + es_source_hash."""
    if table not in _ECONOMY_MAP_ES_TABLES:
        raise ValueError(f"economy_map _es table {table!r} is not in the allowlist")
    resp = httpx.patch(
        f"{SUPABASE_URL}/rest/v1/{table}",
        params={"id": f"eq.{row_id}"},
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {SUPABASE_KEY}",
            "Content-Type": "application/json",
            "Content-Profile": "economy_map",
            "Prefer": "return=minimal",
        },
        json=fields,
        timeout=30,
    )
    if resp.status_code not in (200, 204):
        raise RuntimeError(
            f"economy_map _es PATCH on {table} failed ({resp.status_code}): {resp.text}"
        )
    return resp


def _get_published_block_body(version_id: str) -> dict | None:
    """Read the just-published block_body_versions row (id, block_slug, body_md + the
    es stamp columns) for the translation hook. Read-only (Accept-Profile economy_map),
    version_id parameterized. Raises on non-2xx (fail-loud). Returns None when absent."""
    resp = _economy_map_get(
        "block_body_versions",
        {
            "select": "id,block_slug,body_md,body_md_es,es_translated_at,es_source_hash",
            "id": f"eq.{version_id}",
            "limit": "1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map block_body_versions read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows[0] if isinstance(rows, list) and rows else None


def _get_block_meta_for_translation(slug: str) -> dict | None:
    """Read the economy_map.blocks meta row (id, title, subtitle + the existing _es +
    the operator-owned live_tension_es + stamps) for the block-meta translation hook.
    Read-only; slug parameterized. Raises on non-2xx (fail-loud). Returns None when absent."""
    resp = _economy_map_get(
        "blocks",
        {
            "select": (
                "id,slug,title,subtitle,title_es,subtitle_es,live_tension_es,"
                "es_translated_at,es_source_hash"
            ),
            "slug": f"eq.{slug}",
            "limit": "1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map blocks read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows[0] if isinstance(rows, list) and rows else None


def translate_block_after_publish(version_id: str, slug: str, *, force: bool = False) -> dict:
    """Translate a just-PUBLISHED block body + meta to es-MX (TRANS-02).

    Called from handle_map_approve AFTER a successful publish_block_version RPC (only
    published bodies translate — never drafts) and re-invoked by /translate <slug> with
    force=True. FAIL-LOUD: raises on transport/structural failure; the CALLER wraps this in
    a fail-soft try/except so a failure never turns a successful publish into a failure.

    Two independently-gated units (each skip-if-stamped via should_translate, D-04):
      1. body_md  -> body_md_es on the published block_body_versions row.
      2. title/subtitle -> title_es/subtitle_es on the economy_map.blocks row, with a
         live_tension_es CHECK-BEFORE-WRITE: the existing live_tension_es is read first
         and, when operator-authored (non-NULL), is OMITTED from the write — machine
         translation NEVER clobbers it, EVEN under force (Pitfall 3, D-05).

    Structural sanity mismatch on the body -> flag via _translate_alert, Spanish STILL
    saved (flag-never-block, TRANS-04). Returns a status dict for the /translate reply."""
    cfg = {}
    body_status = "skipped"
    meta_status = "skipped"
    flagged = False

    # ── Unit 1: the published block BODY (body_md → body_md_es) ──
    body_row = _get_published_block_body(version_id)
    if body_row and (body_row.get("body_md") or "").strip():
        if translation.should_translate(body_row, (body_row.get("body_md") or "",), force):
            result = translation.translate_fields(
                {"body_md": body_row.get("body_md") or ""}, force=force, cfg=cfg
            )
            es_body = result["es_fields"].get("body_md", "")
            sanity = result["sanity"].get("body_md", {})
            if not sanity.get("ok", True):
                flagged = True
                _translate_alert(
                    f"[TRANSLATE] structural sanity flag on block body for *{slug}* "
                    f"(version {version_id}) — Spanish saved anyway: {sanity}"
                )
            _economy_map_patch_es(
                "block_body_versions",
                body_row["id"],
                {
                    "body_md_es": es_body,
                    "es_translated_at": _now_iso(),
                    "es_source_hash": result["source_hash"],
                },
            )
            body_status = "flagged" if flagged else "translated"

    # ── Unit 2: the block META (title/subtitle → _es; live_tension_es check-before-write) ──
    meta_row = _get_block_meta_for_translation(slug)
    if meta_row:
        meta_en = {
            "title": meta_row.get("title") or "",
            "subtitle": meta_row.get("subtitle") or "",
        }
        if translation.should_translate(meta_row, tuple(meta_en.values()), force):
            meta_result = translation.translate_fields(meta_en, force=force, cfg=cfg)
            # WR-05: the META sanity report goes through the SAME flag path as the
            # body (flag-never-block, TRANS-04) — a title/subtitle structural or
            # sentinel mismatch alerts via _translate_alert, the Spanish is STILL
            # saved, and meta_status/flagged reflect it (the flag half was missing:
            # meta mismatches were discarded and meta_status was unconditionally
            # 'translated').
            meta_sanity = meta_result.get("sanity") or {}
            meta_flagged = any(
                not (rep or {}).get("ok", True) for rep in meta_sanity.values()
            )
            if meta_flagged:
                flagged = True
                _translate_alert(
                    f"[TRANSLATE] structural sanity flag on block meta for *{slug}* — "
                    f"Spanish saved anyway: {meta_sanity}"
                )
            candidate = {
                "title_es": meta_result["es_fields"].get("title", ""),
                "subtitle_es": meta_result["es_fields"].get("subtitle", ""),
                # live_tension_es is NEVER machine-written here — the operator owns it. It is
                # only ever present in `candidate` if a future field is added; the
                # check-before-write below strips it even under force.
            }
            # CHECK-BEFORE-WRITE (Pitfall 3 / D-05): never clobber an operator-authored
            # live_tension_es — even under force. block_meta_write_payload reads the
            # existing row's live_tension_es and omits it from the payload when non-NULL.
            candidate = translation.block_meta_write_payload(meta_row, candidate, force=force)
            candidate["es_translated_at"] = _now_iso()
            candidate["es_source_hash"] = meta_result["source_hash"]
            _economy_map_patch_es("blocks", meta_row["id"], candidate)
            meta_status = "flagged" if meta_flagged else "translated"

    return {
        "unit": "block",
        "slug": slug,
        "version_id": version_id,
        "body_status": body_status,
        "meta_status": meta_status,
        "flagged": flagged,
    }


# CR-02: keep strong references to in-flight background translation tasks so the
# event loop never garbage-collects one mid-run (the create_task footgun).
_BG_TRANSLATION_TASKS: set = set()


def _spawn_block_translation(version_id: str, slug: str) -> None:
    """CR-02: run the fail-soft post-publish block translation OFF the event loop.

    translate_block_after_publish is fully synchronous (up to 3 sequential Sonnet
    calls, 240s ceiling each). Invoked inline from the async /chat handler it blocks
    the loop — no /health (Docker marks the container unhealthy mid-translation), no
    other commands, and the /map-approve confirmation dies at Gato's 45s fetch abort,
    so a SUCCESSFUL publish surfaces as a failure. Instead: schedule the translation
    as a background task via asyncio.to_thread (the gato_brain HYBRID-path idiom) and
    return immediately. Ordering guarantee preserved: this is only called AFTER the
    publish RPC succeeds. The fail-soft contract moves into the task body — a failure
    logs + alerts via _translate_alert and NEVER propagates (TRANS-01).

    Falls back to inline (still fail-soft) when no loop is running — sync/test
    call sites keep the exact pre-existing behavior."""

    def _run_sync():
        try:
            translate_block_after_publish(version_id, slug, force=False)
        except Exception as e:
            logger.error("[TRANSLATE] block translation failed post-publish", exc_info=True)
            _translate_alert(
                f"[TRANSLATE] es-MX translation failed for published block *{slug}* "
                f"(version {version_id}): {e}"
            )

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _run_sync()  # no running loop (sync/test context) → inline, still fail-soft
        return
    task = loop.create_task(asyncio.to_thread(_run_sync))
    _BG_TRANSLATION_TASKS.add(task)
    task.add_done_callback(_BG_TRANSLATION_TASKS.discard)


def get_draft_version_by_id(version_id: str) -> dict | None:
    """GET a single draft block_body_version (id, block_slug, proposed_maturity, status).

    Used by the /map-approve confirmation to show the maturity transition. Read-only
    (Accept-Profile via _economy_map_get); version_id passed as a parameterized filter,
    never interpolated. Raises RuntimeError on non-2xx (fail-loud). Returns None when no
    row matches (the RPC itself is the authoritative draft-status gate — this is only for
    rendering the confirmation message).
    """
    resp = _economy_map_get(
        "block_body_versions",
        {
            "select": "id,block_slug,proposed_maturity,status",
            "id": f"eq.{version_id}",
            "limit": "1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map block_body_versions read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows[0] if isinstance(rows, list) and rows else None


def get_block_by_slug(slug: str) -> dict | None:
    """GET a single economy_map.blocks row (slug, maturity) for confirmation rendering.

    Read-only; slug passed as a parameterized filter. Raises on non-2xx (fail-loud).
    Returns None when no row matches.
    """
    resp = _economy_map_get(
        "blocks",
        {
            "select": "slug,maturity",
            "slug": f"eq.{slug}",
            "limit": "1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map blocks read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows[0] if isinstance(rows, list) and rows else None


def _economy_map_count(table: str, params: dict) -> int:
    """Return an exact row count for a filtered economy_map GET via Content-Range.

    Requests a HEAD-style count (select=id, limit=1, Prefer: count=exact) and parses
    the total from the Content-Range header (PostgREST format `0-0/N` or `*/N`).
    Raises RuntimeError on any non-2xx (fail-loud read — a read failure must never be
    mistaken for a zero count, which would silently hide drafts/unsorted backlog).
    """
    count_params = dict(params)
    count_params.setdefault("select", "id")
    count_params.setdefault("limit", "1")
    resp = _economy_map_get(table, count_params, count_exact=True)
    if resp.status_code not in (200, 206):
        raise RuntimeError(
            f"economy_map {table} count failed ({resp.status_code}): {resp.text}"
        )
    content_range = resp.headers.get("Content-Range", "")
    # Format: "<start>-<end>/<total>" or "*/<total>"
    if "/" in content_range:
        total = content_range.rsplit("/", 1)[-1].strip()
        if total.isdigit():
            return int(total)
    # Fallback: count returned rows (limit=1 makes this a poor count, so prefer
    # the header; this path only triggers on a malformed Content-Range).
    rows = resp.json() if resp.content else []
    return len(rows) if isinstance(rows, list) else 0


def get_blocks() -> list[dict]:
    """GET the seven economy_map.blocks (slug, tier, sort_order, maturity, watermark).

    Ordered by sort_order ascending. Raises RuntimeError on non-2xx (fail-loud).
    """
    resp = _economy_map_get(
        "blocks",
        {
            "select": "slug,tier,sort_order,maturity,last_synthesized_at",
            "order": "sort_order.asc",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map blocks read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows if isinstance(rows, list) else []


def get_draft_versions() -> list[dict]:
    """GET all draft block_body_versions (id, block_slug, validator_report) via the partial draft index.

    status=eq.draft (uses the partial index built for /map-pending, 033:109-110).
    Selects validator_report so handle_map_pending can surface the Phase 8 sentinel
    flags loudly (VLDT-06, D-08) — without it the renderer reads None and shows no flags.
    Read-only by construction: this stays a GET-only select extension (Accept-Profile:
    economy_map via _economy_map_get); no new write verb, no Content-Profile (D-09).
    Raises RuntimeError on non-2xx (fail-loud — a read failure must not read as
    "no drafts pending", silently hiding the approval backlog).
    """
    resp = _economy_map_get(
        "block_body_versions",
        {
            "select": "id,block_slug,validator_report",
            "status": "eq.draft",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map block_body_versions read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows if isinstance(rows, list) else []


def get_unsorted_entries() -> list[dict]:
    """GET timeline_entries awaiting assignment (block_slug='unsorted'), newest-first.

    Service_role read is mandatory: anon RLS hides 'unsorted' (033:373-376).
    Raises RuntimeError on non-2xx (fail-loud — a read failure must not read as
    "nothing awaiting assignment").
    """
    resp = _economy_map_get(
        "timeline_entries",
        {
            "select": "id,what_shifted,tag_confidence,created_at,event_date",
            "block_slug": "eq.unsorted",
            "reassigned_to_entry_id": "is.null",
            "order": "created_at.desc",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map timeline_entries (unsorted) read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    return rows if isinstance(rows, list) else []


def get_unsorted_count() -> int:
    """Exact count of timeline_entries WHERE block_slug='unsorted' (D-06 footer)."""
    return _economy_map_count(
        "timeline_entries",
        {"block_slug": "eq.unsorted", "reassigned_to_entry_id": "is.null"},
    )


def get_unabsorbed_count(block_slug: str, last_synthesized_at: str | None) -> int:
    """Count timeline_entries for a block that the next synthesis will absorb (D-05).

    "Unabsorbed" = entries newer than the block's last_synthesized_at; when the
    block has never been synthesized (last_synthesized_at IS NULL) ALL its entries
    count. Comparison column is created_at (D-05 default: absorption is ingestion-time,
    consistent with Phase 7 SYNT-01 windowing). Filter values pass through params=
    (URL-encoded), never interpolated into the path. Raises on non-2xx (fail-loud).
    """
    params = {"block_slug": f"eq.{block_slug}"}
    if last_synthesized_at:
        params["created_at"] = f"gt.{last_synthesized_at}"
    return _economy_map_count("timeline_entries", params)


# ─── /map-* render handlers (Phase 6) ─────────────────────────────────

# Tier display order for /map-status (D-01). Within a tier, blocks are ordered
# by sort_order (the get_blocks() query already returns sort_order.asc).
_MAP_TIER_ORDER = ("substrate", "behavior", "frame")

# VLDT-02 length-floor ratio (D-06: a draft below 60% of the prior published body
# is flagged). The processor's run_sentinels stores length_below_floor as a bool
# (not the ratio), so /map-pending surfaces the floor concretely from the flag.
_LENGTH_FLOOR_PCT = 60


def _render_validator_flags(report: dict) -> list[str]:
    """Render a draft's validator_report as indented /map-pending flag lines (D-08, VLDT-06).

    Read-only formatting of the validator_report run_sentinels wrote at INSERT time
    (08-01): keys tension_preserved, length_below_floor, structure_missing (list),
    maturity_jump (int absolute ordinal distance), requires_attention, and an optional
    sentinel_errors list (a check that could not run — VLDT-05). No write verb, no DB
    access — pure string formatting of an already-fetched dict.

    When requires_attention is truthy, emit a "⚠ REQUIRES ATTENTION" headline then an
    INDENTED per-flag detail list ordered SERIOUS FIRST. Serious-first ordering (D-08):
    sentinel_errors (a check silently failing is the worst case — VLDT-05) → structure
    (skeleton broken) → tension (editorial spine lost — the project's core value) →
    maturity (an unreviewed maturity leap) → length (thinned body). A clean draft
    (requires_attention falsy and no sentinel_errors) gets a single quiet "✓ clean" line.

    Concrete per-flag detail is rendered from what the report actually carries:
      - sentinel_errors: "sentinel error: <checks> could not run"
      - structure_missing: "missing headings: <comma-list>"
      - tension trivialized (not tension_preserved): "tension trivialized"
      - maturity_jump (>1): "maturity jump (Δ<n> stages — review)" — the report stores
        an absolute ordinal distance only, no from→to direction, so the delta is shown
        honestly without fabricating a direction the renderer does not have.
      - length_below_floor: "length below floor (< 60% of prior)" — the report stores a
        bool, not the ratio, and /map-pending does not fetch bodies, so the floor itself
        is the concrete detail available.
    """
    report = report or {}
    requires_attention = report.get("requires_attention")
    sentinel_errors = report.get("sentinel_errors") or []

    if not requires_attention and not sentinel_errors:
        return ["     ✓ clean"]

    details: list[str] = []
    # SERIOUS FIRST (D-08): a check that could not run is the most dangerous (silent
    # failure is the enemy — VLDT-05), then structure, tension, maturity, length.
    if sentinel_errors:
        checks = ", ".join(str(c) for c in sentinel_errors)
        details.append(f"     · sentinel error: {checks} could not run")
    structure_missing = report.get("structure_missing") or []
    if structure_missing:
        missing = ", ".join(str(h) for h in structure_missing)
        details.append(f"     · missing headings: {missing}")
    if not report.get("tension_preserved"):
        details.append("     · tension trivialized")
    maturity_jump = report.get("maturity_jump") or 0
    if isinstance(maturity_jump, int) and maturity_jump > 1:
        details.append(f"     · maturity jump (Δ{maturity_jump} stages — review)")
    if report.get("length_below_floor"):
        details.append(f"     · length below floor (< {_LENGTH_FLOOR_PCT}% of prior)")

    return ["   ⚠ REQUIRES ATTENTION", *details]


def handle_map_status() -> str:
    """Render /map-status (CMD-01): tier-grouped block maturity + counts + footer.

    Per D-01/D-02/D-03/D-06: group the seven blocks into SUBSTRATE/BEHAVIOR/FRAME,
    each block line = left-padded slug + maturity pill + "·N new" (unabsorbed,
    always shown) + "·N draft" (omitted when zero). Body wrapped in a Markdown code
    fence for monospace column alignment. Footer = "unsorted: N awaiting" (D-06).
    economy_map data sourced exclusively through the GET wrapper (never supabase.table).
    """
    blocks = get_blocks()
    draft_versions = get_draft_versions()
    unsorted_total = get_unsorted_count()

    # Per-block draft counts (D-04): group draft versions by block_slug.
    draft_counts: dict[str, int] = {}
    for v in draft_versions:
        slug = v.get("block_slug")
        if slug:
            draft_counts[slug] = draft_counts.get(slug, 0) + 1

    # Column width: pad slugs to the longest slug for monospace alignment (D-01).
    slug_width = max((len(b.get("slug") or "") for b in blocks), default=0)

    lines = ["Economy Map — status", "```"]
    for tier in _MAP_TIER_ORDER:
        tier_blocks = [b for b in blocks if b.get("tier") == tier]
        if not tier_blocks:
            continue
        lines.append(TIER_LABELS.get(tier, tier.upper()))
        for b in tier_blocks:
            slug = b.get("slug") or "?"
            pill = maturity_pill(b.get("maturity") or "nascent")
            unabsorbed = get_unabsorbed_count(slug, b.get("last_synthesized_at"))
            drafts = draft_counts.get(slug, 0)
            segment = f"  {slug.ljust(slug_width)}  {pill}  ·{unabsorbed} new"
            if drafts:
                segment += f" ·{drafts} draft"
            lines.append(segment)
    lines.append("```")
    lines.append(f"unsorted: {unsorted_total} awaiting")
    return "\n".join(lines)


def handle_map_pending() -> str:
    """Render /map-pending (CMD-02): drafts awaiting approval + unsorted awaiting assignment.

    Per D-07/D-08/D-08a: two sections. DRAFTS AWAITING APPROVAL lists each draft's
    FULL raw block_body_versions.id verbatim with a pre-filled "/map-approve <uuid>"
    forward-contract line (Phase 9 command). UNSORTED AWAITING ASSIGNMENT lists each
    entry's snippet + "conf:<tag_confidence>" + FULL raw timeline_entries.id verbatim
    with a pre-filled "/map-assign <uuid> <slug>" line (Phase 10 command). FULL UUIDs,
    stateless — NO ephemeral per-listing short-index (D-07 anti-example: an ephemeral
    index can go stale between listing and acting, the silent-mismatch class). Empty
    states are explicit, in words (D-08a, fail-loud). A CHAR_BUDGET truncation safety
    net guards against an unexpectedly large unsorted backlog (downstream Gato/Node
    layer still does the 4000-char split + Markdown/plain-text fallback).
    """
    CHAR_BUDGET = 3600
    draft_versions = get_draft_versions()
    unsorted_entries = get_unsorted_entries()

    lines: list[str] = ["DRAFTS AWAITING APPROVAL"]
    if not draft_versions:
        lines.append(" Nothing awaiting approval.")
    else:
        # Group drafts by block_slug for a readable listing.
        by_slug: dict[str, list[dict]] = {}
        for v in draft_versions:
            by_slug.setdefault(v.get("block_slug") or "?", []).append(v)
        for slug in sorted(by_slug):
            lines.append(f" · {slug}")
            for v in by_slug[slug]:
                vid = v.get("id") or "?"
                lines.append(f"   version: {vid}  →  /map-approve {vid}")
                # VLDT-06 / D-08: surface the Phase 8 sentinel flags loudly under each
                # draft — a flagged draft must be the VISIBLE outcome (silence is the
                # enemy). Render-only: reads the validator_report run_sentinels wrote at
                # INSERT (08-01), no new write verb.
                lines.extend(_render_validator_flags(v.get("validator_report") or {}))

    lines.append("")
    lines.append("UNSORTED AWAITING ASSIGNMENT")
    if not unsorted_entries:
        lines.append(" Nothing awaiting assignment.")
    else:
        omitted = 0
        for e in unsorted_entries:
            eid = e.get("id") or "?"
            snippet = (e.get("what_shifted") or "").strip()
            if len(snippet) > 60:
                snippet = snippet[:60] + "…"
            conf = e.get("tag_confidence")
            conf_str = f"conf:{conf}" if conf is not None else "conf:—"
            entry_lines = [
                f" · '{snippet}'  {conf_str}",
                f"   entry: {eid}   →  /map-assign {eid} <slug>",
            ]
            # Truncation safety net: stop adding rows past the budget, count the rest.
            if sum(len(x) + 1 for x in lines) + sum(len(x) + 1 for x in entry_lines) > CHAR_BUDGET:
                omitted += 1
                continue
            lines.extend(entry_lines)
        if omitted:
            lines.append(f"   …and {omitted} more (truncated)")

    return "\n".join(lines)


# ─── /map-* write commands — the owner approval gate (D-02 / D-04 / D-05) ──
# These are the FIRST and ONLY two write verbs on the otherwise read-only /map-*
# surface. Both are gated on access_tier == 'owner' (the autonomy boundary the whole
# project is designed around) and call the Phase 2 atomic RPCs via _economy_map_rpc.

_MAP_LIVE_URL_TMPL = "https://aiagentspulse.com/#/map/{slug}"
_RPC_ALREADY_ACTIONED = "not found or not in draft status"


def _validate_version_id(parts: list[str], verb: str) -> tuple[str | None, str | None]:
    """Parse + strict-validate parts[1] as a UUID. Returns (version_id, error_msg).

    On a missing arg or a non-UUID arg, returns (None, <usage-hint>) so the caller can
    return the hint BEFORE building any RPC body (D-04a / D-05 case b, threat T-09-07).
    """
    if len(parts) < 2 or not parts[1].strip():
        return None, (
            f"Usage: {verb} <version-id>\n"
            f"The <version-id> is the draft UUID shown by /map-pending."
        )
    arg = parts[1].strip()
    try:
        # Strict parse — rejects malformed UUIDs before any RPC call.
        version_id = str(uuid.UUID(arg))
    except (ValueError, AttributeError, TypeError):
        return None, (
            f"'{arg}' is not a valid version id.\n"
            f"Usage: {verb} <version-id> (the draft UUID from /map-pending)."
        )
    return version_id, None


def handle_map_approve(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-approve <uuid>: publish a draft via the atomic publish RPC.

    Gate FIRST (no RPC for a non-owner), then validate the UUID, then call the RPC. On
    success returns a confirmation with block name, maturity old→new, and the live URL.
    The 'already actioned' typed RAISE maps to a distinct D-05 case-(c) message; any other
    failure propagates to the top-level fail-loud handler (D-05 case d).
    """
    if access_tier != "owner":
        return (
            "/map-approve is owner-only. Only the verified operator can publish a draft "
            "to the live economy map."
        )
    version_id, err = _validate_version_id(parts, "/map-approve")
    if err:
        return err

    # Read the draft + current block BEFORE the RPC so we can render the transition even
    # though the RPC flips the row's status to 'published'.
    draft = get_draft_version_by_id(version_id)
    new_maturity = (draft or {}).get("proposed_maturity")
    slug = (draft or {}).get("block_slug")
    old_maturity = None
    if slug:
        block = get_block_by_slug(slug)
        old_maturity = (block or {}).get("maturity")

    try:
        _economy_map_rpc("publish_block_version", {"p_version_id": version_id})
    except Exception as e:
        if _RPC_ALREADY_ACTIONED in str(e):
            return (
                "That draft was already published/rejected or doesn't exist — nothing "
                "to publish. Run /map-pending to see what's still awaiting approval."
            )
        raise

    # ── Phase 35: fail-soft es-MX translation hook (TRANS-02) ──
    # Scheduled STRICTLY AFTER the publish RPC succeeds (only published bodies translate —
    # never drafts). Translation is a DERIVED artifact: a failure here must NEVER turn a
    # successful publish into a failure. CR-02: the translation runs as a BACKGROUND task
    # off the event loop (asyncio.to_thread inside _spawn_block_translation) so the
    # ✅ approve confirmation returns immediately — the synchronous 3×240s-ceiling Sonnet
    # chain no longer blocks /health or dies at Gato's 45s fetch abort. The fail-soft
    # try/except (log + _translate_alert, never raise) lives inside the spawned task.
    # force=False at the publish point (skip-if-stamped applies); /translate <slug>
    # re-invokes with force=True.
    if slug:
        _spawn_block_translation(version_id, slug)

    name = slug or "(block)"
    transition = (
        f"{old_maturity or '?'}→{new_maturity or '?'}"
        if (old_maturity or new_maturity)
        else "(unchanged)"
    )
    url = _MAP_LIVE_URL_TMPL.format(slug=slug) if slug else "https://aiagentspulse.com/#/map"
    return (
        f"✅ Published draft for *{name}*.\n"
        f"Maturity: {transition}\n"
        f"Live: {url}\n"
        f"The block page re-renders within ~60s. es-MX translation runs in the "
        f"background — a [TRANSLATE] alert follows only on failure or sanity flag."
    )


def handle_map_reject(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-reject <uuid>: supersede a draft via the atomic reject RPC.

    Gate FIRST, validate the UUID, then call the RPC. On success the draft becomes
    'superseded' (terminal, never deleted — GATE-04) and its timeline entries return to
    the next synthesis pass (GATE-03). The 'already actioned' RAISE maps to D-05 case-(c).
    """
    if access_tier != "owner":
        return (
            "/map-reject is owner-only. Only the verified operator can reject a pending "
            "draft."
        )
    version_id, err = _validate_version_id(parts, "/map-reject")
    if err:
        return err

    draft = get_draft_version_by_id(version_id)
    slug = (draft or {}).get("block_slug")

    try:
        _economy_map_rpc("reject_block_version", {"p_version_id": version_id})
    except Exception as e:
        if _RPC_ALREADY_ACTIONED in str(e):
            return (
                "That draft was already published/rejected or doesn't exist — nothing "
                "to reject. Run /map-pending to see what's still awaiting approval."
            )
        raise

    name = slug or "(block)"
    return (
        f"🚫 Rejected the pending draft for *{name}*.\n"
        f"No change to the live page. Its timeline entries stay unabsorbed and return "
        f"to the next synthesis pass."
    )


# ─── Phase 10 operator write commands — /map-assign /map-entry /map-synth /map-tension ──
# Each handler is owner-gated FIRST (D-09, threat T-10-06) before any read or write, then
# strict-validates its args (slugs against _ECONOMY_MAP_BLOCK_SLUGS — D-05/D-10, T-10-08),
# then calls the generalized allowlist-guarded _economy_map_rpc. The five distinct D-10
# error cases per command: not-owner refusal / missing-or-malformed arg / unknown-or-
# 'unsorted' slug / already-actioned-or-precondition-failed / generic Command failed:<e>
# (the last via handle_map_command's top-level except). NOTE the parsing gotcha:
# handle_map_command splits with msg.split(None, 1) so parts[1] is the ENTIRE remainder
# as one string — each handler re-splits parts[1] itself.

# typed-error markers raised by the migration-040 RPCs (matched on the RuntimeError text):
_RPC_NOT_UNSORTED = "not an unsorted, un-reassigned entry"   # reassign_timeline_entry
_MAP_ENTRY_DELIM = " | "


def _rpc_block_not_found(slug: str, e: Exception) -> bool:
    """Match the migration-040 RPCs' specific typed RAISE `'block <slug> not found'`.

    Deliberately NOT a bare `"not found"` substring (WR-02): PostgREST/Postgres emit many
    unrelated errors containing "not found" (function-signature resolution, schema/relation
    errors, 404 routing). Matching the full `block {slug} not found` text keeps a genuine
    write failure fail-loud instead of misreading it as a benign unknown-block nudge.
    """
    return f"block {slug} not found" in str(e)


def _unknown_block_message(slug: str, verb: str) -> str:
    """Operator-facing message when a format-valid slug has no live `blocks` row (WR-03).

    Threads the actual slug (the prior code re-invoked the validator with "" and returned
    the misleading *missing-arg* message).
    """
    return (
        f"'{slug}' is not in the live economy map (no such block row).\n"
        f"Check the block list, then retry {verb}."
    )


def _owner_only_refusal(verb: str) -> str:
    return (
        f"{verb} is owner-only. Only the verified operator can write to the live "
        f"economy map."
    )


def _validate_block_slug(slug: str, verb: str) -> tuple[str | None, str | None]:
    """Validate a block slug against the seven-block allowlist (D-05/D-10).

    Returns (slug, None) on success or (None, <typed error>) for 'unsorted' / unknown
    slugs — rejected at the boundary BEFORE any RPC body is built (threat T-10-08).
    """
    slug = (slug or "").strip()
    if not slug:
        return None, f"{verb} needs a <block_slug>."
    if slug not in _ECONOMY_MAP_BLOCK_SLUGS:
        allowed = ", ".join(sorted(_ECONOMY_MAP_BLOCK_SLUGS))
        return None, (
            f"'{slug}' is not a valid block slug (and 'unsorted' is not a write target).\n"
            f"Valid blocks: {allowed}"
        )
    return slug, None


# ─── Phase 35: owner-gated /translate <edition|slug> force-retranslate (D-05) ──
# The gato_brain-LOCAL edition-translation field order (load-bearing for source_hash /
# should_translate). MIRRORS the processor's _EDITION_ES_FIELDS (Plan 03) — but this is a
# self-contained copy; the processor's edition post-publish hook is NOT importable
# across containers and has no force param.
_EDITION_ES_FIELDS = ("title", "title_impact", "content_markdown", "content_markdown_impact")


def translate_edition_local(edition_id: int, *, force: bool = True) -> dict:
    """gato_brain-LOCAL edition translation (D-05): read the newsletters row for the
    operator-facing edition_number=edition_id, translate the four EN fields → _es,
    write them back (by UUID `id` PK) with the es stamps.

    This MIRRORS the processor's edition post-publish hook (Plan 03) but is a
    self-contained gato_brain function — the processor helper is NOT importable across
    containers and carries no `force` param. Editions live in the PUBLIC schema, so
    supabase-py .table('newsletters') is correct here (NOT economy_map / direct PostgREST).
    Editions have NO live_tension_es — this helper only ever writes the four newsletter _es
    fields + es_translated_at + es_source_hash and NEVER references live_tension_es.

    FAIL-LOUD: raises on a missing row / transport / structural failure (the /translate
    caller catches + reports). Gated by should_translate(..., force=force): with the
    /translate default force=True the stamp is overridden. Structural sanity mismatch →
    flag via _translate_alert, Spanish STILL written (flag-never-block, TRANS-04).

    CR-01: the READ filters edition_number (the operator-facing integer — newsletters.id
    is a UUID PK, so `.eq("id", <int>)` can never match and 22P02s in PostgREST).
    edition_number is NON-unique (the block_v1 A/B shadow + preview rows share it), so
    this mirrors /newsletter_unhold's disambiguation: drop shadow rows via
    _unhold_is_shadow, take the newest primary. NO `.single()` — it raises APIError on
    both zero and multiple rows; the not-found case must raise the typed RuntimeError
    the /translate handler maps to its operator nudge."""
    row_res = (
        supabase.table("newsletters")
        .select(
            "id,edition_number,title,title_impact,content_markdown,"
            "content_markdown_impact,es_translated_at,es_source_hash,data_snapshot"
        )
        .eq("edition_number", edition_id)
        .order("created_at", desc=True)
        .execute()
    )
    rows = getattr(row_res, "data", None) or []
    # Shadow rows (block_v1 A/B) share the edition_number by design — never the
    # /translate target. Newest primary wins (created_at desc from the read above).
    primaries = [r for r in rows if not _unhold_is_shadow(r)]
    if not primaries:
        raise RuntimeError(f"edition #{edition_id} not found")
    row = primaries[0]

    en_fields = {k: (row.get(k) or "") for k in _EDITION_ES_FIELDS}
    if not translation.should_translate(row, tuple(en_fields.values()), force):
        return {"status": "skipped", "edition_id": edition_id, "flagged": False}

    result = translation.translate_fields(en_fields, force=force, cfg={})
    flagged = any(not rep.get("ok", True) for rep in result["sanity"].values())
    if flagged:
        _translate_alert(
            f"[TRANSLATE] structural sanity flag on edition #{edition_id} — "
            f"Spanish saved anyway: {result['sanity']}"
        )

    es = result["es_fields"]
    supabase.table("newsletters").update(
        {
            "title_es": es.get("title", ""),
            "title_impact_es": es.get("title_impact", ""),
            "content_markdown_es": es.get("content_markdown", ""),
            "content_markdown_impact_es": es.get("content_markdown_impact", ""),
            "es_translated_at": _now_iso(),
            "es_source_hash": result["source_hash"],
        }
    ).eq("id", row["id"]).execute()  # CR-01: the WRITE targets the UUID PK, never the integer

    return {
        "status": "flagged" if flagged else "translated",
        "edition_id": edition_id,
        "flagged": flagged,
    }


def _current_published_version_id(slug: str) -> str | None:
    """Resolve a block slug → its current published body version id (blocks.
    current_body_version_id) for the /translate <slug> force-retranslate arm.
    Read-only; slug parameterized. Returns None when the block has no published body."""
    resp = _economy_map_get(
        "blocks",
        {"select": "current_body_version_id", "slug": f"eq.{slug}", "limit": "1"},
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map blocks read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    if not (isinstance(rows, list) and rows):
        return None
    return rows[0].get("current_body_version_id")


def handle_translate_command(parts: list[str], access_tier: str) -> str:
    """Owner-gated /translate <edition|slug>: force-retranslate ONE item (D-05).

    Owner-gate FIRST (T-35-10) — a non-owner is refused before any RPC/read. Then validate
    the argument BEFORE any work (V5, T-35-11): an integer is an edition number (the row
    must exist); anything else is a block slug validated against the seven-block frozenset
    (`_ECONOMY_MAP_BLOCK_SLUGS`). Both arms re-run the FULL pipeline with force=True
    (override the stamp): a slug → translate_block_after_publish(force=True) (still protects
    operator-authored live_tension_es, even under force); an edition → the gato_brain-LOCAL
    translate_edition_local(force=True) (editions have no live_tension_es). /translate-status
    is DEFERRED this phase — do NOT build a reporting subsystem."""
    if access_tier != "owner":
        return _owner_only_refusal("/translate")

    arg = parts[1].strip() if len(parts) > 1 and parts[1] else ""
    if not arg:
        return (
            "Usage: /translate <edition-number|block-slug>\n"
            "Force-retranslates one edition or one economy-map block to es-MX "
            "(overrides the skip-if-stamped guard)."
        )

    # An integer arg → edition number. Validate the row EXISTS before any translate.
    if arg.lstrip("-").isdigit():
        edition_id = int(arg)
        try:
            result = translate_edition_local(edition_id, force=True)
        except RuntimeError as e:
            if "not found" in str(e):
                return f"Edition #{edition_id} not found — nothing to translate."
            raise
        status = result.get("status", "?")
        flagged = " (structural sanity flagged — Spanish saved anyway)" if result.get("flagged") else ""
        return f"Edition #{edition_id}: {status}{flagged}."

    # Otherwise → a block slug. Validate against the seven-block roster BEFORE any RPC.
    slug, err = _validate_block_slug(arg, "/translate")
    if err:
        return err

    version_id = _current_published_version_id(slug)
    if not version_id:
        return (
            f"Block *{slug}* has no published body yet — publish one via /map-approve first, "
            f"then /translate {slug}."
        )
    result = translate_block_after_publish(version_id, slug, force=True)
    body_s = result.get("body_status", "?")
    meta_s = result.get("meta_status", "?")
    flagged = " (structural sanity flagged — Spanish saved anyway)" if result.get("flagged") else ""
    return f"Block *{slug}*: body {body_s}, meta {meta_s}{flagged}."


def handle_map_assign(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-assign <entry_id> <block_slug>: re-file an unsorted entry (CMD-05).

    Gate FIRST (D-09), then re-split parts[1] into the entry UUID + target slug, validating
    each. Calls reassign_timeline_entry which atomically copies the original under the named
    block (provenance preserved) and marks the original reassigned — so it leaves the
    /map-pending backlog immediately (D-04 SC1). The 'not unsorted / already reassigned'
    typed RAISE maps to a distinct already-actioned message; any other failure re-raises
    to the top-level fail-loud handler.
    """
    if access_tier != "owner":
        return _owner_only_refusal("/map-assign")
    raw = parts[1].strip() if len(parts) > 1 else ""
    args = raw.split()
    if len(args) < 2:
        return (
            "Usage: /map-assign <entry_id> <block_slug>\n"
            "The <entry_id> is the unsorted entry UUID from /map-pending; <block_slug> is "
            "the target block."
        )
    entry_raw, slug_raw = args[0], args[1]
    try:
        entry_id = str(uuid.UUID(entry_raw))
    except (ValueError, AttributeError, TypeError):
        return (
            f"'{entry_raw}' is not a valid entry id.\n"
            f"Usage: /map-assign <entry_id> <block_slug> (entry UUID from /map-pending)."
        )
    slug, err = _validate_block_slug(slug_raw, "/map-assign")
    if err:
        return err

    try:
        _economy_map_rpc(
            "reassign_timeline_entry",
            {"p_entry_id": entry_id, "p_block_slug": slug},
        )
    except Exception as e:
        if _RPC_NOT_UNSORTED in str(e):
            return (
                "That entry is no longer an unsorted, un-reassigned entry — it was already "
                "filed or reassigned. Run /map-pending to see what's still awaiting filing."
            )
        raise

    return (
        f"✅ Filed entry under *{slug}*.\n"
        f"It left the /map-pending unsorted backlog. The block page re-renders within ~60s."
    )


def handle_map_entry(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-entry <slug> <what_shifted> | <why_it_mattered>: manual drop (CMD-06).

    Gate FIRST (D-09). First token of parts[1] is the slug (validated); the rest splits on
    ' | ' — BOTH halves required (D-06). A missing delimiter or empty half returns the
    format usage hint (stateless single-shot, satisfies SC2's "prompts for"). Calls
    insert_manual_timeline_entry; the new append-only entry is dated today (CURRENT_DATE).
    """
    if access_tier != "owner":
        return _owner_only_refusal("/map-entry")
    raw = parts[1].strip() if len(parts) > 1 else ""
    head = raw.split(None, 1)
    usage = (
        "Usage: /map-entry <block_slug> <what_shifted> | <why_it_mattered>\n"
        "Both halves are required, separated by ' | '."
    )
    if len(head) < 2:
        return usage
    slug, err = _validate_block_slug(head[0], "/map-entry")
    if err:
        return err
    body = head[1]
    if _MAP_ENTRY_DELIM not in body:
        return usage
    what_shifted, why_it_mattered = body.split(_MAP_ENTRY_DELIM, 1)
    what_shifted = what_shifted.strip()
    why_it_mattered = why_it_mattered.strip()
    if not what_shifted or not why_it_mattered:
        return usage

    try:
        _economy_map_rpc(
            "insert_manual_timeline_entry",
            {
                "p_slug": slug,
                "p_what_shifted": what_shifted,
                "p_why_it_mattered": why_it_mattered,
            },
        )
    except Exception as e:
        if _rpc_block_not_found(slug, e):
            return _unknown_block_message(slug, "/map-entry")
        raise

    return (
        f"✅ Added a manual timeline entry under *{slug}*, dated today.\n"
        f"Append-only — it will be absorbed on the next synthesis pass."
    )


def handle_map_synth(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-synth <block_slug>: force re-synthesis NOW, ignoring N/T (CMD-07).

    Gate FIRST (D-09). Single token (slug, validated). BEFORE enqueuing, GET the block's
    open-draft state and REFUSE (do NOT enqueue) if one exists (D-02 — 'ignore N/T'
    bypasses ONLY the eligibility thresholds, never the one-open-draft / human-approval
    invariant). Otherwise enqueue via enqueue_synth_request and ack; the processor drain
    poller (Plan 03, schedule.every(30).seconds) turns the request into a draft shortly.
    """
    if access_tier != "owner":
        return _owner_only_refusal("/map-synth")
    raw = parts[1].strip() if len(parts) > 1 else ""
    slug_raw = raw.split()[0] if raw.split() else ""
    slug, err = _validate_block_slug(slug_raw, "/map-synth")
    if err:
        if not slug_raw:
            return "Usage: /map-synth <block_slug>"
        return err

    # Open-draft precondition (D-02): refuse — never bypass the open-draft invariant.
    resp = _economy_map_get(
        "block_body_versions",
        {
            "block_slug": f"eq.{slug}",
            "status": "eq.draft",
            "select": "id",
            "limit": "1",
        },
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"economy_map open-draft precondition read failed ({resp.status_code}): {resp.text}"
        )
    rows = resp.json()
    if isinstance(rows, list) and rows:
        return (
            f"*{slug}* already has a pending draft — approve or reject it first via "
            f"/map-pending. (A forced synth never bypasses the open-draft review gate.)"
        )

    _economy_map_rpc("enqueue_synth_request", {"p_slug": slug})
    return (
        f"✅ Queued a forced synthesis for *{slug}*.\n"
        f"Draft appears within ~30s; check /map-pending."
    )


def handle_map_tension(parts: list[str], access_tier: str) -> str:
    """Owner-gated /map-tension <block_slug> <text>: update the block's live_tension (CMD-08).

    Gate FIRST (D-09). First token of parts[1] is the slug (validated); the rest is the
    free-text tension (required — empty → usage hint). Calls set_block_live_tension; the
    'block not found' typed RAISE maps to the unknown-slug message. live_tension is the
    editorial framing reserved for humans, visible on the next block-page render.
    """
    if access_tier != "owner":
        return _owner_only_refusal("/map-tension")
    raw = parts[1].strip() if len(parts) > 1 else ""
    head = raw.split(None, 1)
    if not head:
        return "Usage: /map-tension <block_slug> <text>"
    slug, err = _validate_block_slug(head[0], "/map-tension")
    if err:
        return err
    text = head[1].strip() if len(head) > 1 else ""
    if not text:
        return (
            "Usage: /map-tension <block_slug> <text>\n"
            "Provide the live-tension framing text after the slug."
        )

    try:
        _economy_map_rpc("set_block_live_tension", {"p_slug": slug, "p_text": text})
    except Exception as e:
        if _rpc_block_not_found(slug, e):
            return _unknown_block_message(slug, "/map-tension")
        raise

    return (
        f"✅ Updated live tension for *{slug}*.\n"
        f"Visible on the next render of the block page (~60s)."
    )


def handle_map_command(message: str, access_tier: str = "free") -> str:
    """Dispatch /map-* commands to their handlers (mirrors handle_x_command, D-10).

    SYNC def returning a string; one top-level try/except Exception that logs and
    returns a human-readable failure string (fail-loud — a failure surfaces as
    "Command failed: <e>" rather than a false-empty state). The read commands
    (/map-status, /map-pending) are ungated GET-backed renderers (D-02a). The two write
    verbs (/map-approve, /map-reject) are owner-gated (access_tier == 'owner') BEFORE any
    RPC POST — the autonomy boundary (D-02). `access_tier` is threaded from the /chat
    dispatch (computed at ensure_user time); the DB cannot know who the Telegram caller is.
    """
    msg = message.strip()
    parts = msg.split(None, 1)
    cmd = parts[0].lower()

    try:
        if cmd == "/map-status":
            return handle_map_status()
        elif cmd == "/map-pending":
            return handle_map_pending()
        elif cmd == "/map-approve":
            return handle_map_approve(parts, access_tier)
        elif cmd == "/map-reject":
            return handle_map_reject(parts, access_tier)
        elif cmd == "/map-assign":
            return handle_map_assign(parts, access_tier)
        elif cmd == "/map-entry":
            return handle_map_entry(parts, access_tier)
        elif cmd == "/map-synth":
            return handle_map_synth(parts, access_tier)
        elif cmd == "/map-tension":
            return handle_map_tension(parts, access_tier)
        else:
            return (
                f"Unknown map command: {cmd}\n"
                f"Available: /map-status, /map-pending, /map-approve, /map-reject, "
                f"/map-assign, /map-entry, /map-synth, /map-tension"
            )
    except Exception as e:
        logger.error(f"Map command failed: {cmd} — {e}")
        return f"Command failed: {e}"


# ─── /newsletter_eval — owner-gated eval deep view (SURF-03) ──────────────────
#
# An on-demand render of any edition's pre-publish eval: per-dimension judge
# scores for ALL dims, bounded evidence + before/after voice exemplars for the
# FAILING dims, and the mechanical Layer-1 flags even on a `passed` verdict
# (P29 D-12). OWNER-GATED as a whole (D-12) — the view quotes UNPUBLISHED draft
# prose (judge evidence + exemplars) that must never land in a non-owner chat.
# All reads are LOCAL `.eq()`-only selects mirroring the semantics of
# docker/newsletter/edition_eval.py::read_evals_by_newsletter / read_eval_trend
# (services are self-contained — that module is NOT importable across containers).
# The `/newsletter_preview` handler's `.in_()` is the anti-pattern deliberately
# NOT copied here (EVAL-03 — supabase-py in-list is a silent-failure bug).

# The five exemplar-anchored voice dimensions + their per-dimension fail-below
# thresholds, mirrored VERBATIM from judge_loop.DEFAULT_CONFIG['thresholds']
# (not importable across containers). A dim FAILS when min(technical, impact) is
# below its threshold; `continuity == "n/a"` is excluded (no prior edition, D-05).
_EVAL_DIMENSIONS = ("continuity", "hedging_filler", "clickbait", "repeated_subtopics", "specificity")
_EVAL_FAIL_BELOW = {
    "continuity": 4,
    "hedging_filler": 3,
    "clickbait": 3,
    "repeated_subtopics": 3,
    "specificity": 3,
}
_EVAL_EXCERPT_MAX = 300  # bound each quoted evidence/exemplar (D-10)
_EVAL_PIPELINE_ORDER = ("single_pass", "block_v1")  # single_pass primary leads (D-05)
_EVAL_FAB_MAX_PER_KIND = 8  # bounded fabrication itemization in the detail view (calibration legibility)
_EVAL_TREND_MAX_LINES = 8  # ~8 recent editions (D-11)


def _eval_read_by_edition(supabase, edition_number) -> list:
    """All edition_evals rows for ONE edition — `.eq()` only (EVAL-03; mirrors
    read_evals_by_newsletter). Ordered pipeline_version then attempt so the detail
    formatter groups deterministically. NEVER `.in_()`."""
    result = (
        supabase.table("edition_evals")
        .select("*")
        .eq("edition_number", edition_number)
        .order("pipeline_version")
        .order("attempt")
        .execute()
    )
    return result.data or []


def _eval_read_latest_with_rows(supabase) -> list:
    """No-args target (D-09): the rows of the most-recent edition that HAS any
    edition_evals row (any status). Two ordered reads — the newest edition_number,
    then that edition's rows via `_eval_read_by_edition`. Returns [] when NO eval
    has ever run (the caller renders the explicit no-eval message). `.eq()` only."""
    latest = (
        supabase.table("edition_evals")
        .select("edition_number")
        .order("edition_number", desc=True)
        .limit(1)
        .execute()
    )
    data = latest.data or []
    if not data:
        return []
    return _eval_read_by_edition(supabase, data[0]["edition_number"])


def _eval_read_trend(supabase, pipeline_version, limit=_EVAL_TREND_MAX_LINES) -> list:
    """Recent verdict trend for ONE pipeline_version, newest edition first — `.eq()`-only
    (EVAL-03: NEVER `.in_()`). Also selects deterministic_flags so the trend line can show
    fab/unv/mech counts.

    WR-02: `limit` bounds the number of EDITIONS, not rows. Each (edition, pipeline_version)
    group is 2-4 rows (1 deterministic + 1-3 judge attempts), so a raw row `.limit(8)`
    under-covers (~2-4 editions, not the promised ~8) AND can cut a group at an arbitrary
    row — if a boundary edition's judge rows are truncated, only its deterministic `passed`
    survives and the trend renders `passed` for an edition the judge actually held. Two-stage
    eq-only read: (1) the most-recent `limit` DISTINCT edition_numbers for this
    pipeline_version, then (2) ALL rows for each of those editions (one small `.eq()` query
    per edition) so no group is ever partial. `.order("attempt", desc=True)` gives a
    deterministic within-group order."""
    ed_result = (
        supabase.table("edition_evals")
        .select("edition_number")
        .eq("pipeline_version", pipeline_version)
        .order("edition_number", desc=True)
        .execute()
    )
    recent_editions: list = []
    for r in (ed_result.data or []):
        en = r.get("edition_number")
        if en is None or en in recent_editions:
            continue
        recent_editions.append(en)
        if len(recent_editions) >= limit:
            break

    rows: list = []
    for en in recent_editions:
        result = (
            supabase.table("edition_evals")
            .select(
                "edition_number, pipeline_version, layer, attempt, eval_status, "
                "verdict, deterministic_flags, judge_scores, created_at"
            )
            .eq("pipeline_version", pipeline_version)
            .eq("edition_number", en)
            .order("attempt", desc=True)
            .execute()
        )
        rows.extend(result.data or [])
    return rows


def _eval_is_number(value) -> bool:
    """A real numeric score (int/float), excluding bool (an int subclass) and the
    string "n/a" continuity marker."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _eval_excerpt(text) -> str:
    """Single-line, bounded excerpt of quoted draft prose (D-10): collapse whitespace
    and cap at _EVAL_EXCERPT_MAX chars. NEVER logged — only ever returned inside the
    owner-gated response (T-30-LOG)."""
    return " ".join(str(text or "").split())[:_EVAL_EXCERPT_MAX]


def _eval_dim_scores(judge_scores: dict, dim: str):
    """(technical_score, impact_score) for one dimension out of the both-bodies judge
    schema; (None, None) when the shape is absent/partial (an error/empty row)."""
    tech = (((judge_scores or {}).get("technical") or {}).get(dim) or {}).get("score")
    impact = (((judge_scores or {}).get("impact") or {}).get(dim) or {}).get("score")
    return tech, impact


def _eval_worst_entry(judge_scores: dict, dim: str) -> dict:
    """The LOWER-scoring body's per-dimension entry — the offending body whose
    evidence/exemplar is rendered for a failing dim. Defensive to non-numeric scores
    (mirrors judge_loop._worst_body_entry)."""
    tech = ((judge_scores or {}).get("technical") or {}).get(dim) or {}
    impact = ((judge_scores or {}).get("impact") or {}).get(dim) or {}
    ts, is_ = tech.get("score"), impact.get("score")
    if _eval_is_number(ts) and _eval_is_number(is_):
        return tech if ts <= is_ else impact
    return tech if _eval_is_number(ts) else impact


def _eval_describe_mechanical(flag) -> str:
    """One-line render of a Layer-1 mechanical flag dict ('kind (version): detail').
    Defensive to unknown shapes; never raises (mirrors judge_loop._describe_mechanical,
    not importable across containers)."""
    if not isinstance(flag, dict):
        return str(flag)
    kind = flag.get("kind") or flag.get("type") or flag.get("check") or "mechanical"
    version = flag.get("version")
    detail = (flag.get("detail") or flag.get("message") or flag.get("reason")
              or flag.get("value") or flag.get("label") or "")
    head = f"{kind} ({version})" if version else str(kind)
    return f"{head}: {detail}".strip() if detail else head


def _format_eval_detail(eval_rows: list) -> str:
    """D-10 detail render for ONE edition's eval rows (grouped per pipeline_version):
    the verdict, a per-dimension score line for ALL five dims, and — for FAILING dims —
    the judge's quoted evidence + before/after exemplar (each bounded ~300 chars). The
    deterministic `mechanical` flags are ALWAYS listed, even on a `passed` verdict
    (P29 D-12). Passing dims stay score-only. Pure — reads the 045 `edition_evals` row
    shape verbatim, never fetches, never mutates."""
    if not eval_rows:
        return "No eval rows to render."
    edition = eval_rows[0].get("edition_number", "?")

    by_pv: dict = {}
    for row in eval_rows:
        by_pv.setdefault(row.get("pipeline_version"), []).append(row)
    ordered_pvs = [pv for pv in _EVAL_PIPELINE_ORDER if pv in by_pv]
    ordered_pvs += [pv for pv in by_pv if pv not in _EVAL_PIPELINE_ORDER]

    lines = [f"📋 Edition #{edition} — eval detail"]
    for pv in ordered_pvs:
        rows = by_pv[pv]
        det_rows = [r for r in rows if r.get("layer") == "deterministic"]
        judge_rows = [r for r in rows if r.get("layer") == "judge"]

        # WR-03: an `eval_status='error'` row carries NULL verdict + `{}` flags. Prefer OK rows
        # for scores/flags and surface the recorded error reason — an errored eval must never
        # render as clean scores / clean `mechanical flags: none`.
        error_rows = [r for r in rows if r.get("eval_status") == "error"]
        ok_det_rows = [r for r in det_rows if r.get("eval_status") == "ok"]

        # The final scored judge attempt (highest attempt with non-empty judge_scores), preferring
        # eval_status == "ok" so an error attempt never shadows a good earlier attempt's scores.
        ok_scored = [r for r in judge_rows if r.get("eval_status") == "ok" and (r.get("judge_scores") or {})]
        any_scored = [r for r in judge_rows if (r.get("judge_scores") or {})]
        scored = sorted(ok_scored or any_scored, key=lambda r: r.get("attempt", 0))
        final_judge = scored[-1] if scored else None

        # Verdict: prefer an OK judge-row verdict (the overall run_layer2 verdict), then any judge
        # verdict, then the deterministic verdict (a held_fabrication short-circuit never reaches
        # the judge). An error row's NULL verdict is skipped in favor of a real one (WR-03).
        verdict = None
        for r in judge_rows + det_rows:
            if r.get("eval_status") == "ok" and r.get("verdict"):
                verdict = r["verdict"]
                break
        if verdict is None:
            for r in judge_rows + det_rows:
                if r.get("verdict"):
                    verdict = r["verdict"]
                    break
        attempts_used = max((r.get("attempt", 0) for r in judge_rows), default=-1) + 1
        if attempts_used < 1:
            attempts_used = 1

        lines.append("")
        lines.append(f"▸ {pv} — verdict: {verdict or 'n/a'} (attempts: {attempts_used})")

        # WR-03: surface any eval error explicitly (bounded to 200 chars, T-30-LOG posture).
        if error_rows:
            err_text = str(error_rows[-1].get("error") or "unknown")[:200]
            lines.append(f"  ⚠ eval ERROR: {err_text}")

        if final_judge:
            js = final_judge.get("judge_scores") or {}
            for dim in _EVAL_DIMENSIONS:
                tech, impact = _eval_dim_scores(js, dim)
                lines.append(f"  {dim}: technical={tech} impact={impact}")
                if dim == "continuity" and (tech == "n/a" or impact == "n/a"):
                    continue  # D-05: continuity excluded on an empty corpus
                if not (_eval_is_number(tech) and _eval_is_number(impact)):
                    continue
                if min(tech, impact) < _EVAL_FAIL_BELOW[dim]:
                    entry = _eval_worst_entry(js, dim)
                    evidence = _eval_excerpt(entry.get("evidence"))
                    before = _eval_excerpt(entry.get("exemplar_before"))
                    after = _eval_excerpt(entry.get("exemplar_after"))
                    if evidence:
                        lines.append(f'    ⚠ evidence: "{evidence}"')
                    if before or after:
                        lines.append(f'    ✎ before: "{before}"')
                        lines.append(f'    ✎ after:  "{after}"')
        else:
            lines.append("  (no judge scores recorded — Layer-1 hold or eval error)")

        # Mechanical Layer-1 flags — ALWAYS listed, even on a passed verdict (P29 D-12).
        # WR-03: aggregate only OK deterministic rows; an error-only deterministic layer must NOT
        # render as "mechanical flags: none" (that reads as a clean gate run when it never ran).
        mech: list = []
        fab: list = []
        unv: list = []
        for r in ok_det_rows:
            df = r.get("deterministic_flags") or {}
            mech.extend(df.get("mechanical") or [])
            fab.extend(df.get("fabrication") or [])
            unv.extend(df.get("unverified") or [])
        det_errored = bool(det_rows) and not ok_det_rows
        if mech:
            lines.append(f"  mechanical flags ({len(mech)}):")
            for flag in mech:
                lines.append(f"    - {_eval_describe_mechanical(flag)}")
        elif det_errored:
            lines.append("  mechanical flags: (deterministic gate errored — unavailable)")
        else:
            lines.append("  mechanical flags: none")
        # Fabrication breakdown — itemized per kind so the weekly calibration check is
        # self-contained in Telegram. Values are flag identifiers (entity names, arXiv IDs,
        # URLs), never draft prose (T-30-LOG); each bounded to 60 chars, ≤_EVAL_FAB_MAX_PER_KIND
        # per kind with an explicit "+N more" so truncation is never silent.
        if fab:
            lines.append(f"  fabrication flags ({len(fab)}):")
            fab_by_kind: dict = {}
            for flag in fab:
                fab_by_kind.setdefault(str(flag.get("kind", "other")), []).append(flag)
            for kind, items in fab_by_kind.items():
                vals = []
                for f in items[:_EVAL_FAB_MAX_PER_KIND]:
                    v = next(
                        (f[k] for k in ("value", "id", "entity", "url", "repo", "stat", "detail") if f.get(k)),
                        "?",
                    )
                    vals.append(" ".join(str(v).split())[:60])
                extra = len(items) - _EVAL_FAB_MAX_PER_KIND
                suffix = f" … +{extra} more" if extra > 0 else ""
                lines.append(f"    - {kind} ({len(items)}): {', '.join(vals)}{suffix}")
            lines.append(f"  unverified: {len(unv)}")
        elif unv:
            lines.append(f"  fabrication: 0  unverified: {len(unv)}")

    return "\n".join(lines)


def _format_eval_trend(rows: list) -> str:
    """D-11 trend render: ONE line per (edition, pipeline_version) group across the
    supplied rows — `#<edition> <pipeline_version> <verdict> attempts=<n>
    fab=<n>/unv=<n>/mech=<n>` — newest edition first, capped at ~8 recent EDITIONS
    (WR-02: not raw lines — both pipeline_versions of a covered edition still render).
    Pure — never fetches, never mutates."""
    if not rows:
        return "No eval trend yet — no edition has been evaluated."

    groups: dict = {}
    for r in rows:
        groups.setdefault((r.get("edition_number"), r.get("pipeline_version")), []).append(r)

    def _edition_sort_key(key):
        ed = key[0]
        return ed if isinstance(ed, (int, float)) else -1

    ordered = sorted(groups.keys(), key=_edition_sort_key, reverse=True)
    lines = ["📈 Eval trend (recent editions)"]
    # WR-02: cap by distinct EDITIONS (not raw group lines) so up to _EVAL_TREND_MAX_LINES
    # recent editions render even when both pipeline_versions are present — a plain line cap
    # would show only ~4 editions once block_v1 rows land alongside single_pass.
    seen_editions: list = []
    for key in ordered:
        ed, pv = key
        if ed not in seen_editions:
            if len(seen_editions) >= _EVAL_TREND_MAX_LINES:
                break
            seen_editions.append(ed)
        grp = groups[key]
        verdict = None
        for r in grp:
            if r.get("layer") == "judge" and r.get("verdict"):
                verdict = r["verdict"]
                break
        if verdict is None:
            for r in grp:
                if r.get("verdict"):
                    verdict = r["verdict"]
                    break
        attempts_used = max(
            (r.get("attempt", 0) for r in grp if r.get("layer") == "judge"), default=-1
        ) + 1
        if attempts_used < 1:
            attempts_used = 1
        fab = unv = mech = 0
        for r in grp:
            df = r.get("deterministic_flags") or {}
            fab += len(df.get("fabrication") or [])
            unv += len(df.get("unverified") or [])
            mech += len(df.get("mechanical") or [])
        lines.append(
            f"  #{ed} {pv} {verdict or 'n/a'} "
            f"attempts={attempts_used} fab={fab}/unv={unv}/mech={mech}"
        )
    return "\n".join(lines)


def handle_newsletter_eval(message: str, access_tier: str = "free", supabase_client=None) -> str:
    """/newsletter_eval [<edition#> | trend] — owner-gated eval deep view (SURF-03).

    OWNER-GATED as a WHOLE (D-12): the view quotes UNPUBLISHED draft prose (judge
    evidence + before/after exemplars), so a non-owner caller gets an owner-only
    refusal BEFORE any eval read. No-args targets the latest edition that HAS eval
    rows (D-09); a bare `<edition#>` targets that edition; `trend` renders recent
    verdicts (D-11). All reads are LOCAL `.eq()`-only selects. One top-level
    try/except returns a human-readable failure string (fail-loud; mirrors
    handle_map_command). Logs LABELS/counts only — never the evidence/exemplar prose
    or a key (T-30-LOG)."""
    if access_tier != "owner":
        # T-31-07: refuse BEFORE any eval read — pre-publication prose must not leak.
        return (
            "🔒 /newsletter_eval is owner-only — it quotes unpublished draft prose "
            "(judge evidence + voice exemplars) that must not leave the owner chat."
        )
    sb = supabase_client if supabase_client is not None else supabase
    try:
        parts = message.strip().split()
        args = parts[1:]  # parts[0] == "/newsletter_eval"
        arg = args[0].lower() if args else ""

        if arg == "trend":
            rows: list = []
            for pv in _EVAL_PIPELINE_ORDER:
                rows.extend(_eval_read_trend(sb, pv, limit=8))
            logger.info("[NEWSLETTER-EVAL] trend view rows=%d", len(rows))
            return _format_eval_trend(rows)

        if arg and arg.lstrip("#").isdigit():
            # T-31-09: integer-parse the arg; a non-numeric arg falls through to the
            # latest view rather than raising.
            edition = int(arg.lstrip("#"))
            rows = _eval_read_by_edition(sb, edition)
            logger.info("[NEWSLETTER-EVAL] edition=%d rows=%d", edition, len(rows))
            if not rows:
                return f"No eval found for edition #{edition}."
            return _format_eval_detail(rows)

        # No-args (D-09): the latest edition that has any eval rows.
        rows = _eval_read_latest_with_rows(sb)
        logger.info("[NEWSLETTER-EVAL] latest-with-rows rows=%d", len(rows))
        if not rows:
            return "No eval has run for any edition yet."
        return _format_eval_detail(rows)
    except Exception as e:
        logger.error("[NEWSLETTER-EVAL] handler failed: %s", type(e).__name__, exc_info=True)
        return f"⚠ eval view failed: {e}"


# ─── /newsletter_unhold — owner-gated release of a held edition ───────────────
#
# The pre-enforce escape hatch: under `enforce=true` a false-positive fabrication
# hold silences the newsletter with no operator path to release it (the exact
# "silence" failure mode the project's core value names). Two-step by design —
# bare `/newsletter_unhold <edition#>` PREVIEWS (hold reason + labels/counts-only
# eval summary + confirm instruction, ZERO mutation); only the explicit `confirm`
# token performs the ONE targeted update {do_not_publish: false, status: 'draft',
# do_not_publish_reason: null} on the PRIMARY held row via `.eq("id", row_id)`
# (row id, NEVER edition number) — both processor publish guards then accept the
# row again with no processor change. The always-held block_v1 A/B shadow row
# (data_snapshot.ab_comparison truthy / "[BLOCK PIPELINE A/B]" title) is held BY
# DESIGN and structurally excluded from release. `.eq()`-only reads (EVAL-03 —
# the /newsletter_preview `.in_()` is the anti-pattern deliberately NOT copied).
# Logs `[UNHOLD]` with edition + row id only — never the reason text (T-30-LOG).

_UNHOLD_SHADOW_TITLE_PREFIX = "[BLOCK PIPELINE A/B]"
_UNHOLD_REASON_MAX = 400  # bound the surfaced do_not_publish_reason in the preview


def _unhold_is_shadow(row) -> bool:
    """True when a newsletters row is the always-held block_v1 A/B shadow —
    NEVER releasable. Belt-and-suspenders: data_snapshot.ab_comparison truthy OR
    the title prefix. `data_snapshot` may arrive as a dict, a JSON string, or
    None — never raises; on a string, fall back to the title-prefix check only."""
    snap = (row or {}).get("data_snapshot")
    if isinstance(snap, dict) and snap.get("ab_comparison"):
        return True
    title = str((row or {}).get("title") or "")
    return title.startswith(_UNHOLD_SHADOW_TITLE_PREFIX)


def handle_newsletter_unhold(message: str, access_tier: str = "free", supabase_client=None) -> str:
    """/newsletter_unhold <edition#> [confirm] — owner-gated release of a HELD edition.

    Two-step confirm by design: releasing OVERRIDES an automated fabrication/voice
    verdict, so the bare form only PREVIEWS (hold reason + eval flag summary +
    the exact confirm command) and mutates nothing; `confirm` re-runs the same
    lookup and performs the one targeted release update by row id. The block_v1
    A/B shadow row is held BY DESIGN and is never selected for release
    (`_unhold_is_shadow`). Owner-gated as a whole (T-UNH-01): a non-owner caller
    is refused BEFORE any database read."""
    if access_tier != "owner":
        # T-UNH-01: refuse BEFORE any read/write — releasing a hold is owner-only.
        return (
            "🔒 /newsletter_unhold is owner-only — it releases a held edition "
            "past the fabrication gate."
        )
    sb = supabase_client if supabase_client is not None else supabase
    try:
        parts = message.strip().split()
        args = parts[1:]  # parts[0] == "/newsletter_unhold"
        if not args or not args[0].lstrip("#").isdigit():
            return "Usage: /newsletter_unhold <edition#> [confirm]"
        edition = int(args[0].lstrip("#"))
        confirm = len(args) > 1 and args[1].lower() == "confirm"

        result = (
            sb.table("newsletters")
            .select(
                "id, edition_number, status, title, do_not_publish, "
                "do_not_publish_reason, data_snapshot, created_at"
            )
            .eq("edition_number", edition)
            .execute()
        )
        rows = result.data or []
        if not rows:
            return f"Edition #{edition} not found — no newsletters row has that edition number."

        def _is_held(r) -> bool:
            return bool(r.get("do_not_publish")) or r.get("status") == "held"

        primaries = [r for r in rows if not _unhold_is_shadow(r)]
        held_primaries = [r for r in primaries if _is_held(r)]
        held_shadows = [r for r in rows if _unhold_is_shadow(r) and _is_held(r)]

        if not held_primaries:
            if not primaries:
                # Only shadow rows exist for this edition.
                return (
                    f"Edition #{edition}: the only row is the block_v1 A/B shadow, "
                    f"which is held by design — not releasable. Nothing to unhold."
                )
            status_line = "; ".join(
                f"row {r.get('id')} status={r.get('status')}" for r in primaries
            )
            msg = f"Edition #{edition} found but not held ({status_line}) — nothing to release."
            if held_shadows:
                msg += (
                    " The only held row is the block_v1 A/B shadow — "
                    "held by design, not releasable."
                )
            return msg

        # Multiple held primaries (regenerated editions): target the NEWEST by created_at.
        held_primaries.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        target = held_primaries[0]
        row_id = target.get("id")
        multi_note = (
            f"\n({len(held_primaries)} held primary rows — targeting the newest, id {row_id})"
            if len(held_primaries) > 1 else ""
        )

        if confirm:
            sb.table("newsletters").update(
                {"do_not_publish": False, "status": "draft", "do_not_publish_reason": None}
            ).eq("id", row_id).execute()
            # T-30-LOG: edition + row id only — never the reason text.
            logger.info("[UNHOLD] released edition=%s row_id=%s", edition, row_id)
            return (
                f"✅ Edition #{edition} released (row {row_id}).{multi_note}\n"
                f"do_not_publish cleared and status restored to 'draft' — "
                f"Monday auto-publish and manual publish will now accept it."
            )

        # PREVIEW (zero mutation): hold reason + labels/counts-only eval summary.
        reason = " ".join(str(target.get("do_not_publish_reason") or "").split())
        reason = reason[:_UNHOLD_REASON_MAX] or "(no hold reason recorded)"
        eval_rows = _eval_read_by_edition(sb, edition)
        if eval_rows:
            eval_summary = _format_eval_trend(eval_rows)
        else:
            eval_summary = "No eval rows recorded for this edition."
        logger.info("[UNHOLD] preview edition=%s row_id=%s", edition, row_id)
        return (
            f"⏸ Edition #{edition} is HELD (row {row_id}, status: {target.get('status')})."
            f"{multi_note}\n\n"
            f"Hold reason: {reason}\n\n"
            f"Eval summary:\n{eval_summary}\n\n"
            f"This is a PREVIEW — nothing was changed.\n"
            f"To release past the gate, send: /newsletter_unhold {edition} confirm"
        )
    except Exception as e:
        logger.error("[UNHOLD] handler failed: %s", type(e).__name__, exc_info=True)
        return f"⚠ unhold failed: {e}"


# ─── /newsletter_promote — owner-gated block A/B shadow → public edition ─────
#
# BRIDGE-SCOPE command (quick 260706-lim, operator-locked 2026-07-06): promotes
# the weekly block-pipeline A/B shadow row to the public edition series and
# supersedes the single-pass primary — replacing the manual SQL promotion
# workflow that missed the migration-046 do_not_publish COLUMN and blocked
# edition #34's auto-publish on 2026-07-06. Designed to be RETIRED at the
# `block_pipeline.enabled=true` cut-over (target 2026-08-01). The DEFINITIVE
# shadow-marker inventory (6 markers) + cut-over criteria + the content_telegram
# limitation live in migration 047's header (the operator's durable record).
# Two-step by design — the bare form PREVIEWS (zero mutation, zero rpc); only
# the explicit `confirm` token calls the ATOMIC promote_block_edition RPC
# (migration 047): all mutations in ONE plpgsql transaction, any validation
# raise rolls the WHOLE thing back. `.eq()`-only reads (EVAL-03 — never
# `.in_()`). Logs `[PROMOTE]` with ids/edition numbers ONLY — never draft
# prose or reason text (T-30-LOG).

def handle_newsletter_promote(message: str, access_tier: str = "free", supabase_client=None) -> str:
    """/newsletter_promote <edition#> [confirm] — owner-gated promotion of the
    block-pipeline A/B shadow row to the public edition series.

    BRIDGE SCOPE: retired at the `block_pipeline.enabled=true` cut-over — see
    migration 047's header for the definitive shadow-marker inventory and the
    cut-over criteria. Bare form previews (nothing changes); `confirm` calls
    the atomic promote_block_edition RPC. Owner-gated as a whole: a non-owner
    caller is refused BEFORE any database read (mirrors T-UNH-01)."""
    if access_tier != "owner":
        # T-PROM-01: refuse BEFORE any read/write — promotion mutates two rows.
        return (
            "🔒 /newsletter_promote is owner-only — it promotes the block A/B "
            "row to a public edition and supersedes the single-pass primary."
        )
    sb = supabase_client if supabase_client is not None else supabase
    try:
        parts = message.strip().split()
        args = parts[1:]  # parts[0] == "/newsletter_promote"
        if not args or not args[0].lstrip("#").isdigit():
            return "Usage: /newsletter_promote <edition#> [confirm]"
        edition = int(args[0].lstrip("#"))
        confirm = len(args) > 1 and args[1].lower() == "confirm"

        result = (
            sb.table("newsletters")
            .select(
                "id, edition_number, status, title, do_not_publish, "
                "data_snapshot, created_at"
            )
            .eq("edition_number", edition)
            .execute()
        )
        rows = result.data or []
        if not rows:
            return f"Edition #{edition} not found — no newsletters row has that edition number."

        shadows = [r for r in rows if _unhold_is_shadow(r)]
        primaries = [r for r in rows if not _unhold_is_shadow(r)]

        if not shadows:
            # "Already promoted" detection: a primary whose data_snapshot carries
            # superseded_by means the shadow WAS promoted (its edition_number moved
            # to the public series) — say so, not an anonymous "no shadow".
            for r in primaries:
                snap = r.get("data_snapshot")
                if isinstance(snap, dict) and snap.get("superseded_by"):
                    return (
                        f"Edition #{edition}: no shadow row remains — its block A/B "
                        f"shadow was already promoted (this primary, row {r.get('id')}, "
                        f"is superseded by {snap['superseded_by']}). Nothing to promote."
                    )
            return (
                f"Edition #{edition}: no shadow row found — no block-pipeline A/B "
                f"row exists for this edition. Nothing to promote."
            )
        if not primaries:
            return (
                f"Edition #{edition}: no primary sibling found — only the A/B shadow "
                f"row exists, so there is no single-pass draft to supersede. "
                f"Promotion needs both rows; nothing was changed."
            )

        # Multiple candidates (regenerated editions): target the newest by created_at
        # (mirrors the unhold multi-row posture).
        shadows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        primaries.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        shadow_id = shadows[0].get("id")
        primary_id = primaries[0].get("id")

        # Suggested public number = max published edition_number + 1.
        pub = (
            sb.table("newsletters")
            .select("edition_number")
            .eq("status", "published")
            .order("edition_number", desc=True)
            .limit(1)
            .execute()
        )
        pub_rows = pub.data or []
        max_published = pub_rows[0].get("edition_number") if pub_rows else 0
        suggested = int(max_published or 0) + 1

        if confirm:
            try:
                rpc_result = sb.rpc(
                    "promote_block_edition",
                    {
                        "p_shadow_id": shadow_id,
                        "p_primary_id": primary_id,
                        "p_new_edition_number": suggested,
                        "p_reason": "promoted via /newsletter_promote by operator",
                    },
                ).execute()
            except Exception as rpc_err:
                # The RPC is ATOMIC (one plpgsql transaction) — any validation
                # raise rolled the WHOLE thing back; that atomicity is the entire
                # point of the RPC. Surface the error verbatim, fail loud.
                logger.error(
                    "[PROMOTE] rpc failed: %s", type(rpc_err).__name__, exc_info=True
                )
                return (
                    f"⚠ promote failed: {rpc_err}\n"
                    f"NOTHING was mutated — promote_block_edition is atomic; the "
                    f"raise rolled the whole transaction back."
                )
            summary = rpc_result.data if isinstance(rpc_result.data, dict) else {}
            new_number = summary.get("new_edition_number", suggested)
            # T-30-LOG: ids/edition numbers only — never draft prose or reason text.
            logger.info(
                "[PROMOTE] promoted edition=%s shadow=%s primary=%s new_number=%s",
                edition, shadow_id, primary_id, new_number,
            )
            return (
                f"✅ Promoted: block A/B row {summary.get('shadow_id', shadow_id)} is now "
                f"public edition #{new_number} (status: draft, do_not_publish cleared).\n"
                f"Single-pass primary {summary.get('primary_id', primary_id)} is now "
                f"status: {summary.get('primary_status', 'held')} (superseded).\n\n"
                f"Next step: review, then send /newsletter_publish to distribute."
            )

        # PREVIEW (bare form — mutates NOTHING, calls NO rpc).
        eval_result = (
            sb.table("edition_evals")
            .select("layer, attempt, eval_status, verdict")
            .eq("newsletter_id", shadow_id)
            .execute()
        )
        eval_rows = eval_result.data or []
        if eval_rows:
            # Labels/verdicts only (T-PROM-04) — mirrors the trend formatter style,
            # never draft prose.
            eval_summary = "\n".join(
                f"  {r.get('layer', '?')} attempt={r.get('attempt', 0)} "
                f"{r.get('verdict') or r.get('eval_status') or 'n/a'}"
                for r in eval_rows
            )
        else:
            eval_summary = "⚠ no eval recorded for this row"
        logger.info(
            "[PROMOTE] preview edition=%s shadow=%s primary=%s suggested=%s",
            edition, shadow_id, primary_id, suggested,
        )
        return (
            f"📋 Promote preview — edition #{edition} (block A/B → public series)\n\n"
            f"Shadow row (will become public edition #{suggested}, status draft): {shadow_id}\n"
            f"Primary row (will flip to held, superseded): {primary_id}\n"
            f"Suggested public edition number: {suggested} (max published {max_published} + 1)\n\n"
            f"Eval verdict(s) for the shadow row:\n{eval_summary}\n\n"
            f"This is a PREVIEW — nothing was changed.\n"
            f"To promote atomically, send: /newsletter_promote {edition} confirm"
        )
    except Exception as e:
        logger.error("[PROMOTE] handler failed: %s", type(e).__name__, exc_info=True)
        return f"⚠ promote failed: {e}"


# ─── /editorial_* — operator editorial direction (punto 14, quick 260930-i0y) ─
# The second source of editorial_direction: operator-authored, with a verbatim
# restrictions field that reaches the writer prompt once the writer-side merge
# deploys post-R1-Q (docs/editorial-direction-plan.md). Owner-gated as a whole —
# refused BEFORE any DB read (the T-UNH-01 posture). Content arrives as PROSE
# (regla 16-sep: no markup); optional per-line markers are parsed leniently.
# Structure lives in migration 056 (append-only trigger + RPCs); this surface
# owns only the copy (dictamen 2026-05-26).

def _parse_editorial_set(text: str) -> dict:
    """Lenient marker parse. Lines starting with ANGLE:/TARGET:/RESTRICTION:/
    EMPHASIZE:/AVOID:/DOC: are structured; everything else is thesis_context.
    Without ANGLE:, the first non-marker line becomes the angle."""
    fields = {"chosen_angle": "", "thesis_context": [], "restrictions": [],
              "clusters_to_emphasize": [], "clusters_to_avoid": [],
              "reference_document_ids": [], "target_cycle_date": None}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("ANGLE:"):
            fields["chosen_angle"] = line[6:].strip()
        elif upper.startswith("TARGET:"):
            fields["target_cycle_date"] = line[7:].strip() or None
        elif upper.startswith("RESTRICTION:"):
            fields["restrictions"].append(line[12:].strip())
        elif upper.startswith("EMPHASIZE:"):
            fields["clusters_to_emphasize"].extend(
                p.strip() for p in line[10:].split(",") if p.strip())
        elif upper.startswith("AVOID:"):
            fields["clusters_to_avoid"].extend(
                p.strip() for p in line[6:].split(",") if p.strip())
        elif upper.startswith("DOC:"):
            fields["reference_document_ids"].append(line[4:].strip())
        elif not fields["chosen_angle"]:
            fields["chosen_angle"] = line
        else:
            fields["thesis_context"].append(line)
    fields["thesis_context"] = "\n".join(fields["thesis_context"]) or None
    return fields


def handle_editorial_command(message: str, access_tier: str = "free", supabase_client=None) -> str:
    """/editorial_set <prose> | /editorial_show | /editorial_cancel <id-prefix>."""
    if access_tier != "owner":
        return "🔒 /editorial_* is owner-only — it directs what the newsletter writes about."
    sb = supabase_client if supabase_client is not None else supabase
    try:
        stripped = message.strip()
        cmd = stripped.split(None, 1)[0].lower()
        rest = stripped[len(cmd):].strip()

        if cmd == "/editorial_show":
            rows = (sb.table("editorial_directives")
                    .select("id, created_at, status, chosen_angle, target_cycle_date, restrictions")
                    .eq("status", "pending").order("created_at").execute().data or [])
            if not rows:
                return ("📭 No pending editorial directives.\n"
                        "Create one with /editorial_set — first line (or ANGLE:) is the "
                        "angle; optional lines: TARGET: YYYY-MM-DD, RESTRICTION: …, "
                        "EMPHASIZE: a, b, AVOID: a, b, DOC: <documents uuid>.")
            out = ["🧭 Pending editorial directives:"]
            for r in rows:
                out.append(
                    f"\n• {r['id'][:8]} — target {r.get('target_cycle_date') or 'next cycle'}"
                    f" (created {str(r.get('created_at'))[:10]})\n"
                    f"  angle: {r.get('chosen_angle', '')[:160]}\n"
                    f"  restrictions: {len(r.get('restrictions') or [])}"
                )
            out.append("\nCancel with /editorial_cancel <id-prefix>. The next generation "
                       "cycle attaches the matching directive to the writer input.")
            return "\n".join(out)

        if cmd == "/editorial_cancel":
            prefix = rest.split()[0] if rest else ""
            if len(prefix) < 4:
                return "Usage: /editorial_cancel <id-prefix ≥4 chars> (see /editorial_show)"
            rows = (sb.table("editorial_directives").select("id, chosen_angle")
                    .eq("status", "pending").execute().data or [])
            matches = [r for r in rows if r["id"].startswith(prefix.lower())]
            if len(matches) != 1:
                return f"⚠ id-prefix '{prefix}' matches {len(matches)} pending directive(s) — need exactly 1."
            sb.rpc("cancel_editorial_directive", {"p_directive_id": matches[0]["id"]}).execute()
            return f"🗑 Cancelled directive {matches[0]['id'][:8]}: {matches[0]['chosen_angle'][:120]}"

        if cmd == "/editorial_set":
            if not rest:
                return ("Usage: /editorial_set <prose>\n"
                        "First line (or ANGLE:) = the editorial angle. Optional lines:\n"
                        "TARGET: YYYY-MM-DD (Friday generation date; omit = next cycle)\n"
                        "RESTRICTION: <verbatim editorial restriction> (one per line)\n"
                        "EMPHASIZE: a, b · AVOID: a, b · DOC: <documents uuid>\n"
                        "Everything else becomes the thesis context, verbatim.")
            fields = _parse_editorial_set(rest)
            if not fields["chosen_angle"]:
                return "⚠ No angle found — first line or ANGLE: must state the editorial angle."
            row = {k: v for k, v in fields.items() if v not in (None, [], "")}
            inserted = sb.table("editorial_directives").insert(row).execute()
            new = (inserted.data or [{}])[0]
            return (
                f"✅ Editorial directive {str(new.get('id', ''))[:8]} created "
                f"(target: {fields.get('target_cycle_date') or 'next cycle'}).\n"
                f"angle: {fields['chosen_angle'][:160]}\n"
                f"restrictions: {len(fields['restrictions'])} · emphasize: "
                f"{len(fields['clusters_to_emphasize'])} · avoid: {len(fields['clusters_to_avoid'])}\n\n"
                f"The writer merge is frozen until R1-Q lifts (Oct 9) — directives are "
                f"attached to writer input now but first take effect for the Oct 16 cycle."
            )

        return "Unknown editorial command. Use /editorial_set, /editorial_show, /editorial_cancel."
    except Exception as e:
        logger.error("[EDITORIAL] handler failed: %s", type(e).__name__, exc_info=True)
        return f"⚠ editorial command failed: {e}"


# ─── Agent Wallet Summary ─────────────────────────────────────────

def _resolve_api_key(authorization: str | None) -> dict | None:
    """Look up agent_api_keys row from Bearer token. Returns None on miss."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:].strip()
    if not token:
        return None
    try:
        result = supabase.table("agent_api_keys").select("*").eq("api_key", token).limit(1).execute()
        return result.data[0] if result.data else None
    except Exception:
        return None


def _parse_period(period: str | None, from_date: str | None, to_date: str | None):
    """Return (start_dt, end_dt, label) or raise HTTPException(400)."""
    now = datetime.now(timezone.utc)
    if from_date and to_date:
        try:
            start = datetime.fromisoformat(from_date).replace(tzinfo=timezone.utc)
            end = datetime.fromisoformat(to_date).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(400, "Invalid date format. Use YYYY-MM-DD.")
        return start, end, f"{from_date}_to_{to_date}"

    mapping = {"1d": 1, "7d": 7, "30d": 30}
    if period not in mapping:
        raise HTTPException(400, f"Invalid period '{period}'. Use 1d, 7d, 30d, or from/to date params.")
    days = mapping[period]
    start = now - timedelta(days=days)
    return start, now, period


@app.get("/v1/proxy/wallet/{agent_name}/summary")
async def wallet_summary(
    agent_name: str,
    period: str = Query("7d"),
    from_date: str | None = Query(None, alias="from"),
    to_date: str | None = Query(None, alias="to"),
    authorization: str | None = Header(None),
):
    """Agent self-awareness: spending summary for a given period."""
    # ── Auth ──
    key_row = _resolve_api_key(authorization)
    if not key_row:
        raise HTTPException(401, "Missing or invalid API key")

    if not key_row["is_admin"] and key_row["agent_name"] != agent_name:
        raise HTTPException(403, "Agents can only view their own wallet")

    # ── Agent exists? ──
    wallet_res = supabase.table("agent_wallets_v2").select("*").eq("agent_name", agent_name).limit(1).execute()
    if not wallet_res.data:
        raise HTTPException(404, f"Agent '{agent_name}' not found")
    wallet = wallet_res.data[0]

    # ── Period ──
    start_dt, end_dt, period_label = _parse_period(period, from_date, to_date)
    iso_start = start_dt.isoformat()
    iso_end = end_dt.isoformat()

    # ── Spend in period (from wallet_transactions v2) ──
    txns = (
        supabase.table("wallet_transactions")
        .select("amount_sats")
        .eq("agent_name", agent_name)
        .eq("transaction_type", "llm_call")
        .gte("created_at", iso_start)
        .lte("created_at", iso_end)
        .execute()
    )
    spent_sats = sum(t["amount_sats"] for t in (txns.data or []))

    # ── LLM call log stats in period ──
    calls_data = (
        supabase.table("llm_call_log")
        .select("model, task_type, estimated_cost")
        .eq("agent_name", agent_name)
        .gte("created_at", iso_start)
        .lte("created_at", iso_end)
        .execute()
    )
    rows = calls_data.data or []
    total_calls = len(rows)
    total_cost_usd = sum(r.get("estimated_cost", 0) or 0 for r in rows)
    spent_usd_cents = round(total_cost_usd * 100)

    # Models breakdown
    models_used: dict[str, int] = {}
    for r in rows:
        m = r.get("model", "unknown")
        models_used[m] = models_used.get(m, 0) + 1

    # Task type breakdown
    top_task_types: dict[str, int] = {}
    for r in rows:
        tt = r.get("task_type")
        if tt:
            top_task_types[tt] = top_task_types.get(tt, 0) + 1

    avg_cost = spent_sats // total_calls if total_calls > 0 else 0

    # ── Balance USD (approximate: use total_cost_usd ratio) ──
    # Approximate balance in USD cents from the sats/usd ratio in this period
    if spent_sats > 0 and spent_usd_cents > 0:
        sats_per_cent = spent_sats / spent_usd_cents
        balance_usd_cents = round(wallet["balance_sats"] / sats_per_cent) if sats_per_cent > 0 else 0
    else:
        balance_usd_cents = 0

    # ── Spending cap ──
    cap_res = supabase.table("agent_spending_caps").select("*").eq("agent_name", agent_name).limit(1).execute()
    cap_row = (cap_res.data or [None])[0]
    spending_cap_sats = cap_row["cap_sats"] if cap_row else 0
    spending_cap_window = cap_row["window"] if cap_row else "daily"

    budget_util = round((spent_sats / spending_cap_sats) * 100, 1) if spending_cap_sats > 0 else 0.0

    # ── Governance events in period ──
    gov_res = (
        supabase.table("governance_events")
        .select("id", count="exact")
        .eq("agent_name", agent_name)
        .gte("created_at", iso_start)
        .lte("created_at", iso_end)
        .execute()
    )
    governance_count = gov_res.count if gov_res.count is not None else 0

    # Cap hits in period
    cap_res2 = (
        supabase.table("governance_events")
        .select("id", count="exact")
        .eq("agent_name", agent_name)
        .eq("event_type", "cap_hit")
        .gte("created_at", iso_start)
        .lte("created_at", iso_end)
        .execute()
    )
    cap_hits = cap_res2.count if cap_res2.count is not None else 0

    # ── Trend vs previous period ──
    period_length = end_dt - start_dt
    prev_start = start_dt - period_length
    prev_end = start_dt
    prev_txns = (
        supabase.table("wallet_transactions")
        .select("amount_sats")
        .eq("agent_name", agent_name)
        .eq("transaction_type", "llm_call")
        .gte("created_at", prev_start.isoformat())
        .lt("created_at", prev_end.isoformat())
        .execute()
    )
    prev_spent = sum(t["amount_sats"] for t in (prev_txns.data or []))
    if prev_spent > 0:
        pct_change = round(((spent_sats - prev_spent) / prev_spent) * 100)
        if pct_change >= 0:
            trend = f"up_{pct_change}pct"
        else:
            trend = f"down_{abs(pct_change)}pct"
    elif spent_sats > 0:
        trend = "new_activity"
    else:
        trend = "flat"

    return {
        "agent": agent_name,
        "period": period_label,
        "balance_sats": wallet["balance_sats"],
        "balance_usd_cents": balance_usd_cents,
        "spent_sats": spent_sats,
        "spent_usd_cents": spent_usd_cents,
        "calls": total_calls,
        "avg_cost_per_call_sats": avg_cost,
        "models_used": models_used,
        "budget_utilization_pct": budget_util,
        "spending_cap_sats": spending_cap_sats,
        "spending_cap_window": spending_cap_window,
        "cap_hits_in_period": cap_hits,
        "governance_events_in_period": governance_count,
        "trend_vs_previous_period": trend,
        "top_task_types": top_task_types if top_task_types else None,
    }


_GATO_BRAIN_SECRET = os.getenv("GATO_BRAIN_SECRET", "")


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, x_gato_secret: str = Header(None, alias="X-Gato-Secret")):
    """Main chat endpoint — session management, rate limiting, response generation."""
    if not _GATO_BRAIN_SECRET or not x_gato_secret or not hmac.compare_digest(_GATO_BRAIN_SECRET, x_gato_secret):
        raise HTTPException(status_code=401, detail="Unauthorized")
    start = time.time()

    # 1. Ensure user exists, get tier
    user = ensure_user(req.user_id)
    access_tier = user.get("access_tier") or "free"

    # 2. Rate limit check
    limit_msg = check_rate_limit(req.user_id, access_tier)
    if limit_msg:
        return ChatResponse(
            response=limit_msg,
            session_id="",
            intent="RATE_LIMITED",
            metadata={"access_tier": access_tier},
        )

    # 2b. Quick command-list trigger
    _msg_lower = req.message.strip().lower()
    if _msg_lower in ("commands", "help", "menu", "what can you do", "que puedes hacer", "/commands", "/help", "/start"):
        return ChatResponse(
            response=(
                # Only commands gato_brain really handles (2026-12-01): the old list mixed in
                # ~30 OpenClaw skill commands, unused since July and gone with OpenClaw.
                "📡 AgentPulse Commands\n\n"
                "📰 NEWSLETTER\n"
                "/newsletter_preview — Put the latest draft on the web (no send)\n"
                "/newsletter_eval [n|trend] — Eval scores & voice exemplars\n"
                "/newsletter_unhold [n] — Release a held edition\n"
                "/newsletter_promote [n] — Promote block A/B row to public edition\n"
                "/translate [edition|slug] — Force re-translation (ES)\n"
                "/editorial_set [prose] — Direct next edition's angle\n"
                "/editorial_show — Pending editorial directives\n"
                "/editorial_cancel [id] — Cancel a directive\n\n"
                "🗺 ECONOMY MAP\n"
                "/map-status · /map-pending — State & drafts awaiting approval\n"
                "/map-approve [id] · /map-reject [id] — Decide a draft\n"
                "/map-assign · /map-entry · /map-synth · /map-tension — Edit the map\n\n"
                "🐦 X DISTRIBUTION\n"
                "/x-plan — Today's X candidates\n"
                "/x-approve [nums] · /x-reject [nums] — Decide (e.g. 1,3)\n"
                "/x-edit [num] · /x-draft [num] [text] — View / replace a draft\n"
                "/x-posted — Posted today · /x-budget — X API spend\n"
                "/x-watch · /x-unwatch · /x-watchlist — Watchlist\n"
                "/x-arc · /x-arc-set [title] — Editorial arc\n\n"
                "⚙️ OPS\n"
                "/cto status · logs [svc] · git · search [q] · db · spend\n"
                "/economics — Weekly pipeline cost report\n\n"
                "Anything else: just write — Gato answers from the corpus."
            ),
            session_id="",
            intent="COMMANDS",
            metadata={},
        )

    # 2c-0. A1 (2026-12-01): owner gate for the privileged commands that had none —
    # /x-* (approve/edit/reject posts for the brand's X account), /newsletter_preview
    # (changes a draft's status) and /economics (internal costs). Gato only forwards the
    # owner since the same day; this is the second layer if anything else reaches /chat.
    if access_tier != "owner" and _msg_lower.startswith(("/x-", "/newsletter_preview", "/economics")):
        return ChatResponse(
            response="🔒 This command is owner-only.",
            session_id="",
            intent="OWNER_ONLY",
            metadata={"access_tier": access_tier},
        )

    # 2c-1. Economics report — run on demand, dry-run only
    if _msg_lower == "/economics":
        econ_response = _run_economics_report()
        return ChatResponse(
            response=econ_response,
            session_id="",
            intent="ECONOMICS_COMMAND",
            metadata={},
        )

    # 2c-2. Newsletter preview — set to preview status (visible on web, not distributed)
    if _msg_lower.startswith("/newsletter_preview"):
        try:
            draft = supabase.table("newsletters")\
                .select("id, edition_number")\
                .in_("status", ["draft", "pending"])\
                .order("created_at", desc=True)\
                .limit(1)\
                .execute()
            if not draft.data:
                preview_resp = "No draft newsletter found to preview."
            else:
                nl = draft.data[0]
                supabase.table("newsletters").update({"status": "preview"}).eq("id", nl["id"]).execute()
                edition = nl.get("edition_number", "?")
                preview_resp = (
                    f"📰 Newsletter #{edition} is now in preview mode.\n\n"
                    f"View it on the web before publishing.\n"
                    f"Send /newsletter_publish when ready to distribute."
                )
        except Exception as e:
            preview_resp = f"Preview failed: {e}"
        return ChatResponse(
            response=preview_resp,
            session_id="",
            intent="NEWSLETTER_COMMAND",
            metadata={},
        )

    # 2c-3. Newsletter eval deep view — owner-gated (quotes UNPUBLISHED draft prose:
    # judge evidence + voice exemplars), dispatched BEFORE the intent router.
    # `access_tier` threaded exactly like the /map- branch; `.eq()`-only reads inside.
    # D-09 (no-args latest-with-rows) / D-10 (per-dim detail) / D-11 (trend) / D-12 (owner-gate).
    if _msg_lower.startswith("/newsletter_eval"):
        eval_response = handle_newsletter_eval(req.message, access_tier)
        return ChatResponse(
            response=eval_response,
            session_id="",
            intent="NEWSLETTER_COMMAND",
            metadata={},
        )

    # 2c-4. Newsletter unhold — owner-gated release of a HELD edition, dispatched
    # BEFORE the intent router. Two-step: bare form is a PREVIEW only; the explicit
    # `confirm` token performs the one targeted release update by row id. Never
    # touches the block_v1 A/B shadow row (held by design). `access_tier` threaded
    # exactly like 2c-3; `.eq()`-only reads/update inside (never `.in_()`).
    # No prefix collision: "/newsletter_unhold" does not start with "/newsletter_eval".
    if _msg_lower.startswith("/newsletter_unhold"):
        unhold_response = handle_newsletter_unhold(req.message, access_tier)
        return ChatResponse(
            response=unhold_response,
            session_id="",
            intent="NEWSLETTER_COMMAND",
            metadata={},
        )

    # 2c-5. Newsletter promote — owner-gated BRIDGE command promoting the block
    # A/B shadow row to the public edition series via the atomic
    # promote_block_edition RPC (migration 047), dispatched BEFORE the intent
    # router. Two-step: bare form is a PREVIEW only; the explicit `confirm`
    # token calls the RPC. `access_tier` threaded exactly like 2c-4.
    # No prefix collision: "/newsletter_promote" does not start with
    # "/newsletter_preview", "/newsletter_eval", or "/newsletter_unhold" (and
    # vice versa), so branch order among them is safe — kept after 2c-4 for
    # reading order.
    if _msg_lower.startswith("/newsletter_promote"):
        promote_response = handle_newsletter_promote(req.message, access_tier)
        return ChatResponse(
            response=promote_response,
            session_id="",
            intent="NEWSLETTER_COMMAND",
            metadata={},
        )

    # 2c-6. Operator editorial direction (punto 14) — owner-gated, dispatched BEFORE
    # the intent router. `access_tier` threaded exactly like 2c-4/2c-5. No prefix
    # collision: no other command starts with "/editorial_".
    if _msg_lower.startswith("/editorial_"):
        editorial_response = handle_editorial_command(req.message, access_tier)
        return ChatResponse(
            response=editorial_response,
            session_id="",
            intent="NEWSLETTER_COMMAND",
            metadata={},
        )

    # 2c. X Distribution commands — handle directly, skip intent router
    if _msg_lower.startswith("/x-"):
        x_response = handle_x_command(req.message)
        return ChatResponse(
            response=x_response,
            session_id="",
            intent="X_COMMAND",
            metadata={},
        )

    # 2c-map. Economy Map commands — handle directly, skip intent router.
    # Read verbs (/map-status, /map-pending) are ungated; the two write verbs
    # (/map-approve, /map-reject) are owner-gated inside handle_map_command on the
    # access_tier threaded here (the autonomy boundary, D-02).
    if _msg_lower.startswith("/map-"):
        map_response = handle_map_command(req.message, access_tier)
        return ChatResponse(
            response=map_response,
            session_id="",
            intent="MAP_COMMAND",
            metadata={},
        )

    # 2c-translate. Owner-gated /translate <edition|slug> force-retranslate (D-05).
    # A \b-anchored match (regex, not startswith) so it does NOT shadow a future
    # /translate-status. access_tier is threaded exactly like the /map- write verbs; the
    # owner-gate lives INSIDE handle_translate_command (T-35-10). Dispatched BEFORE the
    # intent router. (Since 2026-12-01 telegram-relay forwards EVERY owner message, so the
    # old per-command Telegram allowlist — the Phase 9 dead-command landmine — is gone.)
    if re.match(r"^/translate\b", _msg_lower):
        # CR-02: handle_translate_command is synchronous (up to 4 sequential Sonnet
        # calls, 240s ceiling each). Run it off-loop via asyncio.to_thread (the
        # HYBRID-path idiom below) so /health + every other command keep serving
        # while a long translation runs.
        # WR-01: house top-level catch (the handle_map_command pattern) — without it a
        # transport RuntimeError (the DISTINCT 401 stale-key / 402 wallet-drained /
        # 429 cap-reject messages) propagates as a FastAPI 500, Gato's res.ok goes
        # false, and the message falls through to OpenClaw's default LLM path — the
        # operator never sees the designed governance message.
        try:
            translate_response = await asyncio.to_thread(
                handle_translate_command, req.message.split(None, 1), access_tier
            )
        except Exception as e:
            logger.error("[TRANSLATE] /translate failed", exc_info=True)
            translate_response = f"Command failed: {e}"
        return ChatResponse(
            response=translate_response,
            session_id="",
            intent="TRANSLATE_COMMAND",
            metadata={},
        )

    # 2d. Code Engine — RETIRED 2026-11-30 (A3 stage 2, operator decision). It ran the
    # Claude CLI with the operator's credentials and WRITE access on the live prod repo,
    # which contradicts the edit-on-Mac-only rule and forced gato_brain to run as root.
    # The commands are still forwarded here by gato, so answer explicitly instead of
    # letting them fall through to the intent router. code_repos / code_sessions tables
    # are kept as history.
    _code_prefixes = ("/code", "/diff", "/code-diff", "/approve", "/code-approve", "/reject", "/code-reject", "/code-merge", "/followup", "/repos")
    if any(_msg_lower.startswith(p) for p in _code_prefixes):
        return ChatResponse(
            response="El motor /code se retiró el 2026-11-30: el código se edita en el Mac con Claude Code y se despliega por SSH (regla en CLAUDE.md). Nada que hacer aquí.",
            session_id="",
            intent="CODE_COMMAND",
            metadata={},
        )

    # 2e. CTO commands — handle directly, skip intent router
    if _msg_lower.startswith("/cto"):
        cto_response = cto_commands.handle_cto_command(
            message=req.message,
            user_id=req.user_id,
        )
        return ChatResponse(
            response=cto_response,
            session_id="",
            intent="CTO_COMMAND",
            metadata={},
        )

    # 3. Resolve session (close stale, create new if needed)
    session = resolve_session(req.user_id)
    session_id = session["id"]

    # 4. Save user message
    save_message(session_id, "user", req.message)

    # 5. Load conversation history
    history = load_history(session_id)

    # 6. Corpus probe — fast pgvector search before routing
    probe_results = corpus_probe.probe(supabase, req.message)

    # 7. Get previous retrieval context (for follow-up detection)
    previous_retrieval_context = None
    if history:
        last_assistant = [m for m in reversed(history) if m["role"] == "assistant"]
        if last_assistant:
            # Load full message with retrieval_context
            prev_msg = (
                supabase.table("conversation_messages")
                .select("retrieval_context")
                .eq("session_id", session_id)
                .eq("role", "assistant")
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            if prev_msg.data and prev_msg.data[0].get("retrieval_context"):
                previous_retrieval_context = prev_msg.data[0]["retrieval_context"]

    # 8. Intent routing via DeepSeek + heuristic fallback
    route_result = intent_router.route(
        message=req.message,
        conversation_history=history,
        corpus_probe_results=probe_results,
        previous_retrieval_context=previous_retrieval_context,
    )
    intent = route_result["intent"]

    # 9. Execute the routed retrieval path
    context_blocks = []
    retrieved_chunks = []
    expanded_chunks = []
    structured_result = None
    web_results = []
    retrieval_start = time.time()

    if intent == "CORPUS_QUERY":
        results, ctx = execute_corpus_path(route_result, probe_results)
        if ctx:
            context_blocks.append(ctx)
        retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
        expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]

    elif intent == "WEB_SEARCH":
        # Check web search rate limit
        ws_limited = check_web_search_limit(req.user_id, access_tier)
        if ws_limited or not web_search.is_available():
            logger.info(f"WEB_SEARCH: {'rate limited' if ws_limited else 'Tavily not available'} — falling back to corpus")
            results, ctx = execute_corpus_path(route_result, probe_results)
            if ctx:
                context_blocks.append(ctx)
            note = ws_limited or "Web search is not available. Results are from our intelligence corpus only."
            context_blocks.append(f"Note: {note}")
            retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
            expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]
        else:
            search_query = route_result.get("search_query", req.message)
            ws_result = web_search.search(search_query)
            web_results = [{"url": r["url"], "title": r["title"]} for r in ws_result.get("results", [])]
            ws_ctx = web_search.format_web_results(ws_result)
            if ws_ctx:
                context_blocks.append(ws_ctx)
            # Include corpus context as bonus if probe had decent results
            if probe_results.get("top_score", 0) >= 0.55:
                results, ctx = execute_corpus_path(route_result, probe_results)
                if ctx:
                    context_blocks.append(ctx)
                retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
                expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]
            increment_usage(req.user_id, messages=0, web_searches=1)

    elif intent == "HYBRID":
        # Check web search rate limit
        ws_limited = check_web_search_limit(req.user_id, access_tier)
        search_query = route_result.get("search_query", req.message)

        if ws_limited or not web_search.is_available():
            # Corpus only
            results, ctx = execute_corpus_path(route_result, probe_results)
            if ctx:
                context_blocks.append(ctx)
            retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
            expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]
        else:
            # Run corpus + web in parallel
            corpus_future = asyncio.to_thread(execute_corpus_path, route_result, probe_results)
            web_future = asyncio.to_thread(web_search.search, search_query)
            (results, corpus_ctx), ws_result = await asyncio.gather(corpus_future, web_future)

            if corpus_ctx:
                context_blocks.append(corpus_ctx)
            ws_ctx = web_search.format_web_results(ws_result)
            if ws_ctx:
                context_blocks.append(ws_ctx)

            web_results = [{"url": r["url"], "title": r["title"]} for r in ws_result.get("results", [])]
            retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
            expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]
            increment_usage(req.user_id, messages=0, web_searches=1)

    elif intent == "STRUCTURED_QUERY":
        sq_result, ctx = execute_structured_path(route_result)
        structured_result = sq_result
        if ctx:
            context_blocks.append(ctx)

    elif intent == "FOLLOW_UP":
        results, ctx = execute_followup_path(previous_retrieval_context, probe_results)
        if ctx:
            context_blocks.append(ctx)
        retrieved_chunks = [str(r.get("id", "")) for r in results if not r.get("expanded")]
        expanded_chunks = [str(r.get("id", "")) for r in results if r.get("expanded")]

    # DIRECT: no retrieval, context_blocks stays empty

    # Add citation instruction when we have retrieval context
    if context_blocks:
        context_blocks.append(CITATION_INSTRUCTION)

    retrieval_ms = int((time.time() - retrieval_start) * 1000)

    # 10. Context assembly + generate response
    system_prompt = load_system_prompt()
    system_prompt += f"\n\nToday's date is {date.today().isoformat()}."
    system_prompt += fetch_economics_block()
    response_text, generation_ms, output_tokens = generate_response(
        system_prompt, history[:-1], req.message,
        context_blocks=context_blocks if context_blocks else None,
    )

    # 11. Save assistant response with full retrieval context
    template_name = structured_result.get("template_name") if structured_result else None
    retrieval_context = {
        "intent": intent,
        "retrieved_chunks": retrieved_chunks,
        "expanded_chunks": expanded_chunks,
        "web_results": web_results,
        "structured_query": template_name,
        "similarity_scores": [r.get("similarity", 0) for r in probe_results.get("results", [])],
        "probe_top_score": probe_results["top_score"],
        "probe_latency_ms": probe_results["latency_ms"],
        "route_reasoning": route_result["reasoning"],
        "route_latency_ms": route_result["latency_ms"],
        "route_used_fallback": route_result["used_fallback"],
    }
    save_message(session_id, "assistant", response_text, retrieval_context=retrieval_context)

    # 12. Increment usage
    increment_usage(req.user_id)

    # 13. Log query with full observability
    elapsed_ms = int((time.time() - start) * 1000)
    # Best similarity from probe results
    sim_scores = [r.get("similarity", 0) for r in probe_results.get("results", [])]
    top_sim = max(sim_scores) if sim_scores else None
    log_query(
        req.user_id, session_id, req.message, intent, elapsed_ms,
        corpus_probe_top_score=probe_results["top_score"],
        retrieval_source=intent,
        top_similarity_score=top_sim,
        chunks_retrieved=len(retrieved_chunks),
        chunks_expanded=len(expanded_chunks),
        web_results_used=len(web_results),
        template_name=template_name,
        response_tokens=output_tokens,
        probe_latency_ms=probe_results["latency_ms"],
        router_latency_ms=route_result["latency_ms"],
        retrieval_latency_ms=retrieval_ms,
        generation_latency_ms=generation_ms,
    )

    return ChatResponse(
        response=response_text,
        session_id=session_id,
        intent=intent,
        metadata={
            "access_tier": access_tier,
            "probe_top_score": probe_results["top_score"],
            "probe_latency_ms": probe_results["latency_ms"],
            "route_latency_ms": route_result["latency_ms"],
            "route_reasoning": route_result["reasoning"],
            "route_used_fallback": route_result["used_fallback"],
            "chunks_retrieved": len(retrieved_chunks),
            "chunks_expanded": len(expanded_chunks),
            "web_results_count": len(web_results),
            "retrieval_latency_ms": retrieval_ms,
            "generation_latency_ms": generation_ms,
        },
    )


# ─── Main ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    require_env(['SUPABASE_URL', 'SUPABASE_SERVICE_KEY|SUPABASE_KEY', 'LLM_PROXY_URL', 'AGENT_API_KEY'])
    logger.info(f"Starting Gato Brain on port {PORT}")
    init_clients()
    uvicorn.run(app, host="0.0.0.0", port=PORT)
