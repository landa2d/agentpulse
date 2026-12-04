#!/usr/bin/env python3
"""
telegram-relay — the only Telegram entry point (replaces OpenClaw "gato", 2026-12-01).

Long-polls the Bot API and forwards every text message FROM THE OWNER to gato_brain's
/chat, then sends the reply back. Everything else is ignored without a reply.

Why it exists (docs/security-cleanup-2026-11.md, A5): OpenClaw only relayed messages to
gato_brain (its own AI was unused since July 2026) yet held the live Anthropic/OpenAI
keys and called them outside llm-proxy. This process holds three values only:
TELEGRAM_BOT_TOKEN, TELEGRAM_OWNER_ID and GATO_BRAIN_SECRET — and no LLM key at all.

Never log a URL: the Bot API carries the token in the path. Exceptions are scrubbed.
"""

import logging
import os
import pathlib
import sys
import time

import httpx

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx INFO lines contain the URL
log = logging.getLogger("telegram-relay")

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OWNER_ID = os.environ.get("TELEGRAM_OWNER_ID", "").strip()
SECRET = os.environ.get("GATO_BRAIN_SECRET", "").strip()
BRAIN_URL = os.environ.get("GATO_BRAIN_URL", "http://gato_brain:8100").rstrip("/")
API = f"https://api.telegram.org/bot{TOKEN}"

POLL_TIMEOUT = 50          # seconds Telegram holds a getUpdates call open
BRAIN_TIMEOUT = 180        # /translate can run several Sonnet calls in sequence
TG_LIMIT = 4000            # Telegram max is 4096 chars per message
HEARTBEAT = pathlib.Path("/tmp/heartbeat")


def _scrub(text: str) -> str:
    return str(text).replace(TOKEN, "<token>") if TOKEN else str(text)


def _tg(client: httpx.Client, method: str, **payload) -> dict:
    """Call a Bot API method. Returns the decoded body; never raises on HTTP status."""
    timeout = POLL_TIMEOUT + 10 if method == "getUpdates" else 30
    r = client.post(f"{API}/{method}", json=payload, timeout=timeout)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "description": f"HTTP {r.status_code}"}


def _send(client: httpx.Client, chat_id: int, text: str) -> None:
    text = text or "(empty response)"
    for i in range(0, len(text), TG_LIMIT):
        res = _tg(client, "sendMessage", chat_id=chat_id, text=text[i:i + TG_LIMIT])
        if not res.get("ok"):
            log.warning("sendMessage failed: %s", _scrub(res.get("description")))


def _ask_brain(client: httpx.Client, user_id: str, text: str) -> str:
    try:
        r = client.post(
            f"{BRAIN_URL}/chat",
            headers={"X-Gato-Secret": SECRET},
            json={"user_id": user_id, "message": text, "message_type": "text"},
            timeout=BRAIN_TIMEOUT,
        )
        if r.status_code != 200:
            log.warning("gato_brain answered HTTP %s", r.status_code)
            return f"gato-brain error (HTTP {r.status_code}). Try again in a moment."
        return str(r.json().get("response") or "Command processed but no response was returned.")
    except httpx.TimeoutException:
        return "gato-brain took too long to answer. Check /cto logs gato_brain."
    except Exception as e:  # noqa: BLE001 — the relay must keep running
        log.warning("gato_brain unreachable: %s", _scrub(e))
        return "gato-brain unavailable. Try again in a moment."


def _handle(client: httpx.Client, update: dict) -> None:
    msg = update.get("message") or {}
    text = msg.get("text")
    sender = str((msg.get("from") or {}).get("id", ""))
    chat_id = (msg.get("chat") or {}).get("id")
    if not text or chat_id is None:
        return
    if sender != OWNER_ID:
        # A1: only the owner reaches gato_brain. No reply, so the bot reveals nothing.
        log.info("ignored message from non-owner %s", sender or "?")
        return
    _tg(client, "sendChatAction", chat_id=chat_id, action="typing")
    _send(client, chat_id, _ask_brain(client, sender, text.strip()))


def main() -> None:
    missing = [n for n, v in (("TELEGRAM_BOT_TOKEN", TOKEN), ("TELEGRAM_OWNER_ID", OWNER_ID),
                              ("GATO_BRAIN_SECRET", SECRET)) if not v]
    if missing:
        log.error("missing env: %s — refusing to start", ", ".join(missing))
        sys.exit(1)

    offset = None
    with httpx.Client() as client:
        me = _tg(client, "getMe")
        if not me.get("ok"):
            log.error("getMe failed: %s", _scrub(me.get("description")))
            sys.exit(1)
        # Long polling and a webhook are mutually exclusive; pending updates are kept.
        _tg(client, "deleteWebhook", drop_pending_updates=False)
        log.info("relay up as @%s — forwarding owner messages to %s", me["result"].get("username"), BRAIN_URL)

        backoff = 1
        while True:
            HEARTBEAT.touch()
            try:
                payload = {"timeout": POLL_TIMEOUT, "allowed_updates": ["message"]}
                if offset is not None:
                    payload["offset"] = offset
                res = _tg(client, "getUpdates", **payload)
                if not res.get("ok"):
                    # 409 = another poller (e.g. an old OpenClaw) holds the token.
                    log.warning("getUpdates failed: %s", _scrub(res.get("description")))
                    time.sleep(min(backoff, 60)); backoff *= 2
                    continue
                backoff = 1
                for upd in res.get("result", []):
                    offset = upd["update_id"] + 1   # ack before handling: never loop on a bad update
                    try:
                        _handle(client, upd)
                    except Exception as e:  # noqa: BLE001
                        log.error("update %s failed: %s", upd.get("update_id"), _scrub(e))
            except Exception as e:  # noqa: BLE001 — network blips must not kill the loop
                log.warning("poll error: %s", _scrub(e))
                time.sleep(min(backoff, 60)); backoff *= 2


if __name__ == "__main__":
    main()
