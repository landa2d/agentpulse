#!/usr/bin/env python3
"""
Quick 260930-hvy — FP-calibration regression suite for `run_deterministic_gate`.

Locks the three fixes for the documented 18/22-sep false-positive classes that held
editions 112 and 113 (all 16 stored flags reproduced offline before fixing):

  1. arXiv version tolerance (GATE-04): a source summary carrying ONLY the versioned form
     (`arXiv:2608.22808v4 ...`, the arXiv RSS shape) must ground a bare body citation, and
     the single-pass fact base must also see `premium_source_posts[].url` (which carries
     the bare ID). A fabricated ID must STILL flag — including a *versioned* fabricated ID,
     which escaped the unpatched gate entirely (false-negative regression case).
  2. World-knowledge allowlist: generic proper nouns the writer uses as context
     (LinkedIn, Hacker News, GDPR, Canberra, Patriot Act, ...) must not be promoted to
     CONFIRMED FABRICATION when absent from the week's sources. An unknown invented
     product/company must STILL flag tier-1.
  3. Stop-word-aware entity merge (GATE-05): markdown paren-stripping artifacts like
     "Cointelegraph September" (from "Cointelegraph (September 25, 2026)") must not flag
     as a cross-source merge; a genuine cross-source composite must STILL flag.

Same import discipline as test_28_deterministic_gate: the REAL production modules, no
network (`http_client=None`), in-memory fixture dicts only.
"""
import sys
from pathlib import Path

import pytest

NL_DIR = Path(__file__).resolve().parent.parent / "docker" / "newsletter"
if str(NL_DIR) not in sys.path:
    sys.path.insert(0, str(NL_DIR))

import deterministic_gate as gate  # noqa: E402


@pytest.fixture(autouse=True)
def _stub_dns(monkeypatch):
    """No live DNS/egress (mirrors test_28's autouse stub)."""
    monkeypatch.setattr(gate, "_resolve_host", lambda host: ["93.184.216.34"])


def _make_draft(*, content_markdown="", content_markdown_impact="",
                pipeline_version="single_pass"):
    return {
        "title": "Test Edition",
        "title_impact": "Test Edition (Impact)",
        "content_markdown": content_markdown,
        "content_markdown_impact": content_markdown_impact,
        "pipeline_version": pipeline_version,
    }


def _single_pass_fact_base(*, premium_source_posts=None, section_b_emerging=None,
                           clusters=None, trending_tools=None, predictions=None):
    return {
        "premium_source_posts": premium_source_posts or [],
        "section_b_emerging": section_b_emerging or [],
        "clusters": clusters or [],
        "trending_tools": trending_tools or [],
        "predictions": predictions or [],
    }


def _body(sentence: str) -> str:
    return f"{gate.BODY_START_MARKER}\n\n{sentence}\n"


def _arxiv_flags(flags, version="technical"):
    return [f for f in flags["fabrication"]
            if f.get("kind") == "arxiv" and f.get("version") == version]


def _merge_flags(flags):
    return [f for f in flags["fabrication"] if f.get("kind") == "entity_merge"]


def _tier1_values(flags):
    return {f.get("value") for f in flags["fabrication"] if f.get("kind") == "tier1_entity"}


# ── Class 1: arXiv version tolerance ─────────────────────────────────────────


def _arxiv_fact_base(summary):
    return _single_pass_fact_base(premium_source_posts=[{
        "title": "Agent security paper",
        "summary": summary,
        "source_display": "arXiv",
        "url": "https://arxiv.org/abs/2608.22808",
    }])


def test_versioned_source_grounds_bare_body_id():
    """arXiv RSS summaries carry ONLY the vN form; a bare body citation must be clean."""
    draft = _make_draft(content_markdown=_body(
        "A new paper (arXiv 2608.22808) examined agent sandbox escapes."))
    fb = _arxiv_fact_base("arXiv:2608.22808v4 Announce Type: new. Sandbox escapes examined.")
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert _arxiv_flags(flags) == []


def test_url_field_grounds_bare_body_id():
    """The post's `url` carries the bare ID even when the summary text lacks any ID."""
    draft = _make_draft(content_markdown=_body(
        "A new paper (arXiv 2608.22808) examined agent sandbox escapes."))
    fb = _arxiv_fact_base("Sandbox escapes examined, no id in this text.")
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert _arxiv_flags(flags) == []


def test_fabricated_bare_id_still_flags():
    draft = _make_draft(content_markdown=_body(
        "A new paper (arXiv 2609.99999) examined agent sandbox escapes."))
    fb = _arxiv_fact_base("arXiv:2608.22808v4 Announce Type: new.")
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert {f["id"] for f in _arxiv_flags(flags)} == {"2609.99999"}


def test_fabricated_versioned_id_still_flags():
    """False-negative regression: a vN-suffixed fabricated ID ESCAPED the unpatched gate."""
    draft = _make_draft(content_markdown=_body(
        "A new paper (arXiv 2609.88888v2) examined agent sandbox escapes."))
    fb = _arxiv_fact_base("arXiv:2608.22808v4 Announce Type: new.")
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert {f["id"] for f in _arxiv_flags(flags)} == {"2609.88888"}


# ── Class 2: world-knowledge allowlist ───────────────────────────────────────


def test_world_knowledge_nouns_do_not_flag():
    """The 18-sep FP set: generic platforms/laws/places used as prose context."""
    draft = _make_draft(content_markdown=_body(
        "The campaign spread via fake job offers on LinkedIn, drew a long thread on "
        "Hacker News, and raised questions under GDPR and the Patriot Act, reaching "
        "officials in Canberra."))
    fb = _single_pass_fact_base(premium_source_posts=[{
        "title": "Phishing campaign hits crypto firms",
        "summary": "Fake recruiter campaign targets employees of crypto companies.",
        "source_display": "Newswire", "url": "https://example.com/a",
    }])
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    offenders = _tier1_values(flags) & {
        "LinkedIn", "Hacker News", "GDPR", "Patriot Act", "Canberra"}
    assert offenders == set()


def test_unknown_entity_still_flags_tier1():
    """The allowlist must not weaken the gate for genuinely invented names."""
    draft = _make_draft(content_markdown=_body(
        "Meanwhile Zorblatt Dynamics shipped its agent escrow product to lukewarm reviews."))
    fb = _single_pass_fact_base(premium_source_posts=[{
        "title": "Unrelated post", "summary": "Nothing relevant here.",
        "source_display": "Newswire", "url": "https://example.com/b",
    }])
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert any("Zorblatt" in (f.get("value") or "")
               for f in flags["fabrication"] if f.get("kind") == "tier1_entity")


# ── Class 3: stop-word-aware entity merge ────────────────────────────────────


def test_paren_date_artifact_does_not_flag_merge():
    """"Cointelegraph (September 25, 2026)" strips to "Cointelegraph September" — a
    tokenizer artifact, not a cross-source merge ('september' is a stop word)."""
    draft = _make_draft(content_markdown=_body(
        "The breach was disclosed, according to Cointelegraph (September 25, 2026), "
        "after the fix shipped."))
    fb = _single_pass_fact_base(premium_source_posts=[
        {"title": "Breach disclosed", "summary": "Cointelegraph reported the breach.",
         "source_display": "Cointelegraph", "url": "https://example.com/c"},
        {"title": "Timeline", "summary": "The fix shipped in September after review.",
         "source_display": "Newswire", "url": "https://example.com/d"},
    ])
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert not any(f.get("entity") == "Cointelegraph September" for f in _merge_flags(flags))


def test_genuine_cross_source_merge_still_flags():
    """A composite whose non-stop parts live in two DIFFERENT sources must still flag."""
    draft = _make_draft(content_markdown=_body(
        "The headline act was Anthropic Cloudflare, a partnership nobody announced."))
    fb = _single_pass_fact_base(premium_source_posts=[
        {"title": "Model news", "summary": "Anthropic shipped a model update.",
         "source_display": "Newswire", "url": "https://example.com/e"},
        {"title": "Infra news", "summary": "Cloudflare had an outage postmortem.",
         "source_display": "Newswire", "url": "https://example.com/f"},
    ])
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert any(f.get("entity") == "Anthropic Cloudflare" for f in _merge_flags(flags))


# ── Class 4: edition #114 FP classes (quick 261005-krc) ──────────────────────
#
# Edition #114 (2026-10-02, both pipelines held; operator confirms all holds were FPs):
#   1. `"Worse Together,"` — a tier-1 QUOTE whose American clause comma (typeset INSIDE
#      the quotes) made it unmatchable against the ingested title, which reads
#      `Worse Together: How ...` (colon, no comma). Sentence mechanics, not claim content.
#   2. `European` — a demonym used mid-sentence as prose context ("European enterprises").
#   3. `Geneva` / `San Francisco` — world geography as prose context (block_v1 shadow;
#      the shadow fact base is NOT persisted — 260930-hvy forensic gap — so this class is
#      covered here with a synthetic blocks fact base, never re-evaled offline).
# Tests 4-6 are negative controls: the fix must NOT weaken the gate for fabrications.


def _unrelated_fact_base():
    return _single_pass_fact_base(premium_source_posts=[{
        "title": "Unrelated post", "summary": "Nothing relevant here.",
        "source_display": "Newswire", "url": "https://example.com/z",
    }])


def test_quote_trailing_comma_grounds_against_colon_title():
    """FP repro 1: the clause comma inside the quotes must not unground a real title."""
    draft = _make_draft(content_markdown=_body(
        'He cites "Worse Together," a paper on multi-agent breakdowns.'))
    fb = _single_pass_fact_base(premium_source_posts=[{
        "title": "Multi-agent teams paper",
        "summary": "Worse Together: How Performance Breaks Down in Multi-User "
                   "Multi-Agent Teams (arXiv 2610.00583)",
        "source_display": "arXiv", "url": "https://arxiv.org/abs/2610.00583",
    }])
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert [f for f in flags["fabrication"] if f.get("kind") == "tier1_entity"] == []


def test_demonym_mid_sentence_does_not_flag():
    """FP repro 2: 'European' used mid-sentence as a demonym is world knowledge."""
    draft = _make_draft(content_markdown=_body(
        "Analysts say the shift hits European enterprises hardest."))
    fb = _unrelated_fact_base()
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert _tier1_values(flags) == set()


def test_context_geography_block_path_does_not_flag():
    """FP repro 3 (BLOCK path): world geography as prose context must not flag tier-1."""
    draft = _make_draft(content_markdown=_body(
        "The outage knocked out UNCTAD's servers in Geneva while labs in "
        "San Francisco kept shipping."))
    fb = {"blocks": [{
        "description": "A new UNCTAD trade report covers autonomous agent commerce.",
        "named_entities": ["UNCTAD"],
    }]}
    flags = gate.run_deterministic_gate(draft, fb, None, http_client=None)
    assert _tier1_values(flags) & {"Geneva", "San Francisco"} == set()


def test_fabricated_multiword_entity_still_flags_tier1():
    """Negative control 4: an invented multi-word entity must STILL flag tier-1."""
    draft = _make_draft(content_markdown=_body(
        "Rumors swirled about the deal with Zenith Dynamics Labs closing this week."))
    flags = gate.run_deterministic_gate(draft, _unrelated_fact_base(), None,
                                        http_client=None)
    assert any(f.get("value") == "Zenith Dynamics Labs" and f.get("kind") == "tier1_entity"
               for f in flags["fabrication"])


def test_fabricated_compound_on_allowlisted_token_still_flags():
    """Negative control 5: 'geneva' allowlisted != 'geneva protocol labs' allowlisted —
    exact-membership semantics mean a fabricated compound built ON an allowlisted token
    must STILL flag tier-1."""
    draft = _make_draft(content_markdown=_body(
        "Settlement rails from Geneva Protocol Labs reached beta last week."))
    flags = gate.run_deterministic_gate(draft, _unrelated_fact_base(), None,
                                        http_client=None)
    assert any(f.get("value") == "Geneva Protocol Labs" and f.get("kind") == "tier1_entity"
               for f in flags["fabrication"])


def test_fabricated_quote_with_trailing_comma_still_flags():
    """Negative control 6: edge-punct normalization must not GROUND a fabricated quote —
    a trailing comma inside a made-up quote still flags tier-1."""
    draft = _make_draft(content_markdown=_body(
        'The report warns "Zenith Dynamics clears most agent payments in milliseconds," '
        "without sourcing."))
    flags = gate.run_deterministic_gate(draft, _unrelated_fact_base(), None,
                                        http_client=None)
    assert any("clears most agent payments" in (v or "") for v in _tier1_values(flags))
