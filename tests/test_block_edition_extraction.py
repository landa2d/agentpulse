#!/usr/bin/env python3
"""
quick-261027-lyn Task 2 — behavior-neutrality proof for the generate_block_edition() convergence.

The block pipeline has TWO code paths in newsletter_poller.process_task:
  1. the block-PRIMARY branch (`if _use_block_pipeline:`) — runs ONLY when block_pipeline.enabled
     is true, i.e. NEVER in prod today;
  2. the A/B-SHADOW branch (`if not _use_block_pipeline and ab_comparison:`) — the ONLY block path
     that has ever run in prod (writes a held shadow row).

Both branches inline the identical sequence: select_blocks → editorial_prepass_from_blocks →
angle-fallback → generate_from_blocks. This plan converges them onto ONE shared helper
`generate_block_edition()` so the eventual flip runs the same battle-tested code the shadow runs
today. The refactor MUST be behavior-neutral: block_pipeline.enabled stays false and the shadow row
shape (title prefix, status='held', do_not_publish, data_snapshot keys, pipeline_version) is
byte-identical to the pre-refactor code.

Per the Task-1 verdict (case (b)): the block-PRIMARY branch gains an explicit editorial-title step
(reusing the block prepass angle, no new LLM call) so a FUTURE single-pass deletion does not strip
editorial titles. The A/B-shadow title path is UNCHANGED (still prefixes the single-pass title).

This imports the REAL newsletter_poller module (conftest-preloaded) — no re-implementation
(the test_19 rule: a copy could pass while production regresses). Source-level assertions use the
REAL file text. ZERO live egress, ZERO live DB.
"""
import json
import re
import sys
from pathlib import Path

import pytest

NL_DIR = Path(__file__).resolve().parent.parent / "docker" / "newsletter"
if str(NL_DIR) not in sys.path:
    sys.path.insert(0, str(NL_DIR))

import newsletter_poller as nl  # noqa: E402 — the REAL module (conftest-preloaded)

_POLLER_PATH = NL_DIR / "newsletter_poller.py"
_POLLER_SRC = _POLLER_PATH.read_text()
_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "agentpulse-config.json"


# ──────────────────────────────────────────────────────────────────────────────
# Test A — helper exists and is the single source of truth (both branches call it)
# ──────────────────────────────────────────────────────────────────────────────

def test_generate_block_edition_is_defined():
    """The shared helper is defined in the REAL module (not a test copy)."""
    assert hasattr(nl, "generate_block_edition"), \
        "generate_block_edition must be a module-level helper in newsletter_poller"
    assert callable(nl.generate_block_edition)
    assert "def generate_block_edition" in _POLLER_SRC


def test_both_branches_call_the_helper():
    """Exactly 2 call sites (primary + shadow); def + 2 calls => >=3 grep hits."""
    hits = _POLLER_SRC.count("generate_block_edition(")
    assert hits >= 3, (
        f"expected >=3 'generate_block_edition(' occurrences (1 def + 2 call sites), got {hits}"
    )


def test_raw_three_call_sequence_no_longer_inline_in_process_task():
    """
    The duplicated raw select_blocks -> editorial_prepass_from_blocks -> generate_from_blocks
    sequence must no longer appear INLINE inside process_task's two block branches — it now lives
    ONLY inside generate_block_edition. We scope to process_task so the helper body itself (which
    legitimately contains the sequence once) is excluded.
    """
    m = re.search(r"\ndef process_task\(", _POLLER_SRC)
    assert m, "process_task not found"
    # process_task ends at the next top-level def
    rest = _POLLER_SRC[m.start() + 1:]
    end = re.search(r"\ndef [a-zA-Z_]", rest)
    process_task_body = rest[: end.start()] if end else rest

    # Inside process_task, generate_from_blocks must only appear via the helper call,
    # never as the inline raw generation call it used to be.
    assert "generate_from_blocks(" not in process_task_body, (
        "generate_from_blocks( must not appear inline in process_task — "
        "it belongs inside generate_block_edition now"
    )
    assert "editorial_prepass_from_blocks(" not in process_task_body, (
        "editorial_prepass_from_blocks( must not appear inline in process_task — "
        "it belongs inside generate_block_edition now"
    )
    # Both block branches must route through the helper.
    assert process_task_body.count("generate_block_edition(") >= 2, (
        "both block branches (primary + A/B shadow) must call generate_block_edition"
    )


# ──────────────────────────────────────────────────────────────────────────────
# Test B — behavior-neutral shadow shape: the helper returns the fields the shadow consumes
# ──────────────────────────────────────────────────────────────────────────────

def _stub_block_seams(monkeypatch, *, angle_from_prepass="BLOCK ANGLE"):
    """Patch the lazy-imported block seams on newsletter_poller to known values."""
    blocks_data = {
        "blocks": [{"id": "b1"}, {"id": "b2"}],
        "summary": {"n": 2},
        "tracked_entity_signals": [],
        "tool_stats": [],
        "predictions": [],
    }
    block_editorial = {"chosen_angle": angle_from_prepass, "reasoning": "r"}
    bp_result = {
        "content_markdown": "TECH BODY",
        "content_markdown_impact": "IMPACT BODY",
        "voice_score": {"tech": 0.9},
    }

    import block_selection as bs
    import block_pipeline as bp
    monkeypatch.setattr(bs, "select_blocks", lambda *a, **k: blocks_data, raising=True)
    monkeypatch.setattr(bp, "editorial_prepass_from_blocks", lambda *a, **k: block_editorial, raising=True)
    monkeypatch.setattr(bp, "generate_from_blocks", lambda *a, **k: bp_result, raising=True)
    return blocks_data, block_editorial, bp_result


def test_helper_returns_shadow_consumed_fields(monkeypatch):
    """
    Given stubbed seams, the helper returns a dict carrying the data the shadow row +
    data_snapshot consume: blocks_data (summary), the prepass (block_prepass), the chosen angle,
    and the bp_result (content_markdown / content_markdown_impact / voice_score).
    """
    blocks_data, block_editorial, bp_result = _stub_block_seams(monkeypatch)

    bp_cfg = {
        "model_prepass": "deepseek-chat",
        "model_prose": "deepseek-chat",
        "model_voice": "deepseek-chat",
        "model_structure": "deepseek-chat",
    }
    out = nl.generate_block_edition(
        supabase=object(),
        deepseek_client=object(),
        claude_client=object(),
        input_data={"narrative_context": {}, "avoided_themes": []},
        bp_config=bp_cfg,
        edition=99,
    )
    # The helper surfaces the four pieces both call sites need to build their rows.
    assert out["blocks_data"] is blocks_data
    assert out["block_editorial"] == block_editorial
    assert out["block_angle"] == "BLOCK ANGLE"
    assert out["bp_result"] == bp_result
    # It must NOT itself emit a shadow prefix / status — that's the call site's job.
    assert "[BLOCK PIPELINE A/B]" not in json.dumps(out)


def test_shadow_row_shape_markers_unchanged_in_source():
    """
    The A/B-shadow row the processor's auto-publish gate reads must be byte-identical in shape:
    the six shadow markers + title prefix must still be constructed in process_task.
    """
    assert "[BLOCK PIPELINE A/B] " in _POLLER_SRC, "shadow title prefix must remain"
    assert '"status": "held"' in _POLLER_SRC, "shadow status='held' must remain"
    assert '"do_not_publish": True' in _POLLER_SRC, "shadow do_not_publish must remain"
    assert '"ab_comparison": True' in _POLLER_SRC, "shadow data_snapshot.ab_comparison must remain"
    assert '"pipeline_version": "block_v1"' in _POLLER_SRC, "shadow pipeline_version must remain"
    # quick-261109-ekj (EKJ-TITLE-01): the shadow title now PREFERS the block-derived title
    # (bp_result) and falls back to the borrowed single-pass result title only when empty.
    # The borrowed single-pass title must still be present as the fail-open path.
    assert "result.get('title', '')" in _POLLER_SRC, \
        "shadow title must still fall back to the single-pass result title (fail-open)"
    assert "bp_result.get('title')" in _POLLER_SRC, \
        "shadow title must now prefer the block-derived title (bp_result)"


# ──────────────────────────────────────────────────────────────────────────────
# Test C — case-(b) title step: block-PRIMARY no longer hardcodes ONLY AgentPulse #N
# ──────────────────────────────────────────────────────────────────────────────

def test_primary_branch_sources_editorial_title_not_only_placeholder():
    """
    Per the quick-261109-ekj (EKJ-TITLE-01) supersession of the case-(b) verdict, the block-PRIMARY
    branch must source its strategic AND impact editorial titles from the block pipeline's own
    DERIVED titles (bp_result.get('title') / bp_result.get('title_impact')), falling back to the
    EXISTING chain — the block prepass angle trimmed, then AgentPulse #N — when empty. We assert the
    primary branch references bp_result for its title AND still keeps the AgentPulse #N fallback.
    """
    m = re.search(r"if _use_block_pipeline:", _POLLER_SRC)
    assert m, "primary block branch guard not found"
    # scope to the primary branch region (guard -> the single-pass 'if not _use_block_pipeline:' join)
    region = _POLLER_SRC[m.start():]
    end = re.search(r"\n        if not _use_block_pipeline:\n            # ", region)
    primary_region = region[: end.start()] if end else region[:6000]

    # The AgentPulse #N fallback token must still exist (fail-open).
    assert 'f"AgentPulse #{edition}"' in primary_region, "AgentPulse #N fail-open fallback must remain"
    # The editorial title must now be derived from the block path's OWN title (bp_result), not ONLY
    # the angle/placeholder.
    assert "bp_result.get('title')" in primary_region, \
        "primary branch must prefer the block-derived title (bp_result.get('title'))"
    assert "bp_result.get('title_impact')" in primary_region, \
        "primary branch must prefer the block-derived impact title (bp_result.get('title_impact'))"
    # The existing block-prepass-angle fallback is still referenced (fail-open chain).
    assert ("block_editorial" in primary_region) or ("block_angle" in primary_region), \
        "primary branch must keep its block prepass angle fallback (block_editorial/block_angle)"
    # A dedicated title helper/derivation marker so the intent is explicit & greppable.
    assert "_block_editorial_title" in primary_region or "editorial title" in primary_region.lower(), \
        "primary branch must have an explicit editorial-title step (greppable marker/comment)"


def test_shadow_title_prefers_block_title_falls_back_to_single_pass():
    """
    quick-261109-ekj (EKJ-TITLE-01) SUPERSEDES the old "shadow title path UNCHANGED" assertion:
    the A/B-shadow title now PREFERS the block-derived title (bp_result) and falls back to the
    borrowed single-pass result title when the block title is empty — KEEPING the
    `[BLOCK PIPELINE A/B] ` prefix. This encodes the new provenance; the borrowed single-pass
    title remains the fail-open path.
    """
    assert "f\"[BLOCK PIPELINE A/B] {bp_result.get('title') or result.get('title', '')}\"" in _POLLER_SRC
    assert "f\"[BLOCK PIPELINE A/B] {bp_result.get('title_impact') or result.get('title_impact', '')}\"" in _POLLER_SRC


# ──────────────────────────────────────────────────────────────────────────────
# Test D — enabled still false (the flip did NOT happen)
# ──────────────────────────────────────────────────────────────────────────────

def test_block_pipeline_still_disabled():
    cfg = json.loads(_CONFIG_PATH.read_text())
    assert cfg["block_pipeline"]["enabled"] is False, \
        "block_pipeline.enabled MUST remain false — this plan is flip PREP, not the flip"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
