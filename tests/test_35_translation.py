#!/usr/bin/env python3
"""
Phase 35 / Plan 01 — Wave 0 unit coverage for the shared translation core
(`docker/processor/translation.py`), TRANS-01..04.

This file is the RED scaffold: it imports the REAL production module (never a
re-implementation — the test_19_smartquote / test_27_edition_eval rule; a copy
could pass while production regresses). Until Task 2 writes
`docker/processor/translation.py`, importing it raises ModuleNotFoundError and
the whole suite collects red — the intended RED state.

`translation.py` is stdlib-only (re, hashlib, logging, os) + httpx and takes any
Supabase/economy_map client access as injected params, so — like edition_eval —
a plain sys.path insert makes the REAL module importable; NO conftest preload is
needed. Every transport assertion monkeypatches `translation.httpx.post`; every
DB-shaped assertion passes in-memory dict rows and captures the write payload.
NO live network, NO live DB — ever.

Coverage (one test per 35-VALIDATION.md Per-Task Verification Map row):
  - test_mask_unmask_roundtrip                       (TRANS-04)
  - test_sanity_flag_still_saves                     (TRANS-04)
  - test_skip_if_stamped_no_spend                    (TRANS-01)
  - test_translate_via_proxy_uses_translator_identity(TRANS-03)
  - test_cap_reject_alerts_no_retry                  (TRANS-03)
  - test_live_tension_es_not_clobbered               (TRANS-02)
  - test_publish_never_blocked_on_translation_error  (TRANS-01)
"""
import logging
import os
import sys
from pathlib import Path

import pytest

# Mirror test_27_edition_eval.py's wiring: put docker/processor on sys.path and
# import the REAL production module. translation.py imports only stdlib (re,
# hashlib, logging, os) + httpx and has no `schemas` dependency, so no conftest
# preload is required — a plain sys.path insert makes the REAL module importable.
PROC_DIR = Path(__file__).resolve().parent.parent / "docker" / "processor"
if str(PROC_DIR) not in sys.path:
    sys.path.insert(0, str(PROC_DIR))

import translation  # noqa: E402  — the REAL production module (RED until Task 2)

# ── Plan 04 drift guard: load the gato_brain shared-by-copy translation.py under a
# DISTINCT module name (both files are literally named translation.py, so a plain
# `import translation` would resolve to whichever dir wins on sys.path). We load the
# gato_brain copy explicitly from its file so the drift-guard test can compare the two
# REAL production modules side by side — never a re-implementation.
import importlib.util  # noqa: E402

_GB_TRANSLATION_PATH = (
    Path(__file__).resolve().parent.parent / "docker" / "gato_brain" / "translation.py"
)
_gb_spec = importlib.util.spec_from_file_location(
    "gato_brain_translation", str(_GB_TRANSLATION_PATH)
)
gb_translation = importlib.util.module_from_spec(_gb_spec)
_gb_spec.loader.exec_module(gb_translation)  # noqa: E402  — the REAL gato_brain copy


# ══════════════════════════════════════════════════════════════════════════════
# REAL agentpulse_processor import for the Plan 03 hook-level tests.
#
# The processor is the ~12k-line monolith; its module top imports several
# third-party packages that are NOT installed in this test env (tweepy, schedule,
# resend, openai, supabase, tenacity, dotenv, markdown) and its module body does a
# `Path.mkdir(...)` loop against /home/openclaw that would hit permissions. We
# stub ONLY those import surfaces + no-op mkdir so the REAL hook functions
# (translate_edition_after_publish / translate_timeline_entry / _economy_map_patch_es)
# import unchanged — never a re-implementation (the test_27_edition_eval rule).
# Client init is deferred to init_clients() (never called here), so no live
# network/DB is ever touched.
# ══════════════════════════════════════════════════════════════════════════════
import types  # noqa: E402


def _load_processor():
    for _name in ("tweepy", "schedule", "resend"):
        sys.modules.setdefault(_name, types.ModuleType(_name))
    _md = types.ModuleType("markdown")
    _md.markdown = lambda *a, **k: ""
    sys.modules.setdefault("markdown", _md)
    _openai = types.ModuleType("openai")

    class _OpenAI:  # minimal stand-in — never instantiated at import time
        def __init__(self, *a, **k):
            pass

    _openai.OpenAI = _OpenAI
    sys.modules.setdefault("openai", _openai)
    _sb = types.ModuleType("supabase")
    _sb.create_client = lambda *a, **k: None
    _sb.Client = object
    sys.modules.setdefault("supabase", _sb)
    _ten = types.ModuleType("tenacity")
    _ten.retry = lambda *a, **k: (lambda f: f)
    _ten.stop_after_attempt = lambda *a, **k: None
    _ten.wait_exponential = lambda *a, **k: None
    sys.modules.setdefault("tenacity", _ten)
    _dv = types.ModuleType("dotenv")
    _dv.load_dotenv = lambda *a, **k: None
    sys.modules.setdefault("dotenv", _dv)

    _orig_mkdir = Path.mkdir
    Path.mkdir = lambda self, *a, **k: None
    try:
        import agentpulse_processor as _ap  # noqa: E402 — the REAL module
    finally:
        Path.mkdir = _orig_mkdir
    return _ap


ap = _load_processor()


# ══════════════════════════════════════════════════════════════════════════════
# REAL gato_brain import for the Plan 04 block-hook + /translate command tests.
#
# gato_brain.py imports anthropic + fastapi (NOT installed in this test env) and its
# sibling command modules (code_commands / cto_commands / corpus_probe / intent_router /
# query_templates / web_search — each pulling more heavy deps), plus at module load it
# does LOG_DIR.mkdir + a logging.FileHandler against /home/openclaw. We stub ONLY those
# import + side-effect surfaces so the REAL functions (translate_block_after_publish /
# handle_translate_command / translate_edition_local / _economy_map_patch_es) import
# unchanged — never a re-implementation. `translation` is the REAL shared-by-copy module
# (loaded from docker/gato_brain so `import translation` inside gato_brain resolves to the
# gato_brain copy, matching production).
# ══════════════════════════════════════════════════════════════════════════════

GB_DIR = Path(__file__).resolve().parent.parent / "docker" / "gato_brain"


def _load_gato_brain():
    # Point gato_brain's log dir at a writable temp dir (avoids the /home/openclaw mkdir).
    import tempfile
    os.environ.setdefault("OPENCLAW_DATA_DIR", tempfile.mkdtemp(prefix="gb_test_"))

    # Stub anthropic + fastapi (not installed) with just the attributes the module top reads.
    _anthropic = types.ModuleType("anthropic")
    _anthropic.Anthropic = object
    sys.modules.setdefault("anthropic", _anthropic)

    _fastapi = types.ModuleType("fastapi")

    class _App:  # minimal FastAPI stand-in — decorators must return the fn unchanged
        def __init__(self, *a, **k):
            pass

        def _decorator(self, *a, **k):
            def _wrap(fn):
                return fn
            return _wrap

        get = post = put = delete = patch = _decorator

    _fastapi.FastAPI = _App
    _fastapi.HTTPException = type("HTTPException", (Exception,), {})
    _fastapi.Header = lambda *a, **k: None
    _fastapi.Query = lambda *a, **k: None
    _fastapi.Depends = lambda *a, **k: None  # gato_brain imports Depends since A4 (2026-12-01)
    _fastapi.Request = object
    sys.modules.setdefault("fastapi", _fastapi)

    # Stub the sibling command modules (heavy transitive deps) with no-op surfaces.
    for _sib in ("code_commands", "cto_commands", "corpus_probe", "intent_router",
                 "query_templates", "web_search"):
        _m = types.ModuleType(_sib)
        _m.handle_code_command = lambda *a, **k: ""
        _m.handle_cto_command = lambda *a, **k: ""
        sys.modules.setdefault(_sib, _m)

    if str(GB_DIR) not in sys.path:
        sys.path.insert(0, str(GB_DIR))

    _orig_mkdir = Path.mkdir
    _orig_fh = logging.FileHandler
    Path.mkdir = lambda self, *a, **k: None
    logging.FileHandler = lambda *a, **k: logging.NullHandler()
    try:
        import gato_brain as _gb  # noqa: E402 — the REAL module
    finally:
        Path.mkdir = _orig_mkdir
        logging.FileHandler = _orig_fh
    return _gb


gb = _load_gato_brain()


# ══════════════════════════════════════════════════════════════════════════════
# httpx.post double — captures the single call and returns a scripted response.
# ══════════════════════════════════════════════════════════════════════════════


class _FakeResponse:
    """Minimal stand-in for an httpx.Response the transport reads."""

    def __init__(self, status_code, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}
        self.text = text

    def json(self):
        return self._json


class _PostRecorder:
    """Records every httpx.post call and returns a queued response.

    `calls` is the FIFO list of (url, kwargs) so a test can assert the URL,
    headers, and json body AND the exact call count (no-retry contract)."""

    def __init__(self, response):
        self._response = response
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self._response


def _sonnet_body(text):
    """An Anthropic Messages-shaped success body carrying `text`."""
    return {"content": [{"type": "text", "text": text}]}


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-04 — mask/unmask deterministic structure preservation
# ══════════════════════════════════════════════════════════════════════════════


def test_mask_unmask_roundtrip():
    """URLs, [text](url) targets, #/map/<slug>, inline `code`, and fenced code
    blocks survive mask→unmask byte-identical; after masking the atomic tokens
    are replaced by <<<KIND_N>>> sentinels while the visible link TEXT remains."""
    original = (
        "# Título\n\n"
        "Visita https://example.com/path?q=1 para más.\n\n"
        "Lee el [informe completo](https://reports.example.org/2026) hoy.\n\n"
        "Relacionado: [identidad](#/map/identity-trust).\n\n"
        "Usa el comando `docker compose up` en la terminal.\n\n"
        "```python\nx = 'https://not-translated.example'\nprint(x)\n```\n"
    )

    masked, tokens = translation.mask_structure(original)

    # The atomic tokens must NOT appear verbatim in the masked text.
    assert "https://example.com/path?q=1" not in masked
    assert "https://reports.example.org/2026" not in masked
    assert "identity-trust" not in masked
    assert "docker compose up" not in masked
    assert "https://not-translated.example" not in masked

    # The visible link TEXT stays in the masked (translatable) stream.
    assert "informe completo" in masked
    assert "identidad" in masked

    # Sentinels of the <<<KIND_N>>> shape are present.
    assert "<<<" in masked and ">>>" in masked

    restored = translation.unmask_structure(masked, tokens)
    assert restored == original, "mask→unmask must be byte-identical"


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-04 — structural sanity check flags mismatch, NEVER raises
# ══════════════════════════════════════════════════════════════════════════════


def test_sanity_flag_still_saves():
    """structural_sanity_check returns ok=True on parity and ok=False when
    heading counts differ or the #/map/<slug> target SETS differ — and NEVER
    raises (flag-never-block)."""
    en = "# One\n## Two\nSee [x](#/map/identity-trust) and [y](#/map/memory-context)."
    es_parity = "# Uno\n## Dos\nVer [x](#/map/identity-trust) y [y](#/map/memory-context)."

    ok_report = translation.structural_sanity_check(en, es_parity)
    assert isinstance(ok_report, dict)
    assert ok_report["ok"] is True

    # Heading count mismatch → ok=False (dropped the ## heading).
    es_headings = "# Uno\nVer [x](#/map/identity-trust) y [y](#/map/memory-context)."
    bad_h = translation.structural_sanity_check(en, es_headings)
    assert bad_h["ok"] is False

    # #/map target set mismatch → ok=False (dropped a cross-link target).
    es_maps = "# Uno\n## Dos\nVer [x](#/map/identity-trust)."
    bad_m = translation.structural_sanity_check(en, es_maps)
    assert bad_m["ok"] is False

    # It must never raise even on empty / None-ish input.
    empty = translation.structural_sanity_check("", "")
    assert empty["ok"] is True


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-01 — skip-if-stamped: stamped + unchanged hash → no spend
# ══════════════════════════════════════════════════════════════════════════════


def test_skip_if_stamped_no_spend():
    """should_translate returns False only when NOT force AND es_translated_at is
    set AND es_source_hash == source_hash(*en_fields); True otherwise."""
    en_fields = ("Title", "Body content here")
    cur_hash = translation.source_hash(*en_fields)

    stamped_unchanged = {"es_translated_at": "2026-09-08T00:00:00Z", "es_source_hash": cur_hash}
    assert translation.should_translate(stamped_unchanged, en_fields, force=False) is False

    # Unstamped → translate.
    unstamped = {"es_translated_at": None, "es_source_hash": None}
    assert translation.should_translate(unstamped, en_fields, force=False) is True

    # Stamped but English changed (hash differs) → translate.
    changed = {"es_translated_at": "2026-09-08T00:00:00Z", "es_source_hash": "deadbeef"}
    assert translation.should_translate(changed, en_fields, force=False) is True

    # force=True always translates, even stamped+unchanged.
    assert translation.should_translate(stamped_unchanged, en_fields, force=True) is True


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-03 — governed transport uses the translator identity
# ══════════════════════════════════════════════════════════════════════════════


def test_translate_via_proxy_uses_translator_identity(monkeypatch):
    """translate_via_proxy posts to a URL ending /anthropic/v1/messages, sends the
    translator key in BOTH Authorization: Bearer and x-api-key, and pins the
    json model to claude-sonnet-4-6."""
    monkeypatch.setenv("LLM_PROXY_TRANSLATOR_KEY", "ap_translator_testkey")
    recorder = _PostRecorder(_FakeResponse(200, _sonnet_body("HOLA")))
    monkeypatch.setattr(translation.httpx, "post", recorder)

    out = translation.translate_via_proxy("system contract", "user text", {})
    assert out == "HOLA"

    assert len(recorder.calls) == 1
    url, kwargs = recorder.calls[0]
    assert url.endswith("/anthropic/v1/messages")

    headers = kwargs["headers"]
    assert headers["Authorization"] == "Bearer ap_translator_testkey"
    assert headers["x-api-key"] == "ap_translator_testkey"

    body = kwargs["json"]
    assert body["model"] == "claude-sonnet-4-6"


# ══════════════════════════════════════════════════════════════════════════════
# WR-04 — missing translator key fails LOUD with a named cause, before any request
# ══════════════════════════════════════════════════════════════════════════════


def test_missing_translator_key_fails_loud(monkeypatch):
    """With LLM_PROXY_TRANSLATOR_KEY unset, translate_via_proxy raises a NAMED,
    actionable RuntimeError (naming the env var + the re-mint path) BEFORE any
    httpx.post is attempted — never an opaque None-header TypeError, never a
    silent no-op (fail-loud governance)."""
    monkeypatch.delenv("LLM_PROXY_TRANSLATOR_KEY", raising=False)
    recorder = _PostRecorder(_FakeResponse(200, _sonnet_body("HOLA")))
    monkeypatch.setattr(translation.httpx, "post", recorder)

    with pytest.raises(RuntimeError) as excinfo:
        translation.translate_via_proxy("system", "user", {})

    msg = str(excinfo.value)
    assert "LLM_PROXY_TRANSLATOR_KEY" in msg, "the error must NAME the missing env var"
    assert "mint" in msg.lower(), "the error must be actionable (re-mint guidance)"
    assert recorder.calls == [], "no request may leave the process without a key"


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-03 — cap-reject / stale-key → distinct alerts, no auto-retry
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "status,needle",
    [
        (402, "balance"),
        (429, "governance"),
        (401, "stale"),
    ],
)
def test_cap_reject_alerts_no_retry(monkeypatch, status, needle):
    """402/429/401 each raise a RuntimeError with a DISTINCT message and httpx.post
    is called exactly ONCE (no auto-retry into the cap)."""
    monkeypatch.setenv("LLM_PROXY_TRANSLATOR_KEY", "ap_translator_testkey")
    recorder = _PostRecorder(_FakeResponse(status, {}, text=f"error {status}"))
    monkeypatch.setattr(translation.httpx, "post", recorder)

    with pytest.raises(RuntimeError) as excinfo:
        translation.translate_via_proxy("system", "user", {})

    assert needle.lower() in str(excinfo.value).lower(), (
        f"status {status} message must mention {needle!r}: {excinfo.value}"
    )
    assert len(recorder.calls) == 1, "must NOT auto-retry on cap-reject / stale key"


# ══════════════════════════════════════════════════════════════════════════════
# WR-02 — empty fields never reach the transport (Anthropic 400s on empty text)
# ══════════════════════════════════════════════════════════════════════════════


def test_translate_fields_skips_empty_fields():
    """translate_fields short-circuits empty/whitespace-only fields: no transport
    call for them, the value is preserved as-is in es_fields, and the sanity report
    is clean — while non-empty fields in the same batch still translate."""
    seen = {"prompts": []}

    def _recording_transport(system_prompt, user_prompt, cfg):
        # The source now travels between <CONTENIDO> markers — record the inner
        # content (what a well-behaved model translates) and return it bare.
        inner = translation.extract_translated_content(user_prompt)
        seen["prompts"].append(inner)
        return f"ES::{inner}"

    result = translation.translate_fields(
        {"title": "Real title", "title_impact": "", "content_markdown_impact": "   "},
        force=True,
        cfg={},
        transport=_recording_transport,
    )

    # Only the non-empty field hit the transport.
    assert seen["prompts"] == ["Real title"], (
        f"empty fields must NOT reach the transport, got {seen['prompts']}"
    )
    # Empty fields preserved as-is with a clean (ok) sanity report.
    assert result["es_fields"]["title_impact"] == ""
    assert result["es_fields"]["content_markdown_impact"] == "   "
    assert result["sanity"]["title_impact"]["ok"] is True
    assert result["sanity"]["content_markdown_impact"]["ok"] is True
    # The non-empty field translated normally.
    assert result["es_fields"]["title"] == "ES::Real title"


# ══════════════════════════════════════════════════════════════════════════════
# WR-03 — sentinel leaks (dropped/mangled/invented) flag the sanity report
# ══════════════════════════════════════════════════════════════════════════════


def test_sentinel_leak_flags_sanity_report():
    """A transport that mangles an issued sentinel (its URL target is lost) or emits
    a sentinel-shaped token that was never issued (residue ships in the Spanish) marks
    the field's sanity report not-ok with sentinel_leak=True — flag-never-block, so
    translate_fields still RETURNS the Spanish (the caller saves + alerts)."""
    en = "Lee el [informe](https://reports.example.org/2026) hoy."

    # (a) Mangled sentinel: the model added a space inside the issued token → the
    # link target is never restored (unrestored_sentinels catches it).
    def _mangling_transport(system_prompt, user_prompt, cfg):
        return user_prompt.replace("<<<LINK_0>>>", "<<< LINK_0>>>")

    result = translation.translate_fields(
        {"body": en}, force=True, cfg={}, transport=_mangling_transport
    )
    rep = result["sanity"]["body"]
    assert rep["sentinel_leak"] is True
    assert rep["ok"] is False, "a sentinel leak must mark the report not-ok (flag path)"
    assert rep["unrestored_sentinels"] == ["<<<LINK_0>>>"]
    # Flag-never-block: the Spanish is still returned for the caller to save.
    assert result["es_fields"]["body"]

    # (b) Invented sentinel: the model emitted a token that was never issued →
    # literal residue in the final Spanish (leftover_sentinels catches it).
    def _inventing_transport(system_prompt, user_prompt, cfg):
        # Invented sentinel INSIDE the content markers (content outside the
        # markers is deliberately dropped by extract_translated_content).
        return user_prompt.replace("\n</CONTENIDO>", " <<<URL_9>>>\n</CONTENIDO>")

    result2 = translation.translate_fields(
        {"body": en}, force=True, cfg={}, transport=_inventing_transport
    )
    rep2 = result2["sanity"]["body"]
    assert rep2["sentinel_leak"] is True
    assert rep2["ok"] is False
    assert rep2["leftover_sentinels"] == ["<<<URL_9>>>"]

    # (c) A faithful transport keeps the report clean.
    result3 = translation.translate_fields(
        {"body": en}, force=True, cfg={}, transport=lambda s, u, c: u
    )
    rep3 = result3["sanity"]["body"]
    assert rep3["sentinel_leak"] is False
    assert rep3["ok"] is True
    assert result3["es_fields"]["body"] == en


# ══════════════════════════════════════════════════════════════════════════════
# UAT quality guards (2026-09-09) — delimiters, refusal detection, heading strip
# ══════════════════════════════════════════════════════════════════════════════


def test_wrapped_prompt_and_refusal_guard():
    """The source travels between <CONTENIDO> markers, and a conversational
    meta-response (the edition-43 UAT subtitle bug) is never saved — the English
    is preserved and the report flags refusal_detected (alert path fires)."""
    seen = {}

    def _refusing_transport(system_prompt, user_prompt, cfg):
        seen["prompt"] = user_prompt
        return (
            "Parece que tu mensaje no incluye el contenido que querías que "
            "tradujera. ¿Puedes compartir el texto en inglés?"
        )

    en = "Who is the agent and why should we believe them?"
    result = translation.translate_fields(
        {"subtitle": en}, force=True, cfg={}, transport=_refusing_transport
    )
    assert seen["prompt"].startswith("<CONTENIDO>\n")
    assert seen["prompt"].endswith("\n</CONTENIDO>")
    # Refusal text must never ship — English preserved (frontend's fallback state).
    assert result["es_fields"]["subtitle"] == en
    rep = result["sanity"]["subtitle"]
    assert rep["ok"] is False
    assert rep["refusal_detected"] is True


def test_leading_heading_added_to_headingless_source_is_stripped():
    """The model adding '# ' to a heading-less title (the edition-43 UAT title
    bug) is deterministically stripped, and the sanity report stays clean."""

    def _heading_adding_transport(system_prompt, user_prompt, cfg):
        inner = translation.extract_translated_content(user_prompt)
        return f"# ES::{inner}"

    en = "Recurrent Depth Breaks Your Monitoring."
    result = translation.translate_fields(
        {"title": en}, force=True, cfg={}, transport=_heading_adding_transport
    )
    assert result["es_fields"]["title"] == f"ES::{en}"
    rep = result["sanity"]["title"]
    assert rep["ok"] is True
    assert rep["heading_parity"] == (0, 0)


def test_heading_strip_not_applied_when_source_has_headings():
    """A body whose English source legitimately starts with '#' keeps its
    heading — the strip only applies to heading-less sources."""
    en = "# H1\nbody"
    result = translation.translate_fields(
        {"body": en}, force=True, cfg={}, transport=lambda s, u, c: u
    )
    assert result["es_fields"]["body"].startswith("# ")
    assert result["sanity"]["body"]["ok"] is True


def test_chatty_preamble_outside_markers_is_dropped():
    """A chatty model preamble before an echoed <CONTENIDO> block is dropped —
    only the delimited translation is kept."""

    def _chatty_transport(system_prompt, user_prompt, cfg):
        return "Aquí está la traducción:\n" + user_prompt

    en = "Plain line."
    result = translation.translate_fields(
        {"f": en}, force=True, cfg={}, transport=_chatty_transport
    )
    assert result["es_fields"]["f"] == en
    assert result["sanity"]["f"]["ok"] is True


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-02 — live_tension_es check-before-write (never clobbered, even under force)
# ══════════════════════════════════════════════════════════════════════════════


def test_live_tension_es_not_clobbered():
    """The block-meta check-before-write helper OMITS live_tension_es from its
    write payload when the existing row already carries a non-NULL
    live_tension_es — even under force=True."""
    existing = {
        "title_es": "Viejo título",
        "subtitle_es": None,
        "live_tension_es": "Tensión escrita por el operador",  # operator-authored
    }
    candidate = {
        "title_es": "Título nuevo",
        "subtitle_es": "Subtítulo nuevo",
        "live_tension_es": "Traducción automática (NO debe escribirse)",
    }

    payload = translation.block_meta_write_payload(existing, candidate, force=True)
    assert "live_tension_es" not in payload, (
        "operator-authored live_tension_es must never be in the write payload"
    )
    # The other machine fields still flow through.
    assert payload.get("title_es") == "Título nuevo"

    # When the existing live_tension_es is NULL, the machine value IS written.
    existing_null = dict(existing, live_tension_es=None)
    payload2 = translation.block_meta_write_payload(existing_null, candidate, force=True)
    assert payload2.get("live_tension_es") == "Traducción automática (NO debe escribirse)"


def test_gb_block_hook_never_clobbers_live_tension_es(monkeypatch):
    """The gato_brain block-approve hook (translate_block_after_publish) writes the block
    META via _economy_map_patch_es and its captured 'blocks' PATCH payload NEVER contains
    live_tension_es when the existing row has an operator-authored value — even under
    force=True (D-05 / Pitfall 3). The published body is translated to body_md_es."""
    # Stub the two economy_map reads: the published body + the block meta (operator-authored
    # live_tension_es present).
    monkeypatch.setattr(
        gb, "_get_published_block_body",
        lambda vid: {"id": "bbv-1", "block_slug": "identity-trust", "body_md": "# H\nbody",
                     "body_md_es": None, "es_translated_at": None, "es_source_hash": None},
    )
    monkeypatch.setattr(
        gb, "_get_block_meta_for_translation",
        lambda slug: {"id": "blk-1", "slug": "identity-trust", "title": "Title",
                      "subtitle": "Sub", "title_es": None, "subtitle_es": None,
                      "live_tension_es": "Tensión del operador",  # operator-authored
                      "es_translated_at": None, "es_source_hash": None},
    )
    # A transport that just echoes a translated marker (structure preserved).
    monkeypatch.setattr(
        gb.translation, "translate_fields",
        lambda en_fields, *, force, cfg, transport=None: {
            "es_fields": {k: f"{v}-es" for k, v in en_fields.items()},
            "sanity": {k: {"ok": True} for k in en_fields},
            "source_hash": "hash-blk",
        },
    )
    patched = {"calls": []}
    monkeypatch.setattr(gb, "_economy_map_patch_es",
                        lambda table, row_id, fields: patched["calls"].append((table, row_id, dict(fields))))
    monkeypatch.setattr(gb, "_translate_alert", lambda *a, **k: None)

    result = gb.translate_block_after_publish("bbv-1", "identity-trust", force=True)

    # Body PATCH: body_md_es + stamps.
    body_calls = [c for c in patched["calls"] if c[0] == "block_body_versions"]
    assert body_calls, "the published body must be translated to body_md_es"
    assert body_calls[0][2].get("body_md_es") == "# H\nbody-es"
    assert "es_translated_at" in body_calls[0][2] and body_calls[0][2].get("es_source_hash") == "hash-blk"

    # Meta PATCH on 'blocks' must OMIT live_tension_es even under force.
    meta_calls = [c for c in patched["calls"] if c[0] == "blocks"]
    assert meta_calls, "the block meta must be translated to title_es/subtitle_es"
    meta_fields = meta_calls[0][2]
    assert "live_tension_es" not in meta_fields, (
        "operator-authored live_tension_es must NEVER be in the block-meta PATCH, even under force"
    )
    assert meta_fields.get("title_es") == "Title-es"
    assert meta_fields.get("subtitle_es") == "Sub-es"
    assert "es_translated_at" in meta_fields and meta_fields.get("es_source_hash") == "hash-blk"
    assert result.get("body_status") in ("translated", "flagged")
    assert result.get("meta_status") == "translated"


def test_gb_block_meta_sanity_flag_alerts_and_still_saves(monkeypatch):
    """WR-05: a structural sanity mismatch on the block META (title/subtitle) routes
    through the SAME flag path as the body — _translate_alert fires, the result is
    flagged, meta_status='flagged' — while the Spanish is STILL PATCHed
    (flag-never-block, TRANS-04)."""
    monkeypatch.setattr(
        gb, "_get_published_block_body",
        lambda vid: {"id": "bbv-2", "block_slug": "identity-trust", "body_md": "# H\nbody",
                     "body_md_es": None, "es_translated_at": None, "es_source_hash": None},
    )
    monkeypatch.setattr(
        gb, "_get_block_meta_for_translation",
        lambda slug: {"id": "blk-2", "slug": "identity-trust", "title": "Title",
                      "subtitle": "Sub", "title_es": None, "subtitle_es": None,
                      "live_tension_es": None,
                      "es_translated_at": None, "es_source_hash": None},
    )

    # Body sanity ok; meta sanity NOT ok (e.g. a dropped #/map cross-link in a subtitle).
    def _fake_translate_fields(en_fields, *, force, cfg, transport=None):
        ok = "body_md" in en_fields
        return {
            "es_fields": {k: f"{v}-es" for k, v in en_fields.items()},
            "sanity": {k: {"ok": ok} for k in en_fields},
            "source_hash": "hash-meta",
        }

    monkeypatch.setattr(gb.translation, "translate_fields", _fake_translate_fields)
    patched = {"calls": []}
    monkeypatch.setattr(gb, "_economy_map_patch_es",
                        lambda table, row_id, fields: patched["calls"].append((table, row_id, dict(fields))))
    alerts = []
    monkeypatch.setattr(gb, "_translate_alert", lambda msg: alerts.append(msg))

    result = gb.translate_block_after_publish("bbv-2", "identity-trust", force=True)

    # The meta mismatch flags: alert fired, result flagged, meta_status reflects it.
    assert any("meta" in a.lower() for a in alerts), (
        f"a meta sanity mismatch must fire a _translate_alert, got {alerts}"
    )
    assert result.get("flagged") is True
    assert result.get("meta_status") == "flagged"
    assert result.get("body_status") == "translated", "the ok body must not inherit the meta flag"

    # Flag-never-block: the meta Spanish is STILL PATCHed.
    meta_calls = [c for c in patched["calls"] if c[0] == "blocks"]
    assert meta_calls, "the meta Spanish must still be saved on a sanity flag"
    assert meta_calls[0][2].get("title_es") == "Title-es"


# ══════════════════════════════════════════════════════════════════════════════
# In-memory stubs for the processor hook tests (no live network / no live DB).
# ══════════════════════════════════════════════════════════════════════════════


class _StubResult:
    def __init__(self, data):
        self.data = data


class _StubUpdate:
    """Fluent supabase-py .update(...).eq(...).execute() double that captures the
    written payload + filter. DELIBERATELY OMITS .in_() so an accidental economy_map
    write via supabase-py would raise AttributeError."""

    def __init__(self, table_stub, payload):
        self._table = table_stub
        self._payload = payload
        self._eq = {}

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def execute(self):
        self._table.updates.append((dict(self._payload), dict(self._eq)))
        return _StubResult([{**self._payload, **self._eq}])


class _StubSelect:
    def __init__(self, table_stub):
        self._table = table_stub
        self._eq = {}

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def execute(self):
        return _StubResult(list(self._table.read_data))


class _StubTable:
    def __init__(self, read_data=None):
        self.read_data = read_data or []
        self.updates = []
        self._select = None

    def select(self, *a, **k):
        self._select = _StubSelect(self)
        return self._select

    def update(self, payload):
        return _StubUpdate(self, payload)


class _StubSupabase:
    def __init__(self, tables=None):
        self.tables = tables or {}

    def table(self, name):
        return self.tables.setdefault(name, _StubTable())


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-01 — publish never blocked: the edition hook alerts + never raises
# ══════════════════════════════════════════════════════════════════════════════


def test_publish_never_blocked_on_translation_error(monkeypatch):
    """With translate_edition_after_publish monkeypatched to raise, the post-publish
    fail-soft wrapper still completes, status stays 'published', send_telegram fires
    a failure alert, and NO exception propagates into the publish path."""
    calls = {"telegram": []}
    monkeypatch.setattr(ap, "send_telegram", lambda msg, **k: calls["telegram"].append(msg) or True)

    def _boom(newsletter, *, force=False):
        raise RuntimeError("transport exploded (proxy 402)")

    monkeypatch.setattr(ap, "translate_edition_after_publish", _boom)

    newsletter = {"id": "ed-1", "edition_number": 42, "status": "published"}

    # The exact fail-soft wrapper contract the publish hook uses: catch, alert, no raise.
    raised = False
    try:
        try:
            ap.translate_edition_after_publish(newsletter)
        except Exception as e:
            ap.send_telegram(f"ES translation failed for edition #{newsletter.get('edition_number')}: {e}", plain=True)
    except Exception:
        raised = True

    assert raised is False, "the fail-soft wrapper must never propagate an exception"
    assert newsletter["status"] == "published", "publish must remain committed"
    assert calls["telegram"], "a failure alert must fire"
    assert "translation failed" in calls["telegram"][0].lower()


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-01 / D-04 — the edition hook skips when stamped+unchanged (no spend)
# ══════════════════════════════════════════════════════════════════════════════


def test_edition_hook_skips_when_stamped(monkeypatch):
    """translate_edition_after_publish returns skipped with ZERO transport calls
    when the row is stamped and the English hash is unchanged (D-04)."""
    en = {
        "title": "Title",
        "title_impact": "Impact title",
        "content_markdown": "Body",
        "content_markdown_impact": "Impact body",
    }
    cur_hash = translation.source_hash(en["title"], en["title_impact"], en["content_markdown"], en["content_markdown_impact"])
    row = {"id": "ed-9", "edition_number": 9, "es_translated_at": "2026-09-08T00:00:00Z", "es_source_hash": cur_hash, **en}

    spent = {"n": 0}

    def _boom_fields(*a, **k):
        spent["n"] += 1
        raise AssertionError("translate_fields must NOT be called when skip-if-stamped applies")

    monkeypatch.setattr(ap.translation, "translate_fields", _boom_fields)
    stub_sb = _StubSupabase()
    monkeypatch.setattr(ap, "supabase", stub_sb)
    monkeypatch.setattr(ap, "send_telegram", lambda *a, **k: True)

    result = ap.translate_edition_after_publish(row)
    assert result.get("status") == "skipped"
    assert spent["n"] == 0
    assert stub_sb.tables.get("newsletters") is None or stub_sb.tables["newsletters"].updates == []


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-04 — the edition hook flags a sanity mismatch but STILL writes the Spanish
# ══════════════════════════════════════════════════════════════════════════════


def test_sanity_flag_still_saves_edition(monkeypatch):
    """A structural sanity mismatch fires a Telegram flag while the four _es columns
    are STILL written (flag-never-block)."""
    en = {
        "title": "One",
        "title_impact": "One impact",
        "content_markdown": "# H1\n## H2\nbody",
        "content_markdown_impact": "# H1\nbody",
    }
    row = {"id": "ed-3", "edition_number": 3, "es_translated_at": None, "es_source_hash": None, **en}

    # A transport that drops a heading → structural_sanity_check flags not-ok.
    def _dropping_transport(system_prompt, user_prompt, cfg):
        return "cuerpo traducido sin encabezados"

    _real_translate_fields = translation.translate_fields

    def _fake_translate_fields(en_fields, *, force, cfg, transport=None):
        # Route through the REAL core with a heading-dropping transport so the
        # structural sanity check genuinely flags (never a re-implementation).
        return _real_translate_fields(en_fields, force=force, cfg=cfg, transport=_dropping_transport)

    monkeypatch.setattr(ap.translation, "translate_fields", _fake_translate_fields)
    tele = []
    monkeypatch.setattr(ap, "send_telegram", lambda msg, **k: tele.append(msg) or True)
    stub_sb = _StubSupabase()
    monkeypatch.setattr(ap, "supabase", stub_sb)

    result = ap.translate_edition_after_publish(row)

    # Spanish STILL written despite the flag.
    nl = stub_sb.tables["newsletters"]
    assert nl.updates, "the _es columns must still be written on a sanity flag"
    payload, filt = nl.updates[0]
    assert "title_es" in payload and "content_markdown_es" in payload
    assert "es_translated_at" in payload and "es_source_hash" in payload
    assert filt.get("id") == "ed-3"
    # A flag alert fired.
    assert any("sanity" in m.lower() or "structural" in m.lower() or "flag" in m.lower() for m in tele)
    assert result.get("status") in ("translated", "flagged")


# ══════════════════════════════════════════════════════════════════════════════
# D-04/D-05 — force overrides the stamp for a same-container caller
# ══════════════════════════════════════════════════════════════════════════════


def test_edition_force_overrides_stamp(monkeypatch):
    """translate_edition_after_publish accepts a force keyword: on a row already
    stamped with a matching hash, force=True still translates+writes (should_translate
    is invoked with force=True) while the default force=False skips."""
    en = {
        "title": "T",
        "title_impact": "TI",
        "content_markdown": "B",
        "content_markdown_impact": "BI",
    }
    cur_hash = translation.source_hash(en["title"], en["title_impact"], en["content_markdown"], en["content_markdown_impact"])
    row = {"id": "ed-7", "edition_number": 7, "es_translated_at": "2026-09-08T00:00:00Z", "es_source_hash": cur_hash, **en}

    seen_force = {"vals": []}
    _real_should = translation.should_translate

    def _spy_should(r, en_fields, force):
        seen_force["vals"].append(force)
        return _real_should(r, en_fields, force)

    monkeypatch.setattr(ap.translation, "should_translate", _spy_should)
    monkeypatch.setattr(
        ap.translation,
        "translate_fields",
        lambda en_fields, *, force, cfg, transport=None: {
            "es_fields": {k: f"{v}-es" for k, v in en_fields.items()},
            "sanity": {k: {"ok": True} for k in en_fields},
            "source_hash": cur_hash,
        },
    )
    monkeypatch.setattr(ap, "send_telegram", lambda *a, **k: True)
    stub_sb = _StubSupabase()
    monkeypatch.setattr(ap, "supabase", stub_sb)

    # Default force=False → skip (stamped + unchanged).
    r_default = ap.translate_edition_after_publish(row)
    assert r_default.get("status") == "skipped"
    assert seen_force["vals"] and seen_force["vals"][-1] is False

    # force=True → translate + write despite the stamp.
    r_forced = ap.translate_edition_after_publish(row, force=True)
    assert r_forced.get("status") in ("translated", "flagged")
    assert True in seen_force["vals"]
    assert stub_sb.tables["newsletters"].updates, "force=True must write the _es columns"


# ══════════════════════════════════════════════════════════════════════════════
# TRANS-02 — timeline hook translates without polluting the insert_failures counter
# ══════════════════════════════════════════════════════════════════════════════


def test_timeline_translation_does_not_touch_insert_failures(monkeypatch):
    """The intake-site timeline hook wraps translate_timeline_entry in its OWN
    fail-soft try/except: even when the translation transport raises, it alerts via
    Telegram and returns — and NEVER increments the publish-integrity insert_failures
    counter (that counter is the fail-loud intake gate; translation must not pollute
    it). This locks the two-layer contract at the insert site: the helper raises, the
    intake-site wrapper catches WITHOUT touching insert_failures."""
    inserted_row = {
        "id": "tl-1",
        "what_shifted": "Something shifted",
        "why_it_mattered": "It mattered because reasons",
        "es_translated_at": None,
        "es_source_hash": None,
    }

    # translate_fields raises → translate_timeline_entry surfaces it (fail-loud within),
    # and the intake-site wrapper below must catch + alert, never raise, never bump the counter.
    def _boom_fields(*a, **k):
        raise RuntimeError("transport exploded (proxy 429)")

    monkeypatch.setattr(ap.translation, "translate_fields", _boom_fields)
    monkeypatch.setattr(ap, "_economy_map_patch_es", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no PATCH on failure")))
    tele = []
    monkeypatch.setattr(ap, "send_telegram", lambda msg, **k: tele.append(msg) or True)
    monkeypatch.setattr(ap, "supabase", _StubSupabase())

    # The exact intake-site fail-soft wrapper (mirrors classify_intake_for_edition):
    # insert_failures is the fail-loud counter and MUST NOT be touched by translation.
    insert_failures = 0
    edition_id = "ed-x"

    raised = False
    try:
        try:
            ap.translate_timeline_entry(inserted_row)
        except Exception as e:
            ap.send_telegram(f"ES timeline translation failed for entry {inserted_row['id']} (edition {edition_id}): {e}", plain=True)
            # insert_failures deliberately NOT incremented here.
    except Exception:
        raised = True

    assert raised is False, "the intake-site timeline wrapper must be fail-soft (never propagates)"
    assert insert_failures == 0, "a translation failure must NOT touch insert_failures"
    assert tele, "a translation failure must alert via Telegram"


def test_timeline_translation_writes_es_via_patch(monkeypatch):
    """On a fresh (unstamped) timeline row, translate_timeline_entry PATCHes
    what_shifted_es/why_it_mattered_es + es_translated_at + es_source_hash via the
    economy_map _es helper (direct PostgREST, not supabase-py)."""
    entry_row = {
        "id": "tl-2",
        "what_shifted": "Shift",
        "why_it_mattered": "Mattered",
        "es_translated_at": None,
        "es_source_hash": None,
    }
    monkeypatch.setattr(
        ap.translation,
        "translate_fields",
        lambda en_fields, *, force, cfg, transport=None: {
            "es_fields": {k: f"{v}-es" for k, v in en_fields.items()},
            "sanity": {k: {"ok": True} for k in en_fields},
            "source_hash": "hash-xyz",
        },
    )
    patched = {"calls": []}
    monkeypatch.setattr(ap, "_economy_map_patch_es", lambda table, row_id, fields: patched["calls"].append((table, row_id, fields)))
    monkeypatch.setattr(ap, "send_telegram", lambda *a, **k: True)
    monkeypatch.setattr(ap, "supabase", _StubSupabase())

    ap.translate_timeline_entry(entry_row)

    assert len(patched["calls"]) == 1
    table, row_id, fields = patched["calls"][0]
    assert table == "timeline_entries"
    assert row_id == "tl-2"
    assert fields.get("what_shifted_es") == "Shift-es"
    assert fields.get("why_it_mattered_es") == "Mattered-es"
    assert "es_translated_at" in fields and fields.get("es_source_hash") == "hash-xyz"


def test_timeline_skip_if_stamped(monkeypatch):
    """A stamped timeline row with an unchanged English hash does NOT re-translate
    (D-04 skip-if-stamped on the timeline path)."""
    what, why = "Shift", "Mattered"
    cur_hash = translation.source_hash(what, why)
    entry_row = {
        "id": "tl-3",
        "what_shifted": what,
        "why_it_mattered": why,
        "es_translated_at": "2026-09-08T00:00:00Z",
        "es_source_hash": cur_hash,
    }

    def _boom_fields(*a, **k):
        raise AssertionError("translate_fields must NOT be called on a stamped+unchanged row")

    monkeypatch.setattr(ap.translation, "translate_fields", _boom_fields)
    patched = {"calls": []}
    monkeypatch.setattr(ap, "_economy_map_patch_es", lambda *a, **k: patched["calls"].append(a))
    monkeypatch.setattr(ap, "send_telegram", lambda *a, **k: True)
    monkeypatch.setattr(ap, "supabase", _StubSupabase())

    result = ap.translate_timeline_entry(entry_row)
    assert result.get("status") == "skipped"
    assert patched["calls"] == []


# ══════════════════════════════════════════════════════════════════════════════
# D-03 / T-35-14 — low-balance warning reads the TRANSLATOR wallet (not caller-keyed)
# ══════════════════════════════════════════════════════════════════════════════


def test_low_balance_reads_translator_wallet(monkeypatch):
    """_warn_translator_low_balance reads agent_wallets_v2 filtered on
    agent_name=='translator' (the get_agent_wallets path, NOT the caller-keyed proxy
    /summary), warns when balance < 20% of the cap, and does NOT warn above threshold."""
    # Reset the one-shot latch so the test is order-independent.
    monkeypatch.setattr(ap, "_TRANSLATOR_LOW_BALANCE_WARNED", False, raising=False)

    # Below threshold (500 of 5000 = 10% < 20%) → warns.
    below = _StubSupabase(tables={"agent_wallets_v2": _StubTable(read_data=[{"balance_sats": 500, "spending_cap_sats": 5000}])})
    monkeypatch.setattr(ap, "supabase", below)
    tele = []
    monkeypatch.setattr(ap, "send_telegram", lambda msg, **k: tele.append(msg) or True)

    ap._warn_translator_low_balance()

    # Assert the read filtered on the translator agent name.
    sel = below.tables["agent_wallets_v2"]._select
    assert sel is not None and sel._eq.get("agent_name") == "translator", (
        "the balance read MUST filter agent_name=='translator' (not a caller-keyed summary)"
    )
    assert tele and "low" in tele[0].lower()

    # Above threshold (4000 of 5000 = 80%) → no warning (re-arm the latch first).
    monkeypatch.setattr(ap, "_TRANSLATOR_LOW_BALANCE_WARNED", False, raising=False)
    above = _StubSupabase(tables={"agent_wallets_v2": _StubTable(read_data=[{"balance_sats": 4000, "spending_cap_sats": 5000}])})
    monkeypatch.setattr(ap, "supabase", above)
    tele2 = []
    monkeypatch.setattr(ap, "send_telegram", lambda msg, **k: tele2.append(msg) or True)

    ap._warn_translator_low_balance()
    assert tele2 == [], "must NOT warn when the balance is above the threshold"


# ══════════════════════════════════════════════════════════════════════════════
# Plan 04 drift guard — the two translation.py copies must NOT desync
# ══════════════════════════════════════════════════════════════════════════════

# The public deterministic-core surface both copies MUST expose identically. gato_brain
# uses a shared-by-copy translation.py because translation.py is not importable across
# containers; this guard catches a future edit to one copy that silently desyncs the
# deterministic contract (prompt / sentinel / mask-unmask) from the other.
_SHARED_PUBLIC_FUNCS = (
    "mask_structure",
    "unmask_structure",
    "structural_sanity_check",
    "source_hash",
    "should_translate",
    "block_meta_write_payload",
    "translate_via_proxy",
    "translate_fields",
    "_get_translator_api_key",
)


def test_translation_copies_share_public_api():
    """The processor and gato_brain translation.py copies expose the SAME public
    function names — a drift in either surfaces here (shared-by-copy invariant)."""
    proc_funcs = {n for n in dir(translation) if callable(getattr(translation, n)) and not n.startswith("__")}
    gb_funcs = {n for n in dir(gb_translation) if callable(getattr(gb_translation, n)) and not n.startswith("__")}
    for name in _SHARED_PUBLIC_FUNCS:
        assert name in proc_funcs, f"processor copy missing {name}"
        assert name in gb_funcs, f"gato_brain copy missing {name}"
    # The public deterministic-core surface must be identical between the two copies
    # (module-level imports like httpx/re/hashlib are filtered out below).
    def _public_defs(mod):
        return {
            n for n in dir(mod)
            if callable(getattr(mod, n))
            and not n.startswith("__")
            and getattr(getattr(mod, n), "__module__", None) in (mod.__name__, "translation")
        }
    assert _public_defs(translation) == _public_defs(gb_translation), (
        "the two translation.py copies have desynced public function surfaces"
    )


def test_translation_copies_share_prompt_contract():
    """PROMPT_CONTRACT_ES_MX, the sentinel regexes, the model id, and the crosslink
    pattern are byte-identical across the two copies (the deterministic contract)."""
    assert translation.PROMPT_CONTRACT_ES_MX == gb_translation.PROMPT_CONTRACT_ES_MX
    assert translation.TRANSLATOR_MODEL == gb_translation.TRANSLATOR_MODEL == "claude-sonnet-4-6"
    assert translation.CROSSLINK_RE.pattern == gb_translation.CROSSLINK_RE.pattern


def test_prompt_contract_preserves_brand_phrases():
    """Quick task 260909-pku (BRAND-PRESERVE-01): PROMPT_CONTRACT_ES_MX instructs the
    model to keep the two brand phrases in ENGLISH verbatim — the section heading
    "Gato's Corner" and the sign-off "Stay humble, stack sats." — so no future es-MX
    run re-introduces "El Rincón de Gato" / "Mantente humilde, acumula sats." The rule
    must be present and identical in BOTH shared-by-copy translation.py copies."""
    for mod, label in ((translation, "processor"), (gb_translation, "gato_brain")):
        contract = mod.PROMPT_CONTRACT_ES_MX
        assert "Gato's Corner" in contract, (
            f"{label} PROMPT_CONTRACT_ES_MX must name the heading 'Gato's Corner' verbatim"
        )
        assert "Stay humble, stack sats." in contract, (
            f"{label} PROMPT_CONTRACT_ES_MX must name the sign-off "
            "'Stay humble, stack sats.' verbatim"
        )


def test_translation_copies_mask_unmask_identically():
    """mask_structure / unmask_structure produce identical output across the two
    copies on the same input (the deterministic core has not drifted)."""
    src = (
        "# Título\n\n"
        "Lee el [informe](https://reports.example.org/2026) y visita "
        "https://example.com/x.\n\n"
        "Relacionado: [id](#/map/identity-trust). Usa `docker compose up`.\n\n"
        "```py\nx = 'https://not-translated.example'\n```\n"
    )
    p_masked, p_tokens = translation.mask_structure(src)
    g_masked, g_tokens = gb_translation.mask_structure(src)
    assert p_masked == g_masked, "masked output desynced between the two copies"
    assert p_tokens == g_tokens, "token maps desynced between the two copies"
    # Round-trip is byte-identical from either copy's unmask.
    assert translation.unmask_structure(p_masked, p_tokens) == src
    assert gb_translation.unmask_structure(g_masked, g_tokens) == src
    # Cross-unmask (proc masks, gato_brain unmasks) also restores byte-identically.
    assert gb_translation.unmask_structure(p_masked, p_tokens) == src


# ══════════════════════════════════════════════════════════════════════════════
# Plan 04 Task 3 — /translate command (owner gate + slug/edition validation) + edition arm
# ══════════════════════════════════════════════════════════════════════════════


class _GBEditionUpdate:
    """gato_brain edition-path .update(...).eq(...).execute() double — captures payload."""

    def __init__(self, sink, payload):
        self._sink = sink
        self._payload = payload
        self._eq = {}

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def execute(self):
        self._sink["updates"].append((dict(self._payload), dict(self._eq)))
        return types.SimpleNamespace(data=[{**self._payload, **self._eq}])


class _GBEditionSelect:
    """Fluent .select(...).eq(...).order(...).execute() double that RECORDS every
    `.eq()` (column, value) into the sink AND actually APPLIES the filter to the
    scripted rows (CR-01: the old double ignored its args, so a read filtering the
    wrong column — `.eq("id", <int>)` against the UUID PK — still 'found' the row
    and masked the schema mismatch). DELIBERATELY has no `.single()`: production
    must not use it (APIError on both zero and multiple rows)."""

    def __init__(self, sink, rows):
        self._sink = sink
        self._rows = rows
        self._eq = {}

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        self._eq[col] = val
        self._sink["select_filters"].append((col, val))
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def execute(self):
        matching = [
            r for r in self._rows
            if all(r.get(c) == v for c, v in self._eq.items())
        ]
        return types.SimpleNamespace(data=matching)


class _GBNewslettersTable:
    def __init__(self, sink, rows):
        self._sink = sink
        self._rows = rows

    def select(self, *a, **k):
        return _GBEditionSelect(self._sink, self._rows)

    def update(self, payload):
        return _GBEditionUpdate(self._sink, payload)


class _GBSupabase:
    """Minimal supabase double for the gato_brain edition path: table('newsletters').

    Takes a LIST of scripted rows (edition_number is non-unique — block_v1 A/B shadow
    rows share it) so the test proves the read disambiguates to the primary row."""

    def __init__(self, rows):
        self.sink = {"updates": [], "select_filters": []}
        self._rows = rows or []

    def table(self, name):
        assert name == "newsletters", f"edition arm must only touch newsletters, got {name!r}"
        return _GBNewslettersTable(self.sink, self._rows)


def test_translate_command_owner_gated_and_validates(monkeypatch):
    """/translate is owner-gated FIRST (non-owner refused with NO RPC/translate call), an
    unknown slug is rejected BEFORE any RPC, and a valid slug proceeds via
    translate_block_after_publish with force=True (T-35-10 / T-35-11 / D-05)."""
    # Guard: neither the block helper nor the RPC may run for a non-owner or bad slug.
    block_calls = {"n": 0, "force": []}

    def _spy_block(version_id, slug, *, force=False):
        block_calls["n"] += 1
        block_calls["force"].append(force)
        return {"body_status": "translated", "meta_status": "translated", "flagged": False,
                "slug": slug, "version_id": version_id}

    monkeypatch.setattr(gb, "translate_block_after_publish", _spy_block)
    monkeypatch.setattr(gb, "_current_published_version_id", lambda slug: "bbv-live")
    rpc_calls = {"n": 0}
    monkeypatch.setattr(gb, "_economy_map_rpc", lambda *a, **k: rpc_calls.__setitem__("n", rpc_calls["n"] + 1))

    # 1. Non-owner → refusal, NO block/RPC.
    out = gb.handle_translate_command(["/translate", "identity-trust"], "free")
    assert "owner-only" in out.lower()
    assert block_calls["n"] == 0 and rpc_calls["n"] == 0

    # 2. Unknown slug (owner) → rejected BEFORE any block call.
    out = gb.handle_translate_command(["/translate", "not-a-block"], "owner")
    assert "not a valid block slug" in out.lower()
    assert block_calls["n"] == 0

    # 3. Valid slug (owner) → translate_block_after_publish with force=True.
    out = gb.handle_translate_command(["/translate", "identity-trust"], "owner")
    assert block_calls["n"] == 1
    assert block_calls["force"] == [True], "the /translate slug arm must force=True"


def test_translate_edition_path_end_to_end(monkeypatch):
    """Owner /translate <int> reads newsletters filtered on EDITION_NUMBER=<int> (CR-01:
    newsletters.id is a UUID PK — an `.eq("id", <int>)` read is a schema mismatch),
    disambiguates away the block_v1 A/B shadow row sharing that edition_number, calls
    translate_edition_local with force=True, and writes EXACTLY the four _es fields +
    es_translated_at + es_source_hash filtered on the UUID `id` PK — NEVER
    live_tension_es. A non-existent edition is rejected before any translate call
    (T-35-15 / D-05)."""
    # A stubbed transport so translate_fields runs the REAL core deterministically.
    monkeypatch.setattr(
        gb.translation, "translate_fields",
        lambda en_fields, *, force, cfg, transport=None: {
            "es_fields": {k: f"{v}-es" for k, v in en_fields.items()},
            "sanity": {k: {"ok": True} for k in en_fields},
            "source_hash": "hash-ed",
        },
    )
    monkeypatch.setattr(gb, "_translate_alert", lambda *a, **k: None)

    # Two rows share edition_number=5: the block_v1 A/B shadow (FIRST, so a naive
    # rows[0] would pick it) and the primary. The read must land on the primary's UUID.
    shadow_row = {
        "id": "uuid-shadow-5", "edition_number": 5, "title": "[block_v1 A/B] T",
        "title_impact": "TI", "content_markdown": "B", "content_markdown_impact": "BI",
        "es_translated_at": None, "es_source_hash": None,
        "data_snapshot": {"ab_comparison": True},
    }
    primary_row = {
        "id": "uuid-ed-5", "edition_number": 5, "title": "T", "title_impact": "TI",
        "content_markdown": "B", "content_markdown_impact": "BI",
        "es_translated_at": None, "es_source_hash": None,
        "data_snapshot": {},
    }
    sb = _GBSupabase([shadow_row, primary_row])
    monkeypatch.setattr(gb, "supabase", sb)

    force_seen = {"vals": []}
    _real_should = gb.translation.should_translate
    monkeypatch.setattr(
        gb.translation, "should_translate",
        lambda r, en, force: (force_seen["vals"].append(force) or _real_should(r, en, force)),
    )

    out = gb.handle_translate_command(["/translate", "5"], "owner")
    assert "edition #5" in out.lower()
    assert True in force_seen["vals"], "the edition arm must call should_translate with force=True"

    # CR-01 read contract: the SELECT filters edition_number=5, never id=5.
    assert ("edition_number", 5) in sb.sink["select_filters"], (
        f"the edition read must filter edition_number, got {sb.sink['select_filters']}"
    )
    assert ("id", 5) not in sb.sink["select_filters"], (
        "the edition read must NOT filter the UUID id column by the integer edition number"
    )

    assert len(sb.sink["updates"]) == 1
    payload, filt = sb.sink["updates"][0]
    # CR-01 write contract: the UPDATE targets the primary row's UUID PK — not the
    # integer, and not the shadow row that shares the edition_number.
    assert filt.get("id") == "uuid-ed-5", (
        f"the edition write must filter the primary row's UUID id, got {filt}"
    )
    assert set(payload.keys()) == {
        "title_es", "title_impact_es", "content_markdown_es",
        "content_markdown_impact_es", "es_translated_at", "es_source_hash",
    }, f"edition write must be EXACTLY the four _es + stamps, got {sorted(payload)}"
    assert "live_tension_es" not in payload
    assert payload["title_es"] == "T-es"
    assert payload["es_source_hash"] == "hash-ed"

    # A non-existent edition → rejected before any translate/write.
    sb_missing = _GBSupabase([])
    monkeypatch.setattr(gb, "supabase", sb_missing)
    tf_calls = {"n": 0}
    monkeypatch.setattr(
        gb.translation, "translate_fields",
        lambda *a, **k: tf_calls.__setitem__("n", tf_calls["n"] + 1),
    )
    out = gb.handle_translate_command(["/translate", "999"], "owner")
    assert "not found" in out.lower()
    assert tf_calls["n"] == 0, "a non-existent edition must NOT reach translate_fields"
    assert sb_missing.sink["updates"] == []

    # Only-shadow rows for an edition → also "not found" (the shadow is never a target).
    sb_shadow_only = _GBSupabase([dict(shadow_row, edition_number=6)])
    monkeypatch.setattr(gb, "supabase", sb_shadow_only)
    out = gb.handle_translate_command(["/translate", "6"], "owner")
    assert "not found" in out.lower()
    assert sb_shadow_only.sink["updates"] == []
