"""telegram-relay (docker/telegram-relay/relay.py) — owner gate, forwarding, splitting, scrubbing."""
import importlib.util
import os
import pathlib

import pytest

RELAY = pathlib.Path(__file__).resolve().parents[1] / "docker" / "telegram-relay" / "relay.py"
TOKEN = "123456789:AAFakeTokenForTestsOnly_abcdefghij"


@pytest.fixture
def relay(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "42")
    monkeypatch.setenv("GATO_BRAIN_SECRET", "s3cret")
    spec = importlib.util.spec_from_file_location("relay_under_test", RELAY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def json(self):
        return self._body


class FakeClient:
    """Records calls; Telegram methods answer ok, gato_brain answers `brain_reply`."""

    def __init__(self, brain_reply="hi"):
        self.calls, self.brain_reply = [], brain_reply

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        if url.endswith("/chat"):
            return FakeResp(200, {"response": self.brain_reply})
        return FakeResp(200, {"ok": True})

    def sent_texts(self):
        return [c["json"]["text"] for c in self.calls if c["url"].endswith("/sendMessage")]

    def brain_calls(self):
        return [c for c in self.calls if c["url"].endswith("/chat")]


def _update(sender, text="hola", chat=42):
    return {"update_id": 1, "message": {"text": text, "from": {"id": sender}, "chat": {"id": chat}}}


def test_non_owner_is_ignored_without_reply(relay):
    c = FakeClient()
    relay._handle(c, _update(sender=999))
    assert c.calls == []


def test_owner_message_is_forwarded_with_secret_and_answered(relay):
    c = FakeClient(brain_reply="respuesta")
    relay._handle(c, _update(sender=42, text="  /cto status  "))
    (call,) = c.brain_calls()
    assert call["headers"] == {"X-Gato-Secret": "s3cret"}
    assert call["json"] == {"user_id": "42", "message": "/cto status", "message_type": "text"}
    assert c.sent_texts() == ["respuesta"]


def test_non_text_updates_are_skipped(relay):
    c = FakeClient()
    relay._handle(c, {"update_id": 1, "message": {"from": {"id": 42}, "chat": {"id": 42}, "photo": []}})
    assert c.calls == []


def test_long_reply_is_split_under_telegram_limit(relay):
    c = FakeClient(brain_reply="x" * 9001)
    relay._handle(c, _update(sender=42))
    parts = c.sent_texts()
    assert [len(p) for p in parts] == [4000, 4000, 1001]


def test_brain_http_error_gives_a_message_not_a_crash(relay):
    c = FakeClient()
    c.post = lambda url, **k: FakeResp(500) if url.endswith("/chat") else FakeResp(200, {"ok": True})
    assert "HTTP 500" in relay._ask_brain(c, "42", "hola")


def test_token_is_scrubbed_from_logged_errors(relay):
    err = RuntimeError(f"connect failed for https://api.telegram.org/bot{TOKEN}/getUpdates")
    assert TOKEN not in relay._scrub(err)
    assert "<token>" in relay._scrub(err)
