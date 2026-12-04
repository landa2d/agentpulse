#!/usr/bin/env python3
"""
quick-261109-ekj Task 1 — block_pipeline.derive_titles() + fail-open wiring into
generate_from_blocks.

The block newsletter pipeline (block_pipeline.py) generates NO title of its own; the published
block edition borrows the single-pass writer's title, producing body<->title mismatches (#119).
This test suite locks the EKJ-TITLE-01 behavior:

  * derive_titles(lead_technical, lead_impact, angle, llm_client, model) derives a STRATEGIC
    title from the technical/strategic lead and an IMPACT title from the impact lead, via
    EXACTLY ONE _llm_call (routed through the shared helper -> llm-proxy; NEVER a raw provider
    SDK), parsing with the same triple-backtick-fence-strip + json.loads pattern every other
    phase uses.
  * FAIL-OPEN is the critical invariant: an LLM error, unparseable response, or empty/missing
    title fields NEVER crash generate_from_blocks — it returns a dict with '' title sentinels
    and each caller applies its existing fallback.

No network, no DB: _llm_call is monkeypatched to a controllable fake, and the Phase B/C/E seams
are stubbed so generate_from_blocks reaches the title step with zero live egress.
"""
import json
import sys
from pathlib import Path

import pytest

NL_DIR = Path(__file__).resolve().parent.parent / "docker" / "newsletter"
if str(NL_DIR) not in sys.path:
    sys.path.insert(0, str(NL_DIR))

import block_pipeline as bp  # noqa: E402 — the REAL module


# ──────────────────────────────────────────────────────────────────────────────
# Fakes
# ──────────────────────────────────────────────────────────────────────────────

class _CallCounter:
    """Controllable fake for block_pipeline._llm_call with a call counter."""

    def __init__(self, response=None, raises=None):
        self.response = response
        self.raises = raises
        self.calls = []

    def __call__(self, client, model, system, user, temperature=0.3, max_tokens=3000):
        self.calls.append({
            "client": client, "model": model, "system": system, "user": user,
            "temperature": temperature, "max_tokens": max_tokens,
        })
        if self.raises is not None:
            raise self.raises
        return self.response


# ──────────────────────────────────────────────────────────────────────────────
# derive_titles — happy path
# ──────────────────────────────────────────────────────────────────────────────

def test_derive_titles_exists():
    assert hasattr(bp, "derive_titles"), "block_pipeline must define derive_titles"
    assert callable(bp.derive_titles)


def test_derive_titles_happy_path_distinct_nonempty(monkeypatch):
    """Valid JSON -> non-empty, DISTINCT strategic + impact titles, exactly ONE _llm_call."""
    fake = _CallCounter(response=json.dumps({
        "title": "The Authorization Layer Is Yours to Build",
        "title_impact": "Why Agent Payments Just Became a Boardroom Problem",
    }))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)

    out = bp.derive_titles(
        lead_technical="Stripe shipped agent-to-agent settlement rails this week...",
        lead_impact="For enterprises, the cost of agent fraud just shifted...",
        angle="The transaction layer shipped; authorization is next.",
        llm_client=object(),
        model="claude-sonnet-4-6",
    )
    assert out["title"] == "The Authorization Layer Is Yours to Build"
    assert out["title_impact"] == "Why Agent Payments Just Became a Boardroom Problem"
    assert out["title"] and out["title_impact"]
    assert out["title"] != out["title_impact"], "strategic and impact titles must be distinct"
    assert len(fake.calls) == 1, "derive_titles must make exactly ONE _llm_call"
    # Routed through the shared helper (NOT a raw provider SDK) with the prose model.
    assert fake.calls[0]["model"] == "claude-sonnet-4-6"


def test_derive_titles_parses_fenced_json(monkeypatch):
    """A ```json-fenced response still parses (same fence-strip pattern as the other phases)."""
    fenced = "```json\n" + json.dumps({"title": "Alpha", "title_impact": "Beta"}) + "\n```"
    fake = _CallCounter(response=fenced)
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)

    out = bp.derive_titles("t", "i", "a", object(), model="claude-sonnet-4-6")
    assert out == {"title": "Alpha", "title_impact": "Beta"}


def test_derive_titles_passes_both_leads_into_prompt(monkeypatch):
    """Both the technical and impact leads must reach the LLM prompt (per-lead derivation)."""
    fake = _CallCounter(response=json.dumps({"title": "x", "title_impact": "y"}))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)

    bp.derive_titles(
        lead_technical="TECH_LEAD_SENTINEL",
        lead_impact="IMPACT_LEAD_SENTINEL",
        angle="ANGLE_SENTINEL",
        llm_client=object(),
        model="claude-sonnet-4-6",
    )
    user_prompt = fake.calls[0]["user"]
    assert "TECH_LEAD_SENTINEL" in user_prompt
    assert "IMPACT_LEAD_SENTINEL" in user_prompt
    assert "ANGLE_SENTINEL" in user_prompt


# ──────────────────────────────────────────────────────────────────────────────
# derive_titles — fail-open (function body try/except)
# ──────────────────────────────────────────────────────────────────────────────

def test_derive_titles_fail_open_on_raise(monkeypatch):
    fake = _CallCounter(raises=RuntimeError("proxy exploded"))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)
    out = bp.derive_titles("t", "i", "a", object(), model="claude-sonnet-4-6")
    assert out == {"title": "", "title_impact": ""}


def test_derive_titles_fail_open_on_unparseable(monkeypatch):
    fake = _CallCounter(response="this is not json at all {{{")
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)
    out = bp.derive_titles("t", "i", "a", object(), model="claude-sonnet-4-6")
    assert out == {"title": "", "title_impact": ""}


def test_derive_titles_empty_fields_coerced(monkeypatch):
    """Valid JSON with empty/missing fields -> '' sentinels (caller applies fallback)."""
    fake = _CallCounter(response=json.dumps({"title": "", "title_impact": None}))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)
    out = bp.derive_titles("t", "i", "a", object(), model="claude-sonnet-4-6")
    assert out["title"] == ""
    assert out["title_impact"] == ""

    fake2 = _CallCounter(response=json.dumps({"something_else": "nope"}))
    monkeypatch.setattr(bp, "_llm_call", fake2, raising=True)
    out2 = bp.derive_titles("t", "i", "a", object(), model="claude-sonnet-4-6")
    assert out2 == {"title": "", "title_impact": ""}


# ──────────────────────────────────────────────────────────────────────────────
# generate_from_blocks — title wiring + call-site fail-open
# ──────────────────────────────────────────────────────────────────────────────

def _stub_phases(monkeypatch, *, tech_lead="TECH LEAD BODY", impact_lead="IMPACT LEAD BODY"):
    """Stub Phase B/C/E so generate_from_blocks reaches the title step with zero live egress."""
    structure = {"sections": {"read_this_skip_the_rest": {"blocks": [], "rhetorical_note": ""}}}
    monkeypatch.setattr(bp, "phase_b_structure", lambda *a, **k: structure, raising=True)

    def _fake_render(section_name, spec, blocks_data, angle, llm_client, model=None, audience=None):
        return tech_lead if audience == "technical" else impact_lead

    monkeypatch.setattr(bp, "phase_c_render", _fake_render, raising=True)
    monkeypatch.setattr(
        bp, "phase_e_voice_check",
        lambda *a, **k: {"score": None, "status": "not_scored", "observations": []},
        raising=True,
    )


def _blocks_data():
    return {"blocks": [{"category": "payments", "extraction_id": "e1"}], "summary": {"n": 1}}


def test_generate_from_blocks_happy_path_sets_titles(monkeypatch):
    """When derive_titles succeeds, the returned dict carries non-empty title + title_impact."""
    _stub_phases(monkeypatch)
    fake = _CallCounter(response=json.dumps({
        "title": "STRAT TITLE", "title_impact": "IMPACT TITLE",
    }))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)

    out = bp.generate_from_blocks(
        _blocks_data(), angle="the angle", llm_client=object(),
        model_structure="deepseek-chat", model_prose="claude-sonnet-4-6",
        model_voice="deepseek-chat",
    )
    assert "error" not in out
    assert out["title"] == "STRAT TITLE"
    assert out["title_impact"] == "IMPACT TITLE"
    # The leads passed to derive_titles must be the read_this_skip_the_rest sections.
    assert "TECH LEAD BODY" in fake.calls[0]["user"]
    assert "IMPACT LEAD BODY" in fake.calls[0]["user"]


def test_generate_from_blocks_fail_open_on_llm_raise(monkeypatch):
    """_llm_call raising inside derive_titles -> generate_from_blocks still returns, '' sentinels."""
    _stub_phases(monkeypatch)
    fake = _CallCounter(raises=RuntimeError("proxy down"))
    monkeypatch.setattr(bp, "_llm_call", fake, raising=True)

    out = bp.generate_from_blocks(
        _blocks_data(), angle="a", llm_client=object(),
        model_prose="claude-sonnet-4-6",
    )
    assert "error" not in out
    assert out["title"] == ""
    assert out["title_impact"] == ""
    # The rest of the pipeline output is intact.
    assert out["content_markdown"]
    assert out["content_markdown_impact"]


def test_generate_from_blocks_fail_open_on_unparseable(monkeypatch):
    _stub_phases(monkeypatch)
    monkeypatch.setattr(bp, "_llm_call", _CallCounter(response="garbage {{"), raising=True)
    out = bp.generate_from_blocks(
        _blocks_data(), angle="a", llm_client=object(), model_prose="claude-sonnet-4-6",
    )
    assert out["title"] == ""
    assert out["title_impact"] == ""


def test_generate_from_blocks_fail_open_on_empty_fields(monkeypatch):
    _stub_phases(monkeypatch)
    monkeypatch.setattr(
        bp, "_llm_call",
        _CallCounter(response=json.dumps({"title": "", "title_impact": ""})),
        raising=True,
    )
    out = bp.generate_from_blocks(
        _blocks_data(), angle="a", llm_client=object(), model_prose="claude-sonnet-4-6",
    )
    assert out["title"] == ""
    assert out["title_impact"] == ""


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
