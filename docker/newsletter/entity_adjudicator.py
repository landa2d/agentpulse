"""Quick 261012-rik — entity-only fabrication-hold adjudication (PURE build-only module).

`adjudicate_entity_only_hold(draft, fact_base, entity_flags, llm_client, cfg) -> dict`
runs ONE governed judge-LLM call to decide whether a `held_fabrication` verdict that is
ENTIRELY tier1_entity flags is a false positive — world-knowledge prose vocabulary the writer
used as context (Canberra/Geneva/Pyongyang/YouTube and the like) that was simply absent from
that week's fact base. It downgrades the hold to `passed` ONLY when the judge explicitly
classifies EVERY flagged entity as a real-world referent used as prose context; any other
outcome (a confirmed fabrication, an error, a timeout, an unparseable/empty response, or an
incomplete verdict) keeps the hold — fail-closed, logged loud, recorded forensically.

PURITY CONTRACT (mirrors deterministic_gate.py / judge_loop.py):
  - NO supabase client, NO `edition_evals` write (run_edition_eval owns persistence).
  - NO live proxy client construction. The caller INJECTS `llm_client`, which MUST already
    authenticate as the governed `edition_eval` identity (the SAME client run_edition_eval
    hands run_layer2 — GOV-01). This module NEVER builds a client and NEVER reuses the
    newsletter service's own identity — that would bill the wrong wallet (T-rik-04).
  - NO container rebuild, NO status flip, NO verdict action (run_edition_eval owns that).

Every LLM call routes through `block_pipeline._llm_call` (proxied Anthropic/OpenAI-compatible);
the verdict parse uses `newsletter_poller.parse_llm_json` (raw -> fenced -> first balanced
object, FAIL LOUD). The per-source fact projection reuses
`deterministic_gate._fact_base_source_texts` (handles BOTH fact-base shapes — block_v1 blocks
and single_pass input_data) — the same seam judge_loop.py imports. Mirror those imports.

THE LOAD-BEARING RULE (fail-closed): `adjudicate_entity_only_hold` NEVER raises out. Every
failure path returns `downgrade=False` with a non-empty `error`. Only a complete, explicit
all-`context` verdict covering EVERY flagged entity returns `downgrade=True`.
"""

import logging
from typing import Any

from newsletter_poller import parse_llm_json
from block_pipeline import _llm_call
from deterministic_gate import _fact_base_source_texts

logger = logging.getLogger("newsletter")


# ── Bounds (mirror judge_loop.py's prompt-size discipline) ───────────────────────────────────
# Prose window radius around each flagged entity's first occurrence in its body. ~200 chars each
# side gives the judge enough surrounding sentence to tell "Canberra" (place used as context)
# from a load-bearing fabricated claim, without flooding the prompt with untrusted draft prose.
_WINDOW_RADIUS = 200
# Defensive cap on the total draft prose embedded into the prompt (mirrors judge_loop's
# _JUDGE_BODY_CHAR_CAP intent) — bounds untrusted model-generated text in the judge call.
_PROMPT_BODY_CHAR_CAP = 6000
# Cap on the per-source fact-base projection lines (mirrors judge_loop's _REVISE_SOURCE_CAP).
_FACT_SOURCE_CAP = 150

# The one-word verdict every flagged entity MUST carry to downgrade. Only an EXPLICIT "context"
# for EVERY entity downgrades; "fabricated", a missing entity, or any unknown label is NOT
# "context" (fail-closed).
_CONTEXT = "context"


ADJUDICATE_SYSTEM = (
    "You are the entity adjudicator for AgentPulse, a weekly intelligence brief about the AI "
    "agent economy. A deterministic fabrication gate flagged one or more named entities in a "
    "newsletter draft because they did not appear in this week's source fact base. Your single "
    "job: for EACH flagged entity, decide whether it is a real-world referent the writer used "
    'as prose CONTEXT (a well-known place, platform, company, standard, or person — e.g. '
    '"Canberra", "Geneva", "YouTube", "the Patriot Act") that happens to be absent from this '
    "week's fact base, OR a FABRICATED entity / a load-bearing specific claim that is NOT "
    "supported by the fact base and should not be published. World-knowledge vocabulary used "
    "as background is CONTEXT. A specific attributed claim, quote, statistic, product, or "
    "finding presented as sourced but absent from the fact base is FABRICATED. When unsure, "
    "answer fabricated. Respond ONLY with a single valid JSON object mapping each flagged "
    'entity string to exactly one of the two one-word verdicts "context" or "fabricated". No '
    "prose, no explanation, no markdown fences."
)


def _entity_values(entity_flags: list[dict]) -> list[str]:
    """Unique, order-preserving list of the flagged entity `value` strings. Skips flags with no
    usable string value defensively (never raises)."""
    seen: set[str] = set()
    values: list[str] = []
    for flag in entity_flags or []:
        if not isinstance(flag, dict):
            continue
        value = flag.get("value")
        if not isinstance(value, str):
            continue
        value = value.strip()
        if not value or value.lower() in seen:
            continue
        seen.add(value.lower())
        values.append(value)
    return values


def _prose_window(body: str, entity: str) -> str:
    """A bounded character window around the FIRST case-insensitive occurrence of `entity` in
    `body`. Returns an empty string when the entity cannot be located (never crashes) — the
    entity is still adjudicated, just without surrounding context."""
    if not body or not entity:
        return ""
    idx = body.lower().find(entity.lower())
    if idx < 0:
        return ""
    start = max(0, idx - _WINDOW_RADIUS)
    end = min(len(body), idx + len(entity) + _WINDOW_RADIUS)
    window = body[start:end].strip()
    # Collapse internal whitespace so the window reads as one bounded passage (and never a giant
    # multi-paragraph spill). The hard cap is a final defensive bound.
    return " ".join(window.split())[: _WINDOW_RADIUS * 2 + len(entity)]


def _build_user_prompt(draft: dict, fact_base: dict, entities: list[str]) -> str:
    """Compose the adjudication user prompt: EACH flagged entity with a slice of surrounding
    body prose, plus the available fact-base source lines. The body a given entity is located in
    is the version it was flagged on — we search BOTH bodies (technical = content_markdown,
    impact = content_markdown_impact) and take the first hit, so an entity flagged on either
    version gets a real window. Untrusted draft prose rides only INSIDE the prompt, never a log
    (T-rik-03)."""
    tech_body = (draft.get("content_markdown") or "")[:_PROMPT_BODY_CHAR_CAP]
    impact_body = (draft.get("content_markdown_impact") or "")[:_PROMPT_BODY_CHAR_CAP]

    entity_lines: list[str] = []
    for entity in entities:
        window = _prose_window(tech_body, entity) or _prose_window(impact_body, entity)
        if window:
            entity_lines.append(f'- "{entity}" — used in context: "...{window}..."')
        else:
            entity_lines.append(f'- "{entity}" — (no surrounding prose located in the draft)')

    source_texts = _fact_base_source_texts(fact_base) if isinstance(fact_base, dict) else []
    if source_texts:
        source_block = "\n".join(f"- {t}" for t in source_texts[:_FACT_SOURCE_CAP])
    else:
        source_block = "(no source fact lines available)"

    entities_json_hint = ", ".join(f'"{e}": "context"|"fabricated"' for e in entities)

    return (
        "FLAGGED ENTITIES (each with the surrounding draft prose where it appears):\n"
        f"{chr(10).join(entity_lines)}\n\n"
        "THIS WEEK'S FACT BASE (the only sourced material — anything attributed as sourced must "
        "be grounded here):\n"
        f"{source_block}\n\n"
        "For EACH flagged entity above, return exactly one of \"context\" or \"fabricated\". "
        "Respond ONLY with a JSON object of this shape (no prose, no fences):\n"
        f"{{{entities_json_hint}}}"
    )


def adjudicate_entity_only_hold(
    draft: dict, fact_base: dict, entity_flags: list[dict], llm_client, cfg: dict,
) -> dict:
    """Adjudicate an entity-ONLY fabrication hold with ONE governed judge call.

    Args:
        draft: {content_markdown, content_markdown_impact, ...} — both bodies are searched for
            the prose window around each flagged entity.
        fact_base: the ALREADY-CORRECT in-memory fact base (single_pass input_data OR a block_v1
            dict) — projected via `_fact_base_source_texts` for the prompt. Trusted verbatim.
        entity_flags: the list of tier1_entity fabrication-flag dicts (each has keys
            kind/value/version). The caller guarantees these are ALL kind == "tier1_entity".
        llm_client: the GOVERNED edition_eval client passed through from run_edition_eval
            (GOV-01). REQUIRED — never constructed here.
        cfg: the merged edition_eval config block (keys judge_model / judge_temperature /
            judge_max_tokens are top-level on it).

    Returns (the forensic record run_edition_eval persists in deterministic_flags):
        {
          "downgrade": bool,              # True ONLY on a complete explicit all-context verdict
          "adjudications": {entity: verdict},  # per-entity one-word verdicts the judge returned
          "error": str | None,            # non-None on EVERY fail-closed path
          "model": str,                   # the judge model used (for the forensic trail)
        }

    FAIL-CLOSED (the load-bearing rule): this function NEVER raises out. Every failure path
    returns downgrade=False with a non-empty error.
    """
    model = (cfg or {}).get("judge_model", "claude-sonnet-4-6")

    entities = _entity_values(entity_flags)
    if not entities:
        # Defensive: an entity-only hold with no usable entity values cannot be adjudicated — keep
        # the hold (fail-closed). This should not happen (the caller partitions on tier1_entity),
        # but never downgrade a hold we could not actually reason about.
        logger.warning(
            "entity_adjudication: no usable entity values in %d flag(s) — holding (fail-closed)",
            len(entity_flags or []),
        )
        return {"downgrade": False, "adjudications": {}, "error": "no adjudicable entities",
                "model": model}

    user = _build_user_prompt(draft, fact_base, entities)

    # ── The single governed judge call (reuse the injected edition_eval client — never build) ──
    try:
        text = _llm_call(
            llm_client, model, ADJUDICATE_SYSTEM, user,
            temperature=(cfg or {}).get("judge_temperature", 0.2),
            max_tokens=(cfg or {}).get("judge_max_tokens", 1500),
        )
    except Exception as e:
        # T-rik-02: an errored/timed-out judge call is NOT evidence — hold (fail-closed).
        logger.warning(
            "entity_adjudication: judge call failed for %d entit(ies) — holding (fail-closed): %s",
            len(entities), type(e).__name__,
        )
        return {"downgrade": False, "adjudications": {},
                "error": f"judge call raised: {type(e).__name__}: {e}", "model": model}

    # ── Robust JSON parse (FAILS LOUD → caught here and mapped to a held fail-closed outcome) ──
    try:
        parsed = parse_llm_json(text, context="entity_adjudication")
    except Exception as e:
        logger.warning(
            "entity_adjudication: unparseable judge response for %d entit(ies) — holding "
            "(fail-closed): %s", len(entities), type(e).__name__,
        )
        return {"downgrade": False, "adjudications": {},
                "error": f"unparseable judge response: {type(e).__name__}", "model": model}

    if not isinstance(parsed, dict) or not parsed:
        # An empty object (or a non-dict) adjudicates nothing — hold (fail-closed).
        logger.warning(
            "entity_adjudication: empty/non-dict judge verdict for %d entit(ies) — holding "
            "(fail-closed)", len(entities),
        )
        return {"downgrade": False, "adjudications": {},
                "error": "empty or non-object judge verdict", "model": model}

    # Normalize the returned verdicts (case-insensitive, trimmed) keyed by the ORIGINAL entity
    # strings so the forensic record maps 1:1 to the flagged entities.
    lowered = {str(k).strip().lower(): str(v).strip().lower()
               for k, v in parsed.items() if isinstance(k, str)}
    adjudications: dict[str, str] = {}
    all_context = True
    for entity in entities:
        verdict = lowered.get(entity.lower())
        adjudications[entity] = verdict if verdict is not None else "<missing>"
        # Only an EXPLICIT "context" counts. A missing entity or an unknown label is NOT context.
        if verdict != _CONTEXT:
            all_context = False

    if all_context:
        logger.info(
            "entity_adjudication: downgrading entity-only hold — all %d flagged entit(ies) "
            "adjudicated as prose context (model=%s)", len(entities), model,
        )
        return {"downgrade": True, "adjudications": adjudications, "error": None, "model": model}

    # At least one entity was confirmed fabricated / missing / unknown → HOLD STANDS (fail-closed).
    confirmed = sum(1 for v in adjudications.values() if v != _CONTEXT)
    logger.warning(
        "entity_adjudication: holding — %d of %d flagged entit(ies) NOT adjudicated as context "
        "(model=%s)", confirmed, len(entities), model,
    )
    return {
        "downgrade": False,
        "adjudications": adjudications,
        "error": f"{confirmed} of {len(entities)} entities not adjudicated as context",
        "model": model,
    }
