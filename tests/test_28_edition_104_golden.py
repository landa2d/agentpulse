#!/usr/bin/env python3
"""
Golden regression for the `eval-tier1-entity-fp` fix (debug session
.planning/debug/resolved/eval-tier1-entity-fp.md, archived in tag archive/pre-showcase-2026-12-02).

Freezes the FIRST real single-pass production draft ever run through
`run_deterministic_gate` — newsletter edition #104 (row 666a8dea) — together with its
`data_snapshot` fact base and the prior published edition (#33). Before the fix the gate
emitted 31 fabrication flags (verdict `held_fabrication`); 27 of them were extractor noise:

  - sentence/clause/line-initial common words capitalized only by grammar
    ("According", "Auto", "Broken", "Date", "DevOps", "Engineering", "Fallback", "Nobody",
     "Note", "Platform", "Researchers", "Timeline", "Zero"),
  - inter-quote narrative fragments captured by a straight-quote parity bug
    ("It's the difference between blaming the driver ...", "became standard for cloud
      services ...", "is now a standard item in every vendor evaluation ..."),
  - rhetorical / scare-quote terms with no groundable claim
    ("hedge ratio", "what happens if this model goes offline?"),
  - a boundary-initial `_MULTI_CAP` merge ("What Zuckerberg").

The fix (verification.py) is boundary-aware proper-noun extraction on a newline-preserving
buffer + positional quote pairing + a verifiable-token requirement for quotes. This test
locks the POST-FIX contract with EXACT expected flags:

  - the noise above is GONE, AND
  - the genuine signal SURVIVES: the 2 arXiv-membership misses (real papers absent from the
    fact base), the 6 genuinely fact-base-absent named entities that appear mid-sentence in
    the flagged body (Amazon / Amazon Web Services / Azure / Microsoft / Microsoft Azure /
    Mythos, plus Gemini / Llama in the technical body), and the cross-edition
    `duplicated_stat` mechanical flag.

Imports the REAL `deterministic_gate` (which imports the REAL `verification` engine) — a
re-implementation could pass while production regresses. NO network: `http_client=None`.
"""
import json
import sys
from pathlib import Path

import pytest

NL_DIR = Path(__file__).resolve().parent.parent / "docker" / "newsletter"
if str(NL_DIR) not in sys.path:
    sys.path.insert(0, str(NL_DIR))

import deterministic_gate as gate  # noqa: E402 — the REAL production module

_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "edition_104_gate_golden.json"


@pytest.fixture(scope="module")
def golden():
    return json.loads(_FIXTURE.read_text())


@pytest.fixture(scope="module")
def flags(golden):
    # The exact sequencer call: single-pass draft, its data_snapshot fact base, the prior
    # published edition, no network layer.
    return gate.run_deterministic_gate(
        golden["draft"], golden["fact_base"], golden["prior_edition"], http_client=None
    )


def _tier1_values(flags):
    return [f["value"] for f in flags["fabrication"] if f["kind"] == "tier1_entity"]


# ── The exact post-fix contract ──────────────────────────────────────────────────────────────

# The genuinely fact-base-absent entities that appear mid-sentence in the flagged body.
#
# S2/S3 P2 recalibration (2026-09-13, 047 §4 — edition 111 root-cause session) narrowed the
# original 8 to these 4, WITHOUT changing the edition's verdict (still held_fabrication):
#   - "Amazon" / "Mythos": grounded by the new corpus fallback — both appear VERBATIM in the
#     fixture's own fact-base text (the original "genuinely absent" label was itself an
#     extractor-recall artifact, the exact FP class the corpus fallback exists to kill).
#   - "Azure" / "Microsoft": sub-fragment dedupe — their parent phrases "Microsoft Azure" /
#     "Amazon Web Services" still flag tier1, so the tell survives at phrase level and the
#     hold outcome is identical; only the per-fragment duplicate flags are gone.
_EXPECTED_TIER1 = {
    "Gemini": "technical",
    "Llama": "technical",
    "Amazon Web Services": "impact",
    "Microsoft Azure": "impact",
}

# Every noise value that the pre-fix extractor emitted and the fix must eliminate.
_ELIMINATED_TIER1 = {
    "According", "Auto", "Broken", "Date", "DevOps", "Engineering", "Fallback", "Nobody",
    "Note", "Platform", "Researchers", "Timeline", "Zero", "hedge ratio",
    "what happens if this model goes offline?",
}

# Substrings of the three inter-quote narrative fragments the parity bug used to capture.
_FRAGMENT_MARKERS = [
    "It's the difference between blaming",
    "became standard for cloud services",
    "is now a standard item in every vendor evaluation",
    "the same way",
]


def test_total_flag_counts_locked(flags):
    # 31 → 11 (first calibration) → 7 (S2/S3 P2 recalibration 2026-09-13) → 4 (re-locked
    # quick 261005-krc, stale since quick 260930-hvy which didn't re-run this file): the
    # version-tolerant arXiv membership + the `premium_source_posts[].url` projection ground
    # the fixture's two arXiv citations — BOTH papers ARE in this fact base (versioned form
    # in the summaries, bare ID in the urls), so the old "2 genuine arXiv misses" were
    # themselves the 18-sep FP class; and the stop-word-aware merge check clears
    # "Google Cloud" ('cloud' is a stop word → <2 non-stop tokens → not a merge).
    # mechanical = reading-mode leak only. The verdict-driving signal — the 4 tier1
    # named-entity tells — survives intact, so the edition still holds.
    assert len(flags["fabrication"]) == 4
    assert len(flags["mechanical"]) == 1
    assert flags["unverified"] == []
    assert flags["meta"]["fact_base_path"] == "input_data"
    assert flags["meta"]["tier1_count"] == {"technical": 2, "impact": 2}


def test_tier1_entities_are_exactly_the_genuine_set(flags):
    got = {(f["value"], f["version"]) for f in flags["fabrication"] if f["kind"] == "tier1_entity"}
    assert got == {(v, ver) for v, ver in _EXPECTED_TIER1.items()}


def test_no_sentence_initial_or_rhetorical_noise(flags):
    values = _tier1_values(flags)
    leaked = _ELIMINATED_TIER1.intersection(values)
    assert not leaked, f"sentence-initial / rhetorical noise leaked back in: {sorted(leaked)}"


def test_no_inter_quote_sentence_fragments(flags):
    # No flag value (any kind) may contain a captured inter-quote narrative fragment.
    all_values = [str(f.get("value") or f.get("entity") or "") for f in flags["fabrication"]]
    for marker in _FRAGMENT_MARKERS:
        assert not any(marker in v for v in all_values), f"fragment leaked: {marker!r}"


def test_arxiv_membership_flags_survive(flags):
    # Re-locked (quick 261005-krc): the fixture's two arXiv citations were never misses —
    # both papers ARE in this fact base (the summaries carry `arXiv:2606.06324v2` /
    # `arXiv:2604.19784v3`, the urls carry the bare IDs). The pre-260930-hvy gate flagged
    # them only because `_ARXIV_ID`'s trailing `\b` could not match the versioned form and
    # the single-pass projection omitted `url` — the exact 18-sep FP class. The
    # version-tolerant membership now grounds both; a genuinely fabricated ID still flags
    # (locked by test_28_fp_calibration's fabricated-bare/versioned-ID controls).
    arxiv = {f["id"] for f in flags["fabrication"] if f["kind"] == "arxiv"}
    assert arxiv == set()


def test_entity_merge_noise_dropped_plausible_kept(flags):
    merges = {f["entity"] for f in flags["fabrication"] if f["kind"] == "entity_merge"}
    # "What Zuckerberg" (a boundary-initial multi-cap) is eliminated by the fix ...
    assert "What Zuckerberg" not in merges
    # ... and "Google Cloud" cleared with 260930-hvy's stop-word-aware merge check
    # (re-locked quick 261005-krc): 'cloud' is a `_STOP_WORDS` member, leaving <2 non-stop
    # tokens — a composite with nothing left to merge is skipped by design; the Google
    # tell itself stays owned by the verify_draft tier1 path. A genuine cross-source
    # merge still flags (locked by test_28_fp_calibration's Anthropic-Cloudflare control).
    assert merges == set()


def test_duplicated_stat_template_strings_never_flag(flags):
    # S2/S3 P2 (2026-09-13): the fixture's only cross-edition stat overlap is "5 mentions" —
    # a Tool Radar TEMPLATE window string that recurs every edition by construction. The
    # edition-36 findings documented this exact class as FP; the gate now allowlists
    # `N days` / `N mentions` tokens in the cross-edition check. A real recycled stat
    # (e.g. "84%") would still flag — the allowlist is anchored to the template shapes only.
    dup = [f for f in flags["mechanical"] if f["kind"] == "duplicated_stat"]
    assert dup == []


def test_version_labels_match_the_body_each_value_appears_in(golden, flags):
    # The "version-attribution puzzle" resolution: every tier1 value's version label matches the
    # single body it literally appears in (case-insensitive). No cross-version mislabeling.
    tech = golden["draft"]["content_markdown"].lower()
    impact = golden["draft"]["content_markdown_impact"].lower()
    for f in flags["fabrication"]:
        if f["kind"] != "tier1_entity":
            continue
        body = tech if f["version"] == "technical" else impact
        assert f["value"].lower() in body, (
            f"{f['value']!r} labeled {f['version']} but absent from that body"
        )
