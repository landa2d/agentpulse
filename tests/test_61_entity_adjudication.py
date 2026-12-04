#!/usr/bin/env python3
"""
Quick 261012-rik / Task 1 — unit suite for `entity_adjudicator.adjudicate_entity_only_hold`.

Locks the entity-only fabrication-hold adjudication contract BEFORE Task 2 wires it into
`run_edition_eval`:
  - a complete, explicit all-"context" verdict DOWNGRADES (downgrade True, adjudications
    populated, error None),
  - ONE "fabricated" entity (rest "context") HOLDS (downgrade False) — the hold must stand,
  - a judge call that RAISES holds fail-closed (downgrade False, non-empty error, never raises
    out),
  - an UNPARSEABLE judge response holds fail-closed (error set),
  - an EMPTY judge response (empty string / empty object) holds fail-closed (error set),
  - a verdict that OMITS a flagged entity, or labels it with an UNKNOWN value, is treated as
    NOT "context" → holds fail-closed (only an explicit per-entity "context" for EVERY flagged
    entity downgrades),
  - prose-context windows are built — the composed user prompt contains a slice of body prose
    surrounding each flagged entity AND the fact-base source projection.

This imports the REAL `entity_adjudicator` module (no re-implementation — the test_19 rule). A
copy could pass while production regresses. To keep the unit import-light and ZERO-network, the
module seams are monkeypatched directly on the module object:
  - `entity_adjudicator._llm_call`            (controlled per test — returns canned JSON, a
                                               malformed string, an empty string, or raises),
  - `entity_adjudicator.parse_llm_json`       (the REAL one is used by default; the empty/
                                               unparseable tests drive it via _llm_call output),
  - `entity_adjudicator._fact_base_source_texts` (returns a small fixed list).
`llm_client` is a sentinel (the call is monkeypatched). NO network, NO live DB, NO proxy.
"""
import json
import sys
from pathlib import Path

import pytest

# Put docker/newsletter on sys.path and import the REAL production module. conftest.py preloads
# `newsletter_poller` (so `parse_llm_json` resolves) before this import runs.
NL_DIR = Path(__file__).resolve().parent.parent / "docker" / "newsletter"
if str(NL_DIR) not in sys.path:
    sys.path.insert(0, str(NL_DIR))

import entity_adjudicator as ea  # noqa: E402 — the REAL production module


# ──────────────────────────────────────────────────────────────────────────────
# Fixtures.
# ──────────────────────────────────────────────────────────────────────────────

_SENTINEL_CLIENT = object()  # the call is monkeypatched; the client is never touched.

_CFG = {"judge_model": "claude-sonnet-4-6", "judge_temperature": 0.2, "judge_max_tokens": 1500}


def _draft(*, content_markdown=None, content_markdown_impact=None):
    return {
        "title": "Test Edition",
        "title_impact": "Test Edition (Impact)",
        "content_markdown": content_markdown
        or "This week Canberra signalled a policy shift while YouTube rolled out agent tooling.",
        "content_markdown_impact": content_markdown_impact
        or "For builders, the Geneva talks and the YouTube push both matter this week.",
        "pipeline_version": "single_pass",
    }


def _entity_flags(*values):
    return [{"kind": "tier1_entity", "value": v, "version": "technical"} for v in values]


@pytest.fixture(autouse=True)
def _stub_fact_base(monkeypatch):
    """Replace the real per-source projection with a small fixed list so the prompt build never
    depends on fact-base internals (and the FACT-BASE source text is deterministic to assert)."""
    monkeypatch.setattr(
        ea, "_fact_base_source_texts",
        lambda fact_base: ["A sourced fact about agent payments.", "Another sourced line."],
    )


def _patch_llm(monkeypatch, response):
    """Point the module's `_llm_call` seam at a canned string (or an exception to raise)."""
    def _fake(client, model, system, user, *, temperature=0.2, max_tokens=1500):
        _fake.last = {"client": client, "model": model, "system": system, "user": user,
                      "temperature": temperature, "max_tokens": max_tokens}
        if isinstance(response, Exception):
            raise response
        return response
    _fake.last = None
    monkeypatch.setattr(ea, "_llm_call", _fake)
    return _fake


# ──────────────────────────────────────────────────────────────────────────────
# Downgrade path — every flagged entity adjudicated "context".
# ──────────────────────────────────────────────────────────────────────────────


def test_all_context_downgrades(monkeypatch):
    _patch_llm(monkeypatch, json.dumps({"Canberra": "context", "YouTube": "context"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "YouTube"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is True
    assert res["error"] is None
    assert res["adjudications"] == {"Canberra": "context", "YouTube": "context"}
    assert res["model"] == "claude-sonnet-4-6"


def test_all_context_case_insensitive_downgrades(monkeypatch):
    """The judge may echo entities / verdicts in a different case — a case-insensitive match on
    an explicit context for every entity still downgrades."""
    _patch_llm(monkeypatch, json.dumps({"canberra": "CONTEXT", "youtube": "Context"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "YouTube"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is True
    assert res["error"] is None


# ──────────────────────────────────────────────────────────────────────────────
# Hold paths — any fabricated / missing / unknown / error keeps held_fabrication.
# ──────────────────────────────────────────────────────────────────────────────


def test_one_fabricated_holds(monkeypatch):
    _patch_llm(monkeypatch, json.dumps({"Canberra": "context", "Acme Robotics Q3 report": "fabricated"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "Acme Robotics Q3 report"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]  # non-empty
    assert res["adjudications"]["Acme Robotics Q3 report"] == "fabricated"


def test_judge_call_raises_holds_fail_closed(monkeypatch):
    _patch_llm(monkeypatch, RuntimeError("proxy 402 cap hit"))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]  # names the exception — non-empty
    assert "RuntimeError" in res["error"]


def test_unparseable_response_holds_fail_closed(monkeypatch):
    _patch_llm(monkeypatch, "I think these are all fine, publish it. (no JSON here)")
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]  # parse error recorded


def test_empty_string_response_holds_fail_closed(monkeypatch):
    _patch_llm(monkeypatch, "")
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]


def test_empty_object_response_holds_fail_closed(monkeypatch):
    _patch_llm(monkeypatch, "{}")
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]


def test_missing_entity_in_verdict_holds_fail_closed(monkeypatch):
    """A verdict that OMITS a flagged entity does NOT downgrade — only an explicit per-entity
    context for EVERY flagged entity downgrades."""
    _patch_llm(monkeypatch, json.dumps({"Canberra": "context"}))  # omits "YouTube"
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "YouTube"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]
    assert res["adjudications"]["YouTube"] == "<missing>"


def test_unknown_label_holds_fail_closed(monkeypatch):
    """An unknown verdict label for a flagged entity is treated as NOT context → holds."""
    _patch_llm(monkeypatch, json.dumps({"Canberra": "maybe", "YouTube": "context"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "YouTube"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is False
    assert res["error"]
    assert res["adjudications"]["Canberra"] == "maybe"


# ──────────────────────────────────────────────────────────────────────────────
# Prompt construction — per-entity prose windows + fact-base projection.
# ──────────────────────────────────────────────────────────────────────────────


def test_prompt_contains_prose_windows_and_fact_base(monkeypatch):
    fake = _patch_llm(monkeypatch, json.dumps({"Canberra": "context", "Geneva": "context"}))
    # "Canberra" lives in the technical body; "Geneva" in the impact body — both get a window.
    ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Canberra", "Geneva"), _SENTINEL_CLIENT, _CFG,
    )
    user = fake.last["user"]
    # Per-entity prose context windows (slice of body prose surrounding each flagged entity).
    assert "Canberra" in user
    assert "policy shift" in user          # technical-body context around Canberra
    assert "Geneva" in user
    assert "talks" in user                 # impact-body context around Geneva
    # Fact-base source projection is present (from the stubbed _fact_base_source_texts).
    assert "A sourced fact about agent payments." in user
    # System prompt is the module constant and names the two verdicts.
    assert "context" in ea.ADJUDICATE_SYSTEM
    assert "fabricated" in ea.ADJUDICATE_SYSTEM


def test_prompt_handles_entity_absent_from_body(monkeypatch):
    """An entity that cannot be located in either body is still adjudicated (no crash) — its
    line notes the missing prose rather than raising."""
    fake = _patch_llm(monkeypatch, json.dumps({"Nowhereland": "context"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(), {}, _entity_flags("Nowhereland"), _SENTINEL_CLIENT, _CFG,
    )
    assert res["downgrade"] is True  # judge said context; no crash on the un-locatable entity
    assert "Nowhereland" in fake.last["user"]


def test_duplicate_entities_adjudicated_once(monkeypatch):
    """Duplicated flag values (e.g. flagged on both versions) are deduped to a single entity."""
    fake = _patch_llm(monkeypatch, json.dumps({"Canberra": "context"}))
    res = ea.adjudicate_entity_only_hold(
        _draft(),
        {},
        [
            {"kind": "tier1_entity", "value": "Canberra", "version": "technical"},
            {"kind": "tier1_entity", "value": "Canberra", "version": "impact"},
        ],
        _SENTINEL_CLIENT,
        _CFG,
    )
    assert res["downgrade"] is True
    assert list(res["adjudications"].keys()) == ["Canberra"]


def test_exports_present():
    """The module exports the single entry point + the system-prompt constant (the plan's
    artifact contract)."""
    assert hasattr(ea, "adjudicate_entity_only_hold")
    assert isinstance(ea.ADJUDICATE_SYSTEM, str) and ea.ADJUDICATE_SYSTEM.strip()
