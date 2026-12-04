#!/usr/bin/env python3
"""
Session 1 (quick 260728-im2) — auto-publish prefers the block_v1 shadow.

Covers the preference flip in `scheduled_auto_publish_newsletter` plus the
`publish_newsletter(target_id=...)` pinning (migration 047 header §4, P1):

  - T-32-01: shadow sibling present → promote_block_edition RPC called with the
    shadow/primary ids and max-published+1, publish pinned to the SHADOW id, and
    the notification leads with a PROMINENT eval verdict + per-category finding
    counts (Decision 2) sent plain=True.
  - T-32-02: no shadow sibling → single-pass fallback pinned to the inspected
    row, NO RPC call, classic notification text.
  - T-32-03: RPC raise → FAIL LOUD (Decision 1): halt alert sent, publish NOT
    called, no fallback.
  - T-32-04: the selected draft is ITSELF a (manually unheld) shadow → published
    as-is by id, no self-promotion RPC.
  - T-32-05: publish_newsletter(target_id=...) refuses a missing row and a
    non-publishable status; the do_not_publish gate still holds on a pinned row.
  - T-32-06: do_not_publish on the selected primary refuses BEFORE any
    promotion (no RPC, no publish).
  - T-32-07: eval summary with no rows → NONE RECORDED (never raises).

Run standalone (no pytest required):  python3 tests/test_32_auto_publish_preference.py
No live database, Telegram, or network: supabase / send_telegram /
publish_newsletter are all stubbed (mirrors test_09's harness shape).
"""
import os
import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Stub third-party modules the processor imports at module level but which are
# not needed here (mirrors test_09_gated_publishing's harness).
# ---------------------------------------------------------------------------
for _name in ("schedule", "tweepy", "resend"):
    if _name not in sys.modules:
        try:
            __import__(_name)
        except Exception:
            sys.modules[_name] = types.ModuleType(_name)

try:
    import markdown  # noqa: F401
except Exception:
    _m = types.ModuleType("markdown")
    _m.markdown = lambda *a, **k: ""
    sys.modules["markdown"] = _m

os.environ.setdefault("OPENCLAW_DATA_DIR", "/tmp/openclaw_test_32")

sys.path.insert(0, str(_ROOT / "docker" / "processor"))
import agentpulse_processor as proc  # noqa: E402

_OLD_ISO = "2026-07-27T08:00:00Z"  # comfortably older than the 1h age gate

_ORIG = (proc.supabase, proc.send_telegram, proc.publish_newsletter)


# ---------------------------------------------------------------------------
# Fake supabase client
# ---------------------------------------------------------------------------
class _Resp:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, parent, table):
        self._parent = parent
        self._table = table
        self._filters = {}
        self._cols = None

    def select(self, cols):
        self._cols = cols
        return self

    def eq(self, key, value):
        self._filters[key] = value
        return self

    def in_(self, key, values):
        self._filters[key] = ("in", tuple(values))
        return self

    def order(self, *a, **k):
        return self

    def limit(self, n):
        return self

    def update(self, payload):
        self._filters["__update__"] = payload
        return self

    def execute(self):
        self._parent.calls.append((self._table, self._cols, dict(self._filters)))
        return _Resp(self._parent.route(self._table, self._cols, self._filters))


class _RpcBuilder:
    def __init__(self, parent, fn, params):
        self._parent, self._fn, self._params = parent, fn, params

    def execute(self):
        self._parent.rpc_calls.append((self._fn, dict(self._params)))
        if self._parent.rpc_raises is not None:
            raise self._parent.rpc_raises
        return _Resp({"shadow_id": self._params.get("p_shadow_id")})


class FakeSupabase:
    def __init__(self, route, rpc_raises=None):
        self.route = route
        self.rpc_raises = rpc_raises
        self.calls = []
        self.rpc_calls = []

    def table(self, name):
        return _Query(self, name)

    def rpc(self, fn, params):
        return _RpcBuilder(self, fn, params)


def _primary(**over):
    row = {
        "id": "prim-1", "edition_number": 118, "status": "draft",
        "created_at": _OLD_ISO, "data_snapshot": {}, "title": "Weekly signal",
        "do_not_publish": False,
    }
    row.update(over)
    return row


def _shadow(**over):
    row = {
        "id": "shad-1", "edition_number": 118, "status": "held",
        "created_at": _OLD_ISO, "title": "[BLOCK PIPELINE A/B] Containment week",
        "data_snapshot": {"ab_comparison": True}, "do_not_publish": True,
    }
    row.update(over)
    return row


_EVAL_ROWS = [
    {
        "layer": "deterministic", "attempt": 0, "eval_status": "ok",
        "verdict": "held_fabrication", "created_at": "2026-07-24T09:00:00Z",
        "deterministic_flags": {
            "fabrication": [{"kind": "stat_verbatim"}, {"kind": "stat_verbatim"}],
            "unverified": [{"kind": "url", "reason": "http_429"},
                           {"kind": "github_repo", "reason": "rate_limit_403"}],
        },
    },
]


def _route(primary_rows, shadow_rows, published_max=40, eval_rows=None):
    """Route fake reads: newest-draft select / shadow-sibling select /
    max-published select / by-id select / edition_evals select."""
    def route(table, cols, filters):
        if table == "edition_evals":
            return list(eval_rows or [])
        if table == "newsletters":
            if cols == "edition_number" and filters.get("status") == "published":
                return [{"edition_number": published_max}] if published_max else []
            if filters.get("status") == "held" and "edition_number" in filters:
                return list(shadow_rows)
            if isinstance(filters.get("status"), tuple):  # .in_ newest-draft read
                return list(primary_rows)
            if "id" in filters:
                return [r for r in primary_rows + shadow_rows if r["id"] == filters["id"]]
        return []
    return route


class Recorder:
    def __init__(self, publish_result=None):
        self.telegrams = []
        self.publishes = []
        self._publish_result = publish_result or {}

    def send_telegram(self, message, *, plain=False):
        self.telegrams.append((message, plain))
        return True

    def publish_newsletter(self, target_id=None):
        self.publishes.append(target_id)
        return dict(self._publish_result)


def _install(fake_sb, rec):
    proc.supabase = fake_sb
    proc.send_telegram = rec.send_telegram
    proc.publish_newsletter = rec.publish_newsletter


def _restore():
    proc.supabase, proc.send_telegram, proc.publish_newsletter = _ORIG


# ===========================================================================
def test_shadow_present_promotes_and_pins_publish_with_prominent_verdict():
    """T-32-01: RPC gets shadow/primary ids + max-published+1; publish pinned to
    the shadow; notification leads with the verdict + category counts, plain."""
    sb = FakeSupabase(_route([_primary()], [_shadow()], eval_rows=_EVAL_ROWS))
    rec = Recorder(publish_result={"published": "shad-1", "edition": 41})
    _install(sb, rec)
    try:
        proc.scheduled_auto_publish_newsletter()
    finally:
        _restore()

    assert len(sb.rpc_calls) == 1, sb.rpc_calls
    fn, params = sb.rpc_calls[0]
    assert fn == "promote_block_edition"
    assert params["p_shadow_id"] == "shad-1"
    assert params["p_primary_id"] == "prim-1"
    assert params["p_new_edition_number"] == 41  # max published (40) + 1
    assert rec.publishes == ["shad-1"], rec.publishes
    assert len(rec.telegrams) == 1, rec.telegrams
    msg, plain = rec.telegrams[0]
    lines = msg.splitlines()
    assert "BLOCK PIPELINE" in lines[0]
    assert lines[1].startswith("EVAL VERDICT: HELD_FABRICATION"), lines[:3]
    assert "stat_verbatim x2" in msg
    assert "http_429 x1" in msg and "rate_limit_403 x1" in msg
    assert plain is True  # category labels carry underscores (Telegram Markdown)


def test_no_shadow_falls_back_to_single_pass_pinned():
    """T-32-02: no shadow sibling → single-pass publish pinned by id, no RPC."""
    sb = FakeSupabase(_route([_primary()], []))
    rec = Recorder(publish_result={"published": "prim-1", "edition": 118})
    _install(sb, rec)
    try:
        proc.scheduled_auto_publish_newsletter()
    finally:
        _restore()

    assert sb.rpc_calls == []
    assert rec.publishes == ["prim-1"], rec.publishes
    assert rec.telegrams and "no manual publish within review window" in rec.telegrams[0][0]


def test_rpc_failure_halts_loud_with_no_fallback():
    """T-32-03 (Decision 1): RPC raise → halt alert, publish NOT called."""
    sb = FakeSupabase(_route([_primary()], [_shadow()]),
                      rpc_raises=RuntimeError("edition number 41 is already used"))
    rec = Recorder()
    _install(sb, rec)
    try:
        proc.scheduled_auto_publish_newsletter()
    finally:
        _restore()

    assert len(sb.rpc_calls) == 1
    assert rec.publishes == [], rec.publishes
    assert rec.telegrams and "HALTED" in rec.telegrams[0][0], rec.telegrams
    assert "/newsletter_promote 118 confirm" in rec.telegrams[0][0]


def test_selected_shadow_publishes_as_is_without_self_promotion():
    """T-32-04: a manually-unheld shadow selected directly publishes by id, no RPC."""
    unheld = _shadow(status="draft", do_not_publish=False, id="shad-solo")
    sb = FakeSupabase(_route([unheld], [unheld]))
    rec = Recorder(publish_result={"published": "shad-solo", "edition": 118})
    _install(sb, rec)
    try:
        proc.scheduled_auto_publish_newsletter()
    finally:
        _restore()

    assert sb.rpc_calls == []
    assert rec.publishes == ["shad-solo"], rec.publishes


def test_publish_target_id_gates():
    """T-32-05: pinned publish refuses missing rows, non-publishable statuses,
    and do_not_publish rows — fail loud, never fall back to the newest draft."""
    try:
        proc.supabase = FakeSupabase(_route([], []))
        res = proc.publish_newsletter(target_id="missing-row")
        assert "not found" in str(res.get("error", "")), res

        proc.supabase = FakeSupabase(_route([_primary(id="pub-1", status="published")], []))
        res = proc.publish_newsletter(target_id="pub-1")
        assert "not publishable" in str(res.get("error", "")), res

        proc.supabase = FakeSupabase(_route([_primary(id="dnp-1", do_not_publish=True)], []))
        res = proc.publish_newsletter(target_id="dnp-1")
        assert "held" in str(res.get("error", "")), res
    finally:
        _restore()


def test_do_not_publish_primary_refuses_before_promotion():
    """T-32-06: the structural hold gate fires BEFORE any promotion attempt."""
    sb = FakeSupabase(_route([_primary(do_not_publish=True)], [_shadow()]))
    rec = Recorder()
    _install(sb, rec)
    try:
        proc.scheduled_auto_publish_newsletter()
    finally:
        _restore()

    assert sb.rpc_calls == []
    assert rec.publishes == []


def test_eval_summary_without_rows_reports_none_recorded():
    """T-32-07: no edition_evals rows → NONE RECORDED line, never a raise."""
    try:
        proc.supabase = FakeSupabase(_route([], [], eval_rows=[]))
        summary = proc._format_shadow_eval_summary("shad-1")
        assert summary.startswith("EVAL VERDICT: NONE RECORDED"), summary
    finally:
        _restore()


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failures = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except Exception as e:  # noqa: BLE001
            failures += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)
