// NOTE: Requires RLS policy on subscribers: CREATE POLICY "Allow public subscribe" ON subscribers FOR INSERT WITH CHECK (true);

// Config — placeholders replaced at image BUILD time (docker/web/Dockerfile, A6)
const SUPABASE_URL = '__SUPABASE_URL__';
const SUPABASE_ANON_KEY = '__SUPABASE_ANON_KEY__';

const sb = window.supabase.createClient(SUPABASE_URL, SUPABASE_ANON_KEY);

// ─── Mode State ──────────────────────────────────────────────────────────────

const MODES = {
    technical: {
        contentField: 'content_markdown',
        titleField: 'title',
        label: 'Technical',
        subtitle: 'Architecture, code, implementation',
        dbPref: 'builder'
    },
    strategic: {
        contentField: 'content_markdown_impact',
        titleField: 'title_impact',
        label: 'Strategic',
        subtitle: 'Markets, strategy, implications',
        dbPref: 'impact'
    }
};

// ─── Economy-Map Constants (Phase 4) ──────────────────────────────────────────

// Editorial: edit this string + PR + redeploy to update (D-12). Wave 2 plan 02
// may revise. Keep under 200 chars; tone matches PROJECT.md core value.
const HUB_STORYLINE = 'Synthesis with editorial integrity. Eight blocks, seven shipped, one deferred — the agent economy as a living map.';

// Editorial: hardcoded #/status header (specifics §"Editorial copy"). PR + redeploy.
const STATUS_PAGE_HEADER = 'Maturity Snapshot';

// blocks.maturity enum → 1..5 stage for the maturity pill data-stage attribute.
const MATURITY_STAGE = { nascent: 1, emerging: 2, contested: 3, consolidating: 4, mature: 5 };

// Tier headings for the hub + status tier grouping (D-13). Hardcoded uppercase.
const TIER_LABELS = { substrate: 'SUBSTRATE', behavior: 'BEHAVIOR', frame: 'FRAME' };

// HEAD-01 / D-03 / D-04: render-only strip for the baked edition-title suffix.
// Stored newsletters.title AND title_impact carry a trailing
// ` — Edition #N | <Month D, YYYY>` (CONFIRMED via anon PostgREST on editions
// 29/30, 2026-06-12: separator is U+2014 em-dash w/ surrounding spaces, ` | `
// pipe delimiter, full-month date e.g. `June 8, 2026`). Anchored to `$` so it
// only removes a trailing suffix (never interior headline text); tolerates
// em-dash/en-dash/hyphen; case-insensitive. Applied UNCONDITIONALLY in
// getModeTitle() — a no-op when no suffix is present, so future suffixed
// editions are also covered. RENDER-ONLY: never mutates stored data (D-03).
// Phase 36's verbatim backfill translated EN titles including this bogus tail,
// so es-MX now carries ` — Edición #N | <date>`; the alternation also strips
// the Spanish `Edición`/`Edicion` form (render-only, D-03 stands).
const EDITION_SUFFIX_RE = /\s*[—–-]\s*(?:Edition|Edici[óo]n)\s*#\d+\s*\|.*$/i;

// Exact-string-match contract (Phase 2 D-21 seed). Wave 2 plan 03 hides the
// tension card when blocks.live_tension === this value. Em-dash MUST match the
// seed exactly — do not substitute a hyphen.
const LIVE_TENSION_PLACEHOLDER = 'TBD — set via /map-tension';

// Phase 17 (D-04): dormant-in-prod preview flag. Read off the URL with the SAME
// idiom as getInitialMode() (:49) — `?preview=1` (or `=true`) flips it on. It
// gates BOTH the block + hub draft-fetch fallbacks (D-03). DOUBLE-SAFE: in
// production the param is absent (flag stays false) AND published-only RLS
// independently returns no draft to the anon key — either alone makes the new
// path a no-op, so the deployed app.js renders byte-for-byte as today. The
// local-only service_role preview container (Phase 17-02) sets ?preview=1 to
// see the loaded-but-unpublished drafts. No new route/view/component — a
// boolean read only.
const PREVIEW_ENABLED = (function () {
    var p = new URL(window.location).searchParams.get('preview');
    return p === '1' || p === 'true';
})();

// Phase 17 (D-06c, HUB-01) — code-trim the hub draft body's prose block-list so
// it is NOT duplicated by the card grid. Operates on the markdown STRING before
// marked.parse (simpler + safer than post-render DOM surgery). The loaded hub
// body (.planning/docs/00-hub.md) is: thesis + `## How to read this map`
// framing, then the `## Tier 1 — The Substrate` / `## Tier 2 — The Behavior`
// prose block-list (the 7 [Title →](#/map/<slug>) links — the duplication
// source), then `## The thesis, restated`. Keep the head through the end of the
// How-to-read section (cut on the literal `## Tier 1` heading), then re-append
// the closing `## The thesis, restated` tail (Claude's Discretion default keeps
// the restated thesis). Pure helper — no DB write, the loaded draft is
// untouched/reversible. Returns the input unchanged if the cut heading is absent
// (defensive: never silently drops content it cannot bound).
function trimHubBody(md) {
    if (!md) return md;
    var TIER1 = '## Tier 1';
    var RESTATED = '## The thesis, restated';
    var cut = md.indexOf(TIER1);
    if (cut === -1) return md;            // cut-point absent → leave body intact
    var head = md.slice(0, cut).replace(/\s*(?:---\s*)?$/, '').trimEnd();
    var tailIdx = md.indexOf(RESTATED, cut);
    if (tailIdx === -1) return head;      // no restated-thesis tail → head only
    var tail = md.slice(tailIdx).trimEnd();
    return head + '\n\n' + tail + '\n';
}

// Quick task 260609-ivq (TITLE-ONLY de-dup, operator decision 2026-06-09): the
// chrome already renders the canonical title (hub <h1 class="page-title">, block
// <header class="block-header"><h1>), but the stored canonical bodies still begin
// with their own `# <Title>` ATX H1 (Phase 16 load / Phase 18 publish), so
// marked.parse renders a SECOND identical title. Strip ONLY that leading
// title-matching H1, defensively, mutating a LOCAL copy of the markdown string —
// never the DB, never the block/title args. The bold tagline first line
// (e.g. `**Capability is solved...**`) is KEPT: the chrome has NO subtitle
// element, so the tagline is the SOLE instance, not a duplicate. This is the
// EXACT guarded behavior factored out of the prior inline renderBlock strip
// (commit 19115b2): the title is only ever used in a plain string equality
// (never as a regex pattern), so regex-special title chars are inherently safe;
// a non-match → byte-identical no-op (never silently drops content it cannot
// bound). Returns md unchanged on falsy input.
function stripLeadingTitleH1(md, title) {
    if (!md || !title) return md;
    var lines = md.split('\n');
    var firstIdx = -1;
    for (var li = 0; li < lines.length; li++) {
        if (lines[li].trim() !== '') { firstIdx = li; break; }
    }
    if (firstIdx === -1) return md;
    var headingMatch = lines[firstIdx].match(/^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/);
    if (!headingMatch) return md;            // first line is not an ATX heading → no-op
    var headingText = headingMatch[1].trim().toLowerCase();
    if (headingText !== String(title).trim().toLowerCase()) return md;  // different heading → no-op
    // Drop exactly that one title-H1 line; leave the following blank line and
    // every subsequent line (including the bold tagline) intact.
    lines.splice(firstIdx, 1);
    return lines.join('\n');
}

// --- excerpt helpers (node-testable) START ---
// Phase 23 (EXCERPT-01 / D-01..D-05, D-07): render-only excerpt pipeline for the
// newsletter archive list. Mirrors the trimHubBody/stripLeadingTitleH1 spine —
// pure, module-level, falsy-guarded, operating on LOCAL string copies, and a
// DEFENSIVE NO-OP when a pattern is absent (never a silent content drop). These
// three functions + two consts are deliberately DOM-FREE: the offline node harness
// (/tmp/excerpt_check.mjs, NOT shipped) extracts everything between the two sentinel
// comments and evaluates it to unit-test SC#1 (ed29 != ed30, both modes) with no
// browser and no network. RENDER-ONLY: stored newsletter data is never mutated.

// D-03 recap-opener detector. Anchored to the SENTENCE START (^), case-insensitive
// (i). Covers the look-back openers verified in the ed 28/29/30 corpus:
//   - "Last week"  (also "Last week's", "Last week we")
//   - "Last month"
//   - "For weeks"
//   - "For <N> editions"  -- N = a digit run OR a number word one..ten / several / many
//   - "<N> editions ago"  -- same N set ("Two editions ago", "3 editions ago")
// A leading sentence is skipped ONLY on a match; no match -> the sentence is KEPT
// (fail-loud, never over-strip), and the last remaining sentence is never dropped.
const RECAP_OPENER_RE = /^(?:last\s+(?:week|month)|for\s+weeks|for\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|several|many)\s+editions|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|several|many)\s+editions\s+ago)\b/i;

// D-04 length floor (planner-finalized at 40). A surviving pivot below this many
// chars (e.g. ed29-tech "This week it got specific." = 26, the sole corpus trigger)
// gets the single next sentence appended so the row carries real substance; the
// D-06 2-line clamp bounds the combined visual length.
const EXCERPT_MIN_CHARS = 40;

// 260909-ooa: boilerplate heading allowlist for the D-01 leading-heading strip.
// The EN boilerplate ("Read This, Skip the Rest") AND the four es-MX backfill
// variants Phase 36 rendered ('Lee Esto, Sáltate el Resto', 'Lee esto, sáltate el
// resto', 'Lee Esto, Sáltate lo Demás', 'Lee Esto, Omite el Resto'). Entries are
// ALREADY in the normalized form -- diacritic-stripped ('saltate' not 'sáltate',
// 'demas' not 'demás') and lowercased -- because the strip normalizes the candidate
// heading the same way (normalizeHeading) before an indexOf membership test.
const BOILERPLATE_HEADINGS = [
    'read this, skip the rest',
    'lee esto, saltate el resto',
    'lee esto, saltate lo demas',
    'lee esto, omite el resto'
];

// 260909-ooa: pure heading normalizer. NFD decomposes accented chars into
// base + combining mark, the combining-diacritics range (U+0300..U+036F, written as
// the \u escape range to keep this source ASCII-safe / editor-mangle-proof) is
// stripped, then lowercase + trim. 'Lee Esto, Sáltate el Resto' -> 'lee esto,
// saltate el resto'. NO regex lookbehind. Falsy -> ''.
function normalizeHeading(s) {
    return String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
}

// D-05 markdown cleanup. Replaces the old blanket marker-strip + 150-char clamp that
// leaked link URLs into the text (ed30 -> "...stablecoin rollout(unchained..."). Pure;
// falsy -> ''. On a LOCAL copy, IN ORDER: (1) convert [text](url) -> text (drop the
// URL), (2) drop any bare http(s) URL, (3) strip residual inline markers (hash,
// asterisk, underscore, backtick, gt) -- the link brackets were already consumed by
// step 1, so they are NOT blanket-stripped -- then collapse whitespace.
function cleanExcerptMarkdown(md) {
    if (!md) return '';
    var out = String(md);
    out = out.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1');   // [text](url) -> text (drop URL)
    out = out.replace(/https?:\/\/\S+/g, '');            // drop any bare URL
    out = out.replace(/[#*_`>]/g, '');                   // residual inline markers only
    return out.replace(/\s+/g, ' ').trim();
}

// D-02 sentence segmentation. Pure; falsy -> []. Splits on a terminator [.!?]
// OPTIONALLY followed by a closing quote/paren/bracket (" ' " ' ) ]), then
// whitespace, then a capital letter or an opening quote -- so `..."The End of
// Trust." This week...` becomes TWO sentences, while a colon ("scale: Block") or an
// em-dash ("them - Google") does NOT split. Trims pieces and drops empties.
// IMPLEMENTATION NOTE (WR-01): deliberately AVOIDS a regex lookbehind. Lookbehind is
// a parse-time SyntaxError on Safari/iOS WebKit < 16.4 -- and a SyntaxError in a regex
// LITERAL blanks the entire app.js (not graceful degradation). Behavior-equivalent
// without it: capture the terminator + optional closer ($1), consume the inter-sentence
// whitespace, keep the (ES3-universal) lookahead, re-emit $1 + a NUL sentinel, then
// split on the sentinel. NUL ( ) never occurs in newsletter prose, so it is a safe
// boundary marker; the terminator/closer stay with the left sentence exactly as before.
function splitSentences(text) {
    if (!text) return [];
    return String(text)
        .replace(/([.!?]["'”’)\]]?)\s+(?=[A-Z"'“‘])/g, '$1 ')
        .split(' ')
        .map(function (s) { return s.trim(); })
        .filter(function (s) { return s.length > 0; });
}

// D-01/D-02/D-03/D-04/D-07 orchestrator. Mirrors the trimHubBody/stripLeadingTitleH1
// defensive spine. Falsy -> ''. (a) defensively splice a leading boilerplate heading
// LINE (no-op if absent) -- 260909-ooa: now covers the EN `## Read This, Skip the Rest`
// AND the es-MX backfill variants via a normalized (NFD diacritic-stripped + lowercased)
// allowlist membership test, because Phase 36 rendered the Spanish heading in four
// accented/casing variants that the old EN-only exact compare missed (leaking the
// heading into es list-page excerpts); (b) cleanExcerptMarkdown
// BEFORE segmentation so link-URL periods cannot fake sentence breaks; (c) split into
// sentences; (d) while the leading sentence is a recap AND more than one remains, drop
// it (never the last -- keep >= 1); (e) take the first survivor, appending the single
// next sentence if it is below the length floor (at most one append); (f) return the
// trimmed result, '' if nothing survives (the caller then omits the .sum line -- never
// the legacy 150-char clamp, never fabricated text).
function extractDistinctExcerpt(md) {
    if (!md) return '';
    var lines = String(md).split('\n');
    var firstIdx = -1;
    for (var li = 0; li < lines.length; li++) {
        if (lines[li].trim() !== '') { firstIdx = li; break; }
    }
    if (firstIdx !== -1) {
        var hm = lines[firstIdx].match(/^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/);
        // 260909-ooa: normalized-allowlist membership instead of the old EN-only exact
        // string compare -- indexOf (ES5-ish floor, not Array.includes) over the
        // BOILERPLATE_HEADINGS normalized set. No match -> keep the line (unchanged no-op).
        if (hm && BOILERPLATE_HEADINGS.indexOf(normalizeHeading(hm[1])) !== -1) {
            lines.splice(firstIdx, 1);          // drop only the boilerplate header line
        }
    }
    var cleaned = cleanExcerptMarkdown(lines.join('\n'));
    var sentences = splitSentences(cleaned);
    if (sentences.length === 0) return '';
    while (sentences.length > 1 && RECAP_OPENER_RE.test(sentences[0])) {
        sentences.shift();                       // skip leading recap(s); keep >= 1
    }
    var result = sentences[0];
    if (result.length < EXCERPT_MIN_CHARS && sentences.length > 1) {
        result = result + ' ' + sentences[1];    // D-04 thin-pivot append (one only)
    }
    return result.trim();
}
// --- excerpt helpers (node-testable) END ---

// Resolve initial mode: URL param > localStorage > default 'strategic'
function getInitialMode() {
    var urlMode = new URL(window.location).searchParams.get('mode');
    if (urlMode && MODES[urlMode]) return urlMode;
    // Migrate old localStorage values
    var stored = localStorage.getItem('agentpulse_mode');
    if (stored === 'builder') return 'technical';
    if (stored === 'impact') return 'strategic';
    if (stored && MODES[stored]) return stored;
    return 'strategic';
}

var currentMode = getInitialMode();

// ─── Language State (Phase 34) ────────────────────────────────────────────────

// Allowed languages — the validation allowlist for the URL param + localStorage
// (T-34-03/T-34-04): any value outside this set is IGNORED (never reflected into
// the DOM, never round-tripped) and resolution falls through to the next source.
const LANGS = { en: true, es: true };

// IN-02: single validation source over the LANGS allowlist so getInitialLang/setLang
// no longer inline the ('en'||'es') check (drift risk if a third language is added).
// hasOwnProperty-guarded so a prototype key (e.g. 'constructor') is never accepted.
function isAllowedLang(lang) {
    return typeof lang === 'string' && Object.prototype.hasOwnProperty.call(LANGS, lang);
}

// Resolve initial language, mirroring getInitialMode() (LANG-01/LANG-02).
// Resolution order, returning ONLY 'en' or 'es':
//   1. URL ?lang= — validated against LANGS; anything else (e.g. ?lang=fr) is
//      ignored and never reflected anywhere (T-34-03 mitigation).
//   2. localStorage 'agentpulse_lang' — only when it is exactly 'en' or 'es'
//      (T-34-04: a tampered value degrades to the next source).
//   3. navigator.language — es* → 'es', else 'en' (browser auto-detect).
//   4. default 'en'.
function getInitialLang() {
    var urlLang = new URL(window.location).searchParams.get('lang');
    if (isAllowedLang(urlLang)) return urlLang;
    var stored = localStorage.getItem('agentpulse_lang');
    if (isAllowedLang(stored)) return stored;
    return (navigator.language || '').toLowerCase().indexOf('es') === 0 ? 'es' : 'en';
}

// currentLang is the language axis parallel to currentMode. i18n.js's t() helper
// reads window.currentLang late-bound at call time, so keep window.currentLang in
// sync everywhere currentLang is assigned (declaration + every setLang write).
var currentLang = getInitialLang();
window.currentLang = currentLang;

// D-11: whether Show all was clicked; reset on each loadBlock() entry; read by the Wave 3 idle poll.
var timelineExpanded = false;

// WR-02: whether the Signals "View all" was clicked. Mirrors timelineExpanded so a
// language toggle (rerenderCurrentView) re-renders the Signals list in its CURRENT
// expanded/collapsed state instead of silently collapsing back to the default cap.
// Set true on the view-all click; reset false on each fresh fetchSignals().
var signalsExpanded = false;

// Interval handle for the block-page Evolution refresh poll (D-05, D-06, D-07).
var evolutionPollHandle = null;

// R32-TABS: the landingScrollY / cameFromDetail detail->back scroll-RESTORE vars were
// removed — contained tabs reset scroll to top on every switch, so there is no stashed
// landing scroll position to restore (clicking Back lands at the top of the owning tab).

// SCROLL-01: one-time guard so ensureLandingDataLoaded() runs loadList()+loadHub() once
// (the landing's list + map fetch). Same flag-guarded one-shot idiom as timelineExpanded.
var landingDataLoaded = false;

// The settle Promise of the one-time list+hub+signals load — retained so
// ensureLandingDataLoaded() returns cleanly on re-entry (short-circuit). No longer awaited
// for a deferred scroll (the deep-link section-scroll machinery was removed under R32-TABS).
var landingDataLoadedPromise = null;

function setMode(mode) {
    if (!MODES[mode]) return;
    currentMode = mode;
    localStorage.setItem('agentpulse_mode', mode);

    // Update URL param without reload
    var url = new URL(window.location);
    url.searchParams.set('mode', mode);
    history.replaceState({}, '', url);

    // Body class — content re-render selector only (D-03). Phase 11 decoupled the
    // palette to :root; this class no longer drives CSS variables/theme, it only
    // re-renders the dual-mode list/article content below.
    document.body.classList.remove('technical', 'strategic');
    document.body.classList.add(mode);

    // Toggle buttons
    document.getElementById('btn-technical').classList.toggle('active', mode === 'technical');
    document.getElementById('btn-strategic').classList.toggle('active', mode === 'strategic');

    // Mode subtitle
    document.getElementById('mode-subtitle').textContent = MODES[mode].subtitle;

    // Transition
    document.body.classList.add('mode-transitioning');
    setTimeout(function() {
        document.body.classList.remove('mode-transitioning');
    }, 400);

    // Re-render current article if loaded (without refetching)
    if (window.currentNewsletter) {
        renderArticle(window.currentNewsletter);
    }

    // Re-render list if visible
    if (window.currentNewsletterList && document.getElementById('list-view').style.display !== 'none') {
        renderList(window.currentNewsletterList);
    }
}

// setLang() mirrors setMode() (D-07) — localStorage + ?lang= before-the-# via
// history.replaceState + button toggle + the 400ms fade — but drives the NEW
// shared re-render path (rerenderCurrentView) instead of setMode's partial
// two-view re-render, because language affects EVERY view (LANG-05). setMode()
// itself is left UNTOUCHED (D-04). Reuses the mode-transitioning class (D-07)
// rather than cloning a separate lang fade class — cloning would require
// duplicating the style-base.css .mode-transitioning.mode-transitioning
// cascade-win rule too, so reuse avoids that entirely.
function setLang(lang) {
    if (!isAllowedLang(lang)) return;  // IN-02: validate via the LANGS allowlist
    currentLang = lang;
    window.currentLang = lang;
    localStorage.setItem('agentpulse_lang', lang);

    // Update URL param without reload — BEFORE the # (the house convention;
    // searchParams.set + history.replaceState, exactly as setMode does).
    var url = new URL(window.location);
    url.searchParams.set('lang', lang);
    history.replaceState({}, '', url);

    // <html lang> — authoritative on every call incl. the initial one (LANG-04).
    document.documentElement.setAttribute('lang', lang);

    // Toggle the EN/ES nav pill (btn-lang-en/btn-lang-es added in Plan 34-01).
    var enBtn = document.getElementById('btn-lang-en');
    if (enBtn) enBtn.classList.toggle('active', lang === 'en');
    var esBtn = document.getElementById('btn-lang-es');
    if (esBtn) esBtn.classList.toggle('active', lang === 'es');

    // Reuse the mode-transitioning 400ms fade (D-07).
    document.body.classList.add('mode-transitioning');
    setTimeout(function() {
        document.body.classList.remove('mode-transitioning');
    }, 400);

    // Artículo vivo: conmuta el fragmento EN/ES (article-live.js carga antes, así
    // que avSetLang existe ya en la llamada inicial de init — LANG-04).
    if (window.avSetLang) window.avSetLang(lang);

    // Full re-render of the current view (chrome + content + scroll) — LANG-05.
    rerenderCurrentView();
}

// Phase 37 (MAIL-01, D-05): pre-check the signup language radio (name="lang-pref")
// to the current site language, so the selector reflects currentLang on load AND
// after a language toggle. Defensive null-guard (the radio only exists on the
// landing #subscribe-foot); a missing element is a harmless no-op. Called from
// applyLang() so both the init pass (setLang->rerenderCurrentView->applyLang) and
// every language toggle re-check the matching radio through the same path.
function syncLangRadio() {
    var radio = document.querySelector('input[name="lang-pref"][value="' + currentLang + '"]');
    if (radio) radio.checked = true;
}

// applyLang() walks every [data-i18n] element and overwrites its textContent with
// the active-language string (LANG-05 chrome). Defensive forEach + null guard,
// matching setActiveTabForSection's DOM-walk idiom. #mode-subtitle is deliberately
// NOT carried here (Plan 34-01 handoff): it has no data-i18n attribute and stays
// owned by setMode()'s mode-aware write, so a blind textContent walk cannot fight
// setMode over the same element.
function applyLang() {
    var els = document.querySelectorAll('[data-i18n]');
    if (els) {
        els.forEach(function(el) {
            var k = el.getAttribute('data-i18n');
            if (k) el.textContent = t(k);
        });
    }
    // CR-02: placeholder attributes cannot be set via textContent — a dedicated
    // [data-i18n-placeholder] pass sets el.placeholder (e.g. the subscribe email
    // input). Same defensive forEach + null-guard idiom as the textContent walk.
    var phEls = document.querySelectorAll('[data-i18n-placeholder]');
    if (phEls) {
        phEls.forEach(function(el) {
            var pk = el.getAttribute('data-i18n-placeholder');
            if (pk) el.placeholder = t(pk);
        });
    }
    // WR-04: #mode-subtitle is owned by setMode() on a MODE change (English literal
    // from MODES) and deliberately skipped by the [data-i18n] walk. On a LANGUAGE
    // change, applyLang re-applies the mode-aware subtitle through t() so the header
    // is not left English under a Spanish page. This does NOT edit setMode (D-04):
    // setMode owns the element on mode change, applyLang owns it on language change,
    // and the setModeLocalized wrapper re-applies the localized value right AFTER a
    // mode click so the two writers never leave a stale-language subtitle.
    applyModeSubtitle();
    // Phase 37 (MAIL-01, D-05): keep the signup language radio pre-checked to the
    // site language on load + on every language toggle (both flow through applyLang).
    syncLangRadio();
}

// WR-04: resolve #mode-subtitle through the keyed mode_subtitle_* strings for the
// CURRENT mode + language, WITHOUT touching setMode() (D-04). Defensive null-guard.
function applyModeSubtitle() {
    var el = document.getElementById('mode-subtitle');
    if (el) el.textContent = t('mode_subtitle_' + currentMode);
}

// WR-04: mode-toggle click wrapper. setMode() stays byte-identical (D-04); it writes
// the English MODES[mode].subtitle, so this wrapper re-applies the localized subtitle
// immediately after so a mode switch while in Spanish never flashes/leaves English.
// Top-level declaration so the inline onclick can reach it (scrollToSubscribe idiom).
function setModeLocalized(mode) {
    setMode(mode);
    applyModeSubtitle();
}

// rerenderCurrentView() — the shared re-render path LANG-05 requires. setMode's
// partial two-view re-render is deliberately NOT reused (D-04): language affects
// EVERY view, so this dispatches on the current route and re-invokes the matching
// render fn(s) from the already-cached window.current* stashes with NO refetch
// (D-06), refreshing the [data-i18n] chrome and preserving scroll (D-05).
//
// SCOPE (Plan 34-02): the render fns still read English fields — the lang×mode
// field pickers + _es fetches land in Plan 34-03. So today a language toggle
// re-renders the chrome (applyLang) and preserves view+scroll, but article/list/
// block BODY text stays English until 34-03. This function is the dispatch
// contract 34-03's field-level changes flow through automatically.
function rerenderCurrentView() {
    // 1. Capture scroll BEFORE re-render (SCROLL-01 / D-05).
    var y = window.scrollY;

    // 2. Refresh all [data-i18n] chrome.
    applyLang();

    // 3. Dispatch on the current route; re-invoke render fn(s) from caches only.
    //    Every branch is guarded on its stash so a not-yet-loaded view is a no-op,
    //    never a crash. Covers every view type so none is left in the old language.
    var r = getRoute();
    if (r.mode === 'landing') {
        // R32-TABS: only one section is visible at a time, but re-rendering the hidden
        // ones from their caches is harmless and keeps every tab in the current language
        // (LANG-05 coverage must not regress — do NOT drop any render call here).
        if (window.currentNewsletterList) renderList(window.currentNewsletterList);
        // WR-02: pass the current expanded flag so a language toggle preserves the
        // "View all" expansion instead of collapsing back to SIGNALS_DEFAULT_VISIBLE.
        if (window.currentSignals) renderSignals(window.currentSignals, signalsExpanded);
        if (window.currentBlocks) {
            renderHub(
                window.currentBlocks,
                window.currentHubBodyMd,
                window.currentHubDraftMaturity,
                window.currentHubDraftSlugs
            );
        }
    } else if (r.view === 'reader') {
        if (window.currentNewsletter) renderArticle(window.currentNewsletter);
    } else if (r.view === 'block') {
        if (window.currentBlock) {
            renderBlock(
                window.currentBlock,
                window.currentBlockBodyMd,
                window.currentTimelineEntries || []
            );
        }
        // If the Evolution timeline was expanded (show-all), renderBlock re-renders
        // it collapsed via timelineExpanded; the expanded DOM is refreshed here too
        // when the entries stash is present and the target node exists.
        var evo = document.getElementById('evolution-entries');
        if (evo && window.currentTimelineEntries && timelineExpanded) {
            evo.innerHTML = renderTimelineEntries(window.currentTimelineEntries, true);
        }
    } else if (r.view === 'status') {
        if (window.currentStatusBlocks) renderStatus(window.currentStatusBlocks);
    }

    // 4. Restore scroll clamped + instant (SCROLL-01 idiom, route() :1555-1565).
    //    Accept minor drift from longer ES text (D-05) — no section-anchor re-scroll.
    var maxY = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
    window.scrollTo({ top: Math.min(y, maxY), behavior: 'auto' });
}

// ─── Hero ────────────────────────────────────────────────────────────────────

function updateHero(title, dateText) {
    document.getElementById('hero-headline').textContent = title || '';
    document.getElementById('hero-date').textContent = dateText || '';
}

// ─── Router ──────────────────────────────────────────────────────────────────

// SCROLL-01: two-mode router. DETAIL routes (slashed/deep-link hashes) are tested
// FIRST and tagged mode:'detail' so editions (#/edition/<n>) and block pages
// (#/map/<slug>) stay deep-linkable; the bare-anchor + root fallthrough resolves to
// the single-scroll landing (mode:'landing'). The bare-anchor match is an ANCHORED
// allowlist regex /^#(...)$/ so #/map/<slug> can never match the bare #map anchor
// (Pitfall 1 / Security V5 allowlist — no hash value reaches a DOM sink). The old
// plain #/map (-> view:'map') and #/about (-> view:'about') top-level detail routes
// are REMOVED — those views are landing sections now (their nav links are bare
// anchors). The #/map/<slug> block detail STAYS (tested first, with the trailing slash).
function getRoute() {
    var hash = window.location.hash || '#/';
    if (hash.startsWith('#/map/')) {
        return { mode: 'detail', view: 'block', slug: hash.split('/')[2] };
    }
    if (hash.startsWith('#/status')) {
        return { mode: 'detail', view: 'status' };
    }
    if (hash.startsWith('#/edition/')) {
        return { mode: 'detail', view: 'reader', edition: parseInt(hash.split('/')[2]) };
    }
    if (hash.startsWith('#/unsubscribe')) {
        return { mode: 'detail', view: 'unsubscribe' };
    }
    // ART-05: deep URL del artículo vivo («The agent economy, live»). El artículo ABRE
    // la sección #map (ART-01), así que resolver a esa sección con scroll-top ES llegar
    // al artículo — sin vista nueva ni contenedor nuevo. Distinto de #map a propósito:
    // es la URL compartible y estable del artículo aunque mañana algo se apile encima.
    if (hash === '#/live') return { mode: 'landing', section: 'map' };
    // WR-02: legacy top-level routes #/map and #/about were removed (they are landing
    // sections now). Normalize old bookmarks / history entries to their bare-anchor section
    // so they land on the right section instead of silently falling through to Newsletter.
    // Placed AFTER the #/map/<slug> block-detail check above, so block deep-links are unaffected.
    if (hash === '#/map') return { mode: 'landing', section: 'map' };
    if (hash === '#/about') return { mode: 'landing', section: 'about' };
    // Landing — a bare section anchor (#newsletter/#signals/#map/#about), '#/', or an
    // empty hash all resolve to the ONE landing page; the section is the bare anchor id.
    // R32-DEFAULT: the fallback for '#/'/empty/unknown is now 'map' (Agent Economy) — a
    // cold visitor with no hash lands on the Agent Economy tab, not Newsletter. The
    // anchored ^...$ allowlist cannot match the slashed detail hashes (e.g. '#/map/foo'),
    // so detail routes are unaffected.
    var section = /^#(newsletter|signals|map|about)$/.test(hash) ? hash.slice(1) : 'map';
    return { mode: 'landing', section: section };
}

// R32-TABS: showView() is split into showLanding() + showDetail(view). The
// el.style.display = cond ? 'block':'none' toggle idiom and the defensive null-check
// idiom are preserved throughout. Visibility toggles at the #landing-vs-detail boundary
// AND, under contained tabs, WITHIN #landing: the four top-level sections live inside
// #landing but exactly ONE is shown at a time (the active tab's), the other three are
// display:none. There is no cross-tab scroll — the only way to switch tabs is a nav
// click (hashchange), and every switch resets scroll to the top of the view.

// Show the landing (#landing) with ONLY the target `section` visible + hide the three
// detail containers; load the landing data once. The Technical/Strategic toggle +
// subtitle + .hero live inside the Newsletter section, so they ride with that section's
// display and appear ONLY on the Newsletter tab (TGL-01: mode toggle is Newsletter-only).
function showLanding(section) {
    var landing = document.getElementById('landing');
    if (landing) landing.style.display = 'block';
    var reader = document.getElementById('reader-view');
    if (reader) reader.style.display = 'none';
    var block = document.getElementById('block-view');
    if (block) block.style.display = 'none';
    var status = document.getElementById('status-view');
    if (status) status.style.display = 'none';

    // R32-TABS: contained display gating — show exactly the active section, hide the
    // other three. Reuse the cond ? 'block':'none' idiom + defensive null-checks. The
    // ids are the static-literal LANDING_SECTION_IDS, never raw location.hash (Security V5).
    LANDING_SECTION_IDS.forEach(function(id) {
        var el = document.getElementById(id);
        if (el) el.style.display = (id === section) ? 'block' : 'none';
    });

    // R32-SUB: the compact subscribe block foots whichever tab is showing — visible on
    // every landing tab, hidden on detail routes (gated to 'none' in showDetail). Same
    // defensive null-check idiom as the section toggles above.
    var subFoot = document.getElementById('subscribe-foot');
    if (subFoot) subFoot.style.display = 'block';

    // The one-time list+hub+signals load (loadList/loadHub/fetchSignals) still runs on
    // first show; all three tabs need their data and re-rendering/holding a hidden
    // section is harmless — a hidden tab simply isn't visible until clicked.
    ensureLandingDataLoaded();

    // TGL-01: the mode toggle / subtitle / .hero belong to the Newsletter section, so
    // they are gated on section==='newsletter' — never force-shown on another tab.
    // (They also ride with #newsletter's own display:none, but the explicit gate keeps
    // the intent unambiguous and covers the shared-node .mode-toggle selector.) Note the
    // .lang-toggle in <nav> ALSO carries class .mode-toggle; scope to the hero one to
    // avoid hiding the persistent language pill (R32-LANG). Defensive null-checks.
    var isNewsletter = (section === 'newsletter');
    var hero = document.querySelector('.hero');
    if (hero) hero.style.display = isNewsletter ? 'block' : 'none';
    var heroToggle = document.querySelector('.hero .mode-toggle');
    if (heroToggle) heroToggle.style.display = isNewsletter ? 'inline-flex' : 'none';
    var subtitle = document.getElementById('mode-subtitle');
    if (subtitle) subtitle.style.display = isNewsletter ? 'block' : 'none';

    // R32-TABS: reset scroll to the top of the view on every tab switch (locked
    // Claude's Discretion). No section-scroll, no deferred rAF/settle machinery — one
    // section is visible at a time, so there is no in-page scroll target.
    window.scrollTo(0, 0);

    // Set the active nav tab explicitly (replaces the removed scroll-spy IO):
    // setActiveTabForSection replicates setActiveTab's .active + aria-current pair.
    setActiveTabForSection(section);
}

// Show exactly one detail container for the given view (reader/unsubscribe ->
// #reader-view, block -> #block-view, status -> #status-view) + hide #landing. The
// mode toggle / subtitle / .hero are HIDDEN on detail — they belong to the Newsletter
// section and must never appear on a block/edition page (Pitfall 5 / TGL-01). Same
// cond ? 'block':'none' toggle idiom + defensive null-checks as showLanding.
function showDetail(view) {
    var landing = document.getElementById('landing');
    if (landing) landing.style.display = 'none';
    var reader = document.getElementById('reader-view');
    if (reader) reader.style.display = (view === 'reader' || view === 'unsubscribe') ? 'block' : 'none';
    var block = document.getElementById('block-view');
    if (block) block.style.display = view === 'block' ? 'block' : 'none';
    var status = document.getElementById('status-view');
    if (status) status.style.display = view === 'status' ? 'block' : 'none';

    var toggle = document.querySelector('.hero .mode-toggle');
    if (toggle) toggle.style.display = 'none';
    var subtitle = document.getElementById('mode-subtitle');
    if (subtitle) subtitle.style.display = 'none';
    var hero = document.querySelector('.hero');
    if (hero) hero.style.display = 'none';

    // R32-SUB: the subscribe foot is a per-tab landing element — HIDE it on detail
    // routes (edition/block/status/unsubscribe). Same defensive null-check idiom.
    var subFoot = document.getElementById('subscribe-foot');
    if (subFoot) subFoot.style.display = 'none';
}

// Idempotent one-time landing data load: render the newsletter list + the map hub
// once. loadList()/loadHub() now ONLY render into their containers (the showView('list'
// /'map') first line was removed from each), so visibility is owned by showLanding above.
// Guarded by the module flag landingDataLoaded — re-entry short-circuits.
function ensureLandingDataLoaded() {
    if (landingDataLoaded) return landingDataLoadedPromise;
    landingDataLoaded = true;
    // WR-01: keep the settle promise so a deep-link scroll can wait for the list + hub
    // content (and their own scrollTo(0,0) on render) before landing on a below-fold section.
    // Phase 24 (SIGNAL-01..04): fetchSignals() joins the one-shot landing load so the
    // #signals tier-1 feed fetches EXACTLY once when the landing is shown — the gated,
    // non-premature fetch Phase 21 mandated (a premature anon read of the RLS-blocked
    // path before the landing renders would be a fail-loud violation). It returns a
    // Promise (like loadList) so it participates in the WR-01 settle gate that defers
    // deep-link scrolls.
    landingDataLoadedPromise = Promise.all([loadList(), loadHub(), fetchSignals()]);
    return landingDataLoadedPromise;
}

// ─── List View ───────────────────────────────────────────────────────────────

function renderList(data) {
    if (!data || data.length === 0) {
        document.getElementById('newsletter-list').innerHTML =
            '<div class="content-area"><p class="entry-preview">No newsletters published yet.</p></div>';
        updateHero('AI Agents Pulse', '');
        return;
    }

    // Update hero with site title and latest edition date
    var latest = data[0];
    var latestDate = formatDate(latest.published_at);
    updateHero('AI Agents Pulse', 'Latest: Edition #' + latest.edition_number + ' \u00b7 ' + latestDate);

    // Phase 23 (EXCERPT-01 / D-06..D-09): the mockup indexed-row grid. One static
    // "Archive" label, then one whole-<a>-is-the-click-target row per edition:
    // num (edition_number, numeric -> interpolated RAW, precedent renderMaturityPill)
    // · title (getModeTitle -> the Phase 22 EDITION_SUFFIX_RE chokepoint, D-09)
    // · summary (extractDistinctExcerpt(getModeContent(n)) -- mode-aware, D-02/D-08)
    // · date (formatDate). The .sum <p> is emitted ONLY when the excerpt is non-empty
    // (D-07: number·title·date with no summary line -- never the legacy 150-char
    // clamp, never fabricated text). Every DB-derived string is escapeHtml'd at this
    // innerHTML sink (T-23-01/T-23-02); edition_number is the only raw interpolation.
    var html = '<p class="archive-label">Archive</p>' + data.map(function(n) {
        var title = getModeTitle(n);
        var sum = extractDistinctExcerpt(getModeContent(n));
        var sumFragment = sum ? '<p class="sum">' + escapeHtml(sum) + '</p>' : '';

        return '<a href="#/edition/' + n.edition_number + '" class="row">' +
            '<span class="num">' + n.edition_number + '</span>' +
            '<span>' +
                '<p class="title">' + escapeHtml(title) + '</p>' +
                sumFragment +
            '</span>' +
            '<span class="date">' + escapeHtml(formatDate(n.published_at)) + '</span>' +
            '</a>';
    }).join('');

    document.getElementById('newsletter-list').innerHTML = html;
}

async function loadList() {
    // SCROLL-01: visibility is owned by showLanding() now — loadList only RENDERS into
    // #newsletter-list. (The old showView('list') first line is removed.) The Supabase
    // read is byte-identical: .from('newsletters').in('status', ['published','preview'])
    // — Phase 21 adds NO new query and NO new defensive published-status filter (D-17,
    // RLS is the boundary). Set the hero synchronously so the previous section's title
    // (e.g. the hub HUB_STORYLINE) doesn't flash here during the async fetch.
    // renderList() refines the date once data arrives.
    updateHero('AI Agents Pulse', '');
    var { data, error } = await sb
        .from('newsletters')
        .select('*')
        .in('status', ['published', 'preview'])
        .order('edition_number', { ascending: false });

    if (error || !data || data.length === 0) {
        document.getElementById('newsletter-list').innerHTML =
            '<p style="color:var(--text-secondary);font-size:15px;padding:20px 24px;">No newsletters published yet.</p>';
        updateHero('AI Agents Pulse', '');
        return;
    }

    window.currentNewsletterList = data;
    renderList(data);
}

// ─── Signals (Phase 24) ───────────────────────────────────────────────────────

// SIGNAL-01..04: fill the static #signals shell (Phase 21) with the live tier-1
// source feed. Direct analog of the loadList()/renderList() pair; reuses the
// escapeHtml()/safeHttpUrl()/formatDate() sinks verbatim. The read path is the
// PUBLIC-schema security-DEFINER view public.signals_feed (migration 044) exposing
// ONLY id,title,source_url,source,scraped_at for source_tier=1 — standard anon REST,
// NO .schema()/Accept-Profile (that idiom is economy_map-only).

// D-03: default visible cap + the hard fetch/expand ceiling. "View all" re-renders the
// SAME already-fetched batch (no re-query, no route); SIGNALS_FETCH_CEILING bounds it.
var SIGNALS_DEFAULT_VISIBLE = 15;
var SIGNALS_FETCH_CEILING = 50;   // IN-01: named ceiling (was an inline .limit(50) magic number)

// D-05: reader-facing source domain derived from source_url — new URL(...).hostname
// with a leading www. stripped. The strip is an ANCHORED ^www\. prefix replace, NEVER
// a regex lookbehind (WR-01: a lookbehind is a parse-time SyntaxError on WebKit<16.4
// that blanks the whole SPA). new URL(...) throws on unparseable input (it is already
// used at :69/:231), so guard with try/catch and fall back to the row's internal
// `source` value.
function signalHost(url, fallback) {
    try { return new URL(url).hostname.replace(/^www\./, ''); }   // anchored prefix — NO lookbehind
    catch (e) { return fallback || ''; }
}

// D-07 fail-loud THREE-WAY split — the deliberate deviation from loadList()'s
// conflated `if (error || !data || length===0)` branch. The read path is a view + an
// anon GRANT, so a MISSING/broken view or grant returns an HTTP error (a PostgREST
// error body), NOT 200 []. Mapping: (a) error → LOUD inline diagnostic + console.error
// (the operator-visible signal that the migration/view/grant is absent — matches the
// console.error('loadHub error:', error) idiom); (b) 200 [] → a benign quiet empty
// state (a genuinely thin tier-1 week — never cry wolf); (c) rows → stash + render.
// Re-state .order(...) on the QUERY (PostgREST does NOT guarantee the view's internal
// ORDER BY); .limit(50) is the D-03 hard ceiling. Returns the promise so it joins the
// WR-01 settle gate (like loadList).
async function fetchSignals() {
    var list = document.getElementById('signals-list');
    if (!list) return;

    var { data, error } = await sb
        .from('signals_feed')
        .select('id, title, source_url, source, scraped_at')
        .order('scraped_at', { ascending: false })
        .order('id', { ascending: false })
        .limit(SIGNALS_FETCH_CEILING);

    if (error) {
        console.error('fetchSignals error:', error);
        // CR-02: route the empty/error chrome through t() so it flips language.
        list.innerHTML = '<p class="signals-error">' + escapeHtml(t('signals_error')) + '</p>';
        return;
    }
    if (!data || data.length === 0) {
        // WR-02 telemetry: a persistently-empty feed (unbackfilled/misconfigured view) is
        // operator-visible here, while the public UX stays the benign "thin week" copy.
        console.warn('fetchSignals: 0 rows from signals_feed (thin tier-1 week, or an unbackfilled/misconfigured view)');
        list.innerHTML = '<p class="signals-empty">' + escapeHtml(t('signals_empty')) + '</p>';
        return;
    }

    window.currentSignals = data;
    // WR-02: a fresh fetch renders collapsed — reset the expand flag so a prior
    // session's expansion does not leak into a new fetch.
    signalsExpanded = false;
    renderSignals(data, false);
}

// D-02/D-04/D-05/D-06: render the cached batch into #signals-list. Each row is a
// whole-<a class="row signal-row"> EXTERNAL link (D-06: href gated through
// safeHttpUrl(source_url) — escapeHtml does NOT block javascript:/data: — plus
// target="_blank" rel="noopener noreferrer" to stop reverse-tabnabbing). A row whose
// URL fails the http(s) scheme gate is SKIPPED (defense-in-depth; D-02 already excludes
// nulls upstream). Row anatomy mirrors renderList's .row: col1 ↗ affordance (.num,
// recolors to --accent on hover), col2 headline (.title) + www-stripped source domain
// (.host), col3 date (.date = formatDate(scraped_at), D-04 — source_posts has no
// published_at). EVERY DB-derived value passes escapeHtml() at this innerHTML sink
// (T-24-05/T-24-06: title, the derived host, AND the href in its attribute context);
// the ↗ glyph + the static button label are literal. D-03: when collapsed and the
// batch exceeds the default-visible cap, append an inline "View all" button that
// re-renders window.currentSignals EXPANDED — no route, no re-query.
function renderSignals(data, expanded) {
    var list = document.getElementById('signals-list');
    if (!list) return;

    // WR-01: filter to safe-URL rows BEFORE slicing/counting so the visible cap and the
    // "View all (N)" count reflect what actually renders — a leading unsafe/empty URL must
    // not silently shrink the visible set below the cap or overstate the total. (safeHttpUrl
    // now also rejects attribute-breakout chars — CR-01.)
    var safe = data.filter(function (s) { return !!safeHttpUrl(s.source_url); });

    if (safe.length === 0) {
        // Fetched rows but none renderable (all unsafe/empty URLs) — benign empty, NOT the
        // loud error branch: the read path itself worked. CR-02: keyed empty copy.
        list.innerHTML = '<p class="signals-empty">' + escapeHtml(t('signals_empty')) + '</p>';
        return;
    }

    var rows = expanded ? safe : safe.slice(0, SIGNALS_DEFAULT_VISIBLE);

    var html = rows.map(function (s) {
        var href = safeHttpUrl(s.source_url);          // re-gated; escapeHtml kept as attribute-context defense-in-depth (CR-01)
        return '<a href="' + escapeHtml(href) + '" class="row signal-row" target="_blank" rel="noopener noreferrer">' +
            '<span class="num">↗</span>' +
            '<span>' +
                '<p class="title">' + escapeHtml(s.title) + '</p>' +
                '<p class="host">' + escapeHtml(signalHost(s.source_url, s.source)) + '</p>' +
            '</span>' +
            '<span class="date">' + escapeHtml(formatDate(s.scraped_at)) + '</span>' +
            '</a>';
    }).join('');

    if (!expanded && safe.length > SIGNALS_DEFAULT_VISIBLE) {
        // CR-02: keyed view-all label; {n} interpolation slot substituted at render time.
        html += '<button type="button" class="view-all" id="signals-view-all">' +
            escapeHtml(t('signals_view_all').replace('{n}', safe.length)) + '</button>';
    }

    list.innerHTML = html;

    var btn = document.getElementById('signals-view-all');
    if (btn) btn.addEventListener('click', function () {
        // WR-02: record the expansion so a later language toggle re-renders expanded.
        signalsExpanded = true;
        renderSignals(window.currentSignals, true);
    });
}

// ─── Reader View ─────────────────────────────────────────────────────────────

function renderArticle(data) {
    var title = getModeTitle(data);
    var content = getModeContent(data);
    var date = formatDate(data.published_at || data.created_at);

    // Update hero with edition info (harmless on the reader route — the .hero is
    // list-scoped post-12-02 and not visible here; the article carries its own
    // magazine header below. Non-list callers still rely on updateHero()).
    updateHero(title, 'Edition #' + data.edition_number + ' \u00b7 ' + date);

    var banner = '';
    if (data.status === 'preview') {
        banner = '<div class="preview-banner">PREVIEW — NOT YET PUBLISHED</div>';
    }

    // Magazine header (D-05) — the reader view's own header, sitting under the
    // static "← Back to Newsletter" control in #reader-view. Serif .page-title
    // display title (headline-only after the HEAD-01 suffix strip) + one mono
    // byline carrying edition/date/mode exactly once (the duplicate .eyebrow line
    // was dropped per HEAD-01/D-01). The {Technical|Strategic} label is resolved
    // from MODES (not hardcoded); every DB-derived string (title) is escapeHtml'd
    // exactly as the list rows are (edition_number is numeric).
    //
    // Phase 34 (LANG-06, D-02/D-03): title/body carry lang="en" when they fell back
    // to English (currentLang==='es' but the _es field was empty). The coming-soon
    // note (D-02) renders ONCE atop the content region when a VISIBLE field (title OR
    // body) fell back — one note per view, never per field.
    // WR-01: didLangFallBack is true whenever the _es field is empty, EVEN when the
    // English base is ALSO empty (nothing actually fell back TO anything). Gate the
    // fall-back signal on the picked/visible value being non-empty, so an ES reader on
    // a fully-empty row sees neither a "próximamente en español" note nor lang="en"
    // markup implying English content that is not there. title/content are the already-
    // resolved picked values (getModeTitle/getModeContent).
    var titleFellBack = didTitleFallBack(data) && !!title;
    var contentFellBack = didContentFallBack(data) && !!content;
    var sep = ' ' + String.fromCharCode(0xB7) + ' ';
    // CR-02: localize the mode label in the byline (mode_strategic / mode_technical).
    // t() falls back to English if the key is absent, so this never regresses.
    var modeLabel = t('mode_' + currentMode);
    var header =
        '<div class="article-header">' +
            '<h1 class="page-title"' + (titleFellBack ? ' lang="en"' : '') + '>' + escapeHtml(title) + '</h1>' +
            // CR-02: keyed edition label ('Edition' / 'Edición') + '#N'. modeLabel is
            // localized via the keyed MODES label lookup (getModeLabel) below.
            '<p class="byline">' + escapeHtml(t('edition_label')) + ' #' + data.edition_number + sep + date + sep + modeLabel + '</p>' +
        '</div>';

    // D-02 note: subtle mono/muted line (the .mode-subtitle styling precedent), NOT a
    // warning banner. t('note_coming_soon_es') = 'próximamente en español'. WR-01: the
    // FellBack flags above are already gated on a visible value, so the note only shows
    // when English content actually stood in for a missing _es field.
    var note = (titleFellBack || contentFellBack) ? comingSoonNote() : '';

    // LANG-07: sanitize the body markdown UNCONDITIONALLY through DOMPurify before
    // innerHTML (stored-XSS gate for machine-translated _es content). The parsed body
    // is injected UNWRAPPED (a wrapper div would break the #newsletter-content >
    // p:first-of-type emphasized-lead rule, a visible English regression). lang="en"
    // for the fallen-back body region is attributed on the #newsletter-content
    // container below (set when content fell back, cleared otherwise).
    var rendered = DOMPurify.sanitize(marked.parse(content));
    var container = document.getElementById('newsletter-content');
    if (contentFellBack) { container.setAttribute('lang', 'en'); } else { container.removeAttribute('lang'); }
    container.innerHTML = header + banner + note + rendered;
}

// D-02 coming-soon note — ONE small subtle mono/muted line, rendered atop a
// fallen-back detail/reader content region. Existing design tokens only (mono
// var(--mono), muted var(--ink-faint)); the .mode-subtitle small-muted-mono line is
// the styling precedent. Static i18n string (t()), not a DOMPurify/escapeHtml target.
function comingSoonNote() {
    return '<p class="lang-note" style="font-family:var(--mono);font-size:12px;color:var(--ink-faint);margin:0 0 var(--space-sm,12px);">' +
               t('note_coming_soon_es') +
           '</p>';
}

async function loadEdition(editionNumber) {
    showDetail('reader');

    var { data, error } = await sb
        .from('newsletters')
        .select('*')
        .eq('edition_number', editionNumber)
        .in('status', ['published', 'preview'])
        .single();

    if (error || !data) {
        document.getElementById('newsletter-content').innerHTML =
            '<p style="color:var(--text-secondary);">Edition not found.</p>';
        updateHero('Edition Not Found', '');
        return;
    }

    window.currentNewsletter = data;
    renderArticle(data);
    window.scrollTo(0, 0);
}

// ─── Subscribe Handler ──────────────────────────────────────────────────────

async function handleSubscribe() {
    var email = document.getElementById('subscribe-email').value.trim();
    var status = document.getElementById('subscribe-status');
    var btn = document.getElementById('subscribe-btn');

    if (!email || !email.includes('@')) {
        // CR-02: keyed status messages (read at click time in the active language).
        status.textContent = t('subscribe_invalid_email');
        return;
    }

    btn.disabled = true;
    btn.textContent = t('subscribe_submitting');

    try {
        // Operator decision 2026-11-30: email carries only the Strategic lens (db 'impact');
        // the lens radio was removed from the form. Technical stays web-only.
        var dbMode = 'impact';

        // Phase 37 (MAIL-01, D-05): read the EXPLICIT language radio (English/Español),
        // mirroring the lens-radio read above. The currentLang fallback guarantees
        // p_language is NEVER null even if no radio is somehow checked — passing null
        // bypasses the migration DEFAULT 'en' and 23502s (33-REVIEW IN-02). The radio
        // is pre-checked to currentLang at init + on lang toggle by syncLangRadio().
        var langRadio = document.querySelector('input[name="lang-pref"]:checked');
        var pLang = langRadio ? langRadio.value : currentLang;
        var { error } = await sb.rpc('subscribe', {
            p_email: email,
            p_mode: dbMode,
            p_language: pLang
        });

        if (error) throw error;

        status.textContent = t('subscribe_success');
        document.getElementById('subscribe-email').value = '';
    } catch (err) {
        console.error('Subscribe error:', err);
        status.textContent = t('subscribe_error');
    }

    btn.disabled = false;
    // CR-02: reset via the keyed button label (matches the data-i18n button text).
    btn.textContent = t('subscribe_button');
}

function scrollToSubscribe() {
    document.getElementById('subscribe-section').scrollIntoView({ behavior: 'smooth' });
}

// ─── Unsubscribe Handler ────────────────────────────────────────────────────

async function handleUnsubscribe() {
    showDetail('unsubscribe');
    var container = document.getElementById('newsletter-content');
    // CR-02: keyed page title (the .hero is hidden on detail routes, so this is for
    // language correctness / a11y of the hero headline element).
    updateHero(t('unsubscribe_title'), '');

    // Parse subscriber ID from hash: #/unsubscribe?id=xxx
    var id = null;
    var hashParts = (window.location.hash || '').split('?');
    if (hashParts[1]) {
        var hashParams = new URLSearchParams(hashParts[1]);
        id = hashParams.get('id');
    }

    // CR-02: keyed unsubscribe copy (static i18n strings, not sanitizer targets).
    // NOTE: this terminal utility page is rendered once after the async RPC and has
    // no rerenderCurrentView branch (re-invoking it would re-fire the RPC), so a
    // language toggle mid-page does not re-localize it — acceptable for a one-shot
    // confirmation page reached only from an email link. escapeHtml the copy since
    // it is injected via innerHTML.
    if (!id) {
        container.innerHTML = '<h2>' + escapeHtml(t('unsubscribe_invalid_heading')) + '</h2>' +
            '<p>' + escapeHtml(t('unsubscribe_invalid_body')) + '</p>';
        return;
    }

    try {
        var { error } = await sb.rpc('unsubscribe', { subscriber_id: id });
        if (error) throw error;
        // CR-02: the resubscribe sentence carries a {home} interpolation slot; the
        // homepage link text is a separate key so the whole sentence stays translatable
        // while 'homepage' remains a real <a href="#/">. Each keyed piece is escapeHtml'd
        // BEFORE the {home} anchor is substituted, so the injected <a> is the only markup.
        var homeLink = '<a href="#/">' + escapeHtml(t('unsubscribe_home_link')) + '</a>';
        var resub = escapeHtml(t('unsubscribe_resubscribe')).replace('{home}', homeLink);
        container.innerHTML = '<h2>' + escapeHtml(t('unsubscribe_done_heading')) + '</h2>' +
            '<p>' + escapeHtml(t('unsubscribe_done_body')) + '</p>' +
            '<p>' + resub + '</p>';
    } catch (err) {
        console.error('Unsubscribe error:', err);
        container.innerHTML = '<h2>' + escapeHtml(t('unsubscribe_failed_heading')) + '</h2>' +
            '<p>' + escapeHtml(t('unsubscribe_failed_body')) + '</p>';
    }
}

// ─── Utility ─────────────────────────────────────────────────────────────────

function escapeHtml(str) {
    var div = document.createElement('div');
    div.appendChild(document.createTextNode(str));
    return div.innerHTML;
}

// CR-01: escapeHtml only HTML-entity-encodes — it does NOT block dangerous URL
// schemes. A javascript:/data: source_url survives escaping and would execute in
// an href. Gate every URL sink through this http(s)-only allowlist before render.
function safeHttpUrl(url) {
    if (typeof url !== 'string') return null;
    var u = url.trim();
    if (!/^https?:\/\//i.test(u)) return null;
    // CR-01: escapeHtml() (textNode→innerHTML) does NOT escape " or ', so a URL carrying a
    // raw attribute-breakout char would inject handlers at the href="..." sink. A valid URL
    // percent-encodes these — reject any raw whitespace/quote/angle-bracket/backtick/backslash
    // (lookbehind-free char class — no WebKit parse risk).
    if (/[\s"'<>`\\]/.test(u)) return null;
    return u;
}

function formatDate(isoStr) {
    if (!isoStr) return '';
    // LANG-04: single date chokepoint. es-MX when Spanish, else en-US. Every
    // render fn routes dates through here, so this is the only locale switch.
    return new Date(isoStr).toLocaleDateString(currentLang === 'es' ? 'es-MX' : 'en-US', {
        year: 'numeric', month: 'long', day: 'numeric'
    });
}

// ─── Language field pickers (Phase 34, LANG-05/LANG-06, design §6/line ~68) ────
//
// pickLangField / didLangFallBack are the SINGLE per-field fallback chokepoint for
// EVERY bilingual field (newsletter content AND block bodies, block meta, timeline
// text — the design's "same rule for block bodies, block meta, and timeline text").
// Both are PURE functions of (obj, base, currentLang) — no global mutable flag, so a
// single render pass touching many fields never conflates their fallback signals.
//
// pickLangField: when currentLang==='es' AND obj[base+'_es'] is non-empty, return
// the Spanish mirror; otherwise the English field (per-field fallback, D-01). Never
// a raw key; null-safe (missing obj / null field coerces to '').
function pickLangField(obj, base) {
    if (!obj) return '';
    if (currentLang === 'es') {
        var es = obj[base + '_es'];
        if (es != null && es !== '') return es;
    }
    var en = obj[base];
    return (en == null) ? '' : en;
}

// didLangFallBack: true ONLY when currentLang==='es' AND the requested _es field is
// empty (so English was shown in place of a requested Spanish field). When
// currentLang==='en', English IS the requested language, so this is NEVER a fallback.
// This is the exact signal both the detail-view "próximamente en español" note (D-02)
// AND the lang="en" screen-reader markup (D-03/LANG-06) gate on (Task 2).
function didLangFallBack(obj, base) {
    if (!obj || currentLang !== 'es') return false;
    var es = obj[base + '_es'];
    return (es == null || es === '');
}

function getModeTitle(data) {
    // Resolve the mode title, then strip the baked edition suffix (HEAD-01/D-03).
    // Applying the strip to the resolved value is the SINGLE chokepoint covering
    // both Technical (data.title) and Strategic (data.title_impact). Operates on
    // the RAW string here, BEFORE escapeHtml() runs at the H1 sink (renderArticle)
    // — escape order preserved. Render-only; stored data is never mutated.
    //
    // Phase 34 (D-01 lang×mode matrix): resolve the mode base FIRST, THEN apply the
    // lang prefer/fall-back via pickLangField over that base — so strategic→es reads
    // title_impact_es (falling back to title_impact), technical→es reads title_es
    // (falling back to title). EDITION_SUFFIX_RE still strips the resolved value,
    // INCLUDING the title_es path.
    //
    // CR-01: the mode-base decision must consider only the LANGUAGE-APPROPRIATE
    // strategic field, not "either language's." An EN reader must pick the strategic
    // base ONLY when the English strategic field exists — otherwise the pre-34
    // graceful fallback to data.title is restored (an EN reader must never be blanked
    // just because a Spanish _es mirror exists). A Spanish reader keeps the OR (es OR
    // en) because pickLangField prefers _es and else falls back to the en strategic
    // value, so either being present is a valid strategic base.
    var hasStrategic = currentLang === 'es'
        ? (data.title_impact || data.title_impact_es)
        : data.title_impact;
    var modeBase = (currentMode === 'strategic' && hasStrategic) ? 'title_impact' : 'title';
    var rawTitle = pickLangField(data, modeBase);
    return String(rawTitle || '').replace(EDITION_SUFFIX_RE, '').trim();
}

function getModeContent(data) {
    // Phase 34 (D-01 lang×mode matrix): mode-resolved base, then per-field lang
    // prefer/fall-back via the shared pickLangField chokepoint.
    // CR-01: language-appropriate strategic gate (see getModeTitle) so an EN reader
    // is never blanked by the mere existence of a content_markdown_impact_es mirror.
    var hasStrategic = currentLang === 'es'
        ? (data.content_markdown_impact || data.content_markdown_impact_es)
        : data.content_markdown_impact;
    var modeBase = (currentMode === 'strategic' && hasStrategic) ? 'content_markdown_impact' : 'content_markdown';
    return pickLangField(data, modeBase);
}

// Thin wrappers over didLangFallBack on the mode-resolved base — true only when
// currentLang==='es' AND the preferred _es field was empty (so English was shown).
// Task 2 gates the detail-view note + lang="en" markup for the article on these.
function didTitleFallBack(data) {
    if (!data) return false;
    // CR-01: mirror getModeTitle's language-appropriate strategic gate so the note /
    // lang="en" markup keys off the SAME base the rendered title resolved from.
    var hasStrategic = currentLang === 'es'
        ? (data.title_impact || data.title_impact_es)
        : data.title_impact;
    var modeBase = (currentMode === 'strategic' && hasStrategic) ? 'title_impact' : 'title';
    return didLangFallBack(data, modeBase);
}

function didContentFallBack(data) {
    if (!data) return false;
    // CR-01: mirror getModeContent's language-appropriate strategic gate.
    var hasStrategic = currentLang === 'es'
        ? (data.content_markdown_impact || data.content_markdown_impact_es)
        : data.content_markdown_impact;
    var modeBase = (currentMode === 'strategic' && hasStrategic) ? 'content_markdown_impact' : 'content_markdown';
    return didLangFallBack(data, modeBase);
}

// Maturity pill — canonical tokens-preview.html markup (lines 78-82): ALWAYS
// exactly 5 seg children; CSS keys the fill off data-stage. MATURITY_STAGE
// resolves the enum; || 1 guards an unexpected value (renders as nascent).
// Module-scoped so renderHub() (plan 04-02) and renderBlock() (plan 04-03)
// share one definition — the only Phase-4-owned pill token site.
function renderMaturityPill(b, deferred) {
    // Phase 13 (D-05): the per-tier accent attribute is dropped — the cascade
    // it fed is retired; the pill recolors to the single --accent via CSS. A
    // deferred block (no synthesized body) forces data-stage="0" so all 5
    // segments fall through to the --line-strong empty fill (MAP-04 empty dots).
    var stage = deferred ? 0 : (MATURITY_STAGE[b.maturity] || 1);
    var label = deferred
        ? 'Maturity: deferred (not yet synthesized)'
        : 'Maturity: ' + escapeHtml(b.maturity) + ' (' + stage + ' of 5)';
    return '<div class="maturity-pill" data-stage="' + stage + '" aria-label="' + label + '">' +
               '<span class="seg"></span><span class="seg"></span><span class="seg"></span><span class="seg"></span><span class="seg"></span>' +
           '</div>';
}

// ─── Map Loaders (Phase 4 — stubs; renderers ship in Wave 2) ──────────────────

// Stub loaders so route() resolves without ReferenceError. Each flips view
// visibility via showView() so the shell works before the Wave 2 renderers
// plug in the data + markup.
async function loadHub() {
    // SCROLL-01: visibility is owned by showLanding() now — loadHub only RENDERS into
    // the #map-view .content-area. (The old showView('map') first line is removed.) The
    // economy_map read is byte-identical (D-16 sb.schema('economy_map'), D-17 NO
    // defensive status filter — RLS is the boundary). Phase 21 adds NO new query.
    // Phase 13 (D-06): the hub header renders inside #map-view .content-area in
    // renderHub() — the shared .hero is scoped to the list route (Phase 12), so
    // no updateHero() call here. The grid fills in once data arrives.

    // Single query — read all seven blocks ordered by sort_order. Per D-16 use
    // sb.schema('economy_map') so supabase-js sets Accept-Profile automatically.
    // Per D-17 NO defensive .eq('status', ...) filter — RLS is the boundary.
    var { data, error } = await sb
        .schema('economy_map')
        .from('blocks')
        .select('slug,title,title_es,subtitle,subtitle_es,accent,tier,sort_order,maturity,live_tension,live_tension_es,current_body_version_id,last_synthesized_at')
        .order('sort_order', { ascending: true });

    if (error || !data || data.length === 0) {
        console.error('loadHub error:', error);
        document.getElementById('map-view').querySelector('.content-area').innerHTML =
            '<p class="entry-preview" style="color:var(--ink-soft);">Map data unavailable.</p>';
        return;
    }

    window.currentBlocks = data;

    // Phase 17 (D-06a, HUB-01) — preview-only hub draft body. Fetched the SAME
    // way as the Task-2 D-03 block fallback but for slug 'agent-economy', gated
    // by PREVIEW_ENABLED. DORMANT in prod (no flag) AND a NO-OP for anon even if
    // reached (RLS exposes only status='published'). Graceful-degrade to null on
    // any error/empty → renderHub falls back to the HUB_STORYLINE constant.
    // Phase 34 (LANG-05/D-06): hubBodyMd carries BOTH language variants as a
    // {body_md, body_md_es} object so a language toggle re-renders the hub from cache
    // without a refetch and renderHub's pickLangField picks the right one per
    // currentLang. Null until a hub body version resolves. Selects widened w/ body_md_es.
    var hubBodyMd = null;
    if (PREVIEW_ENABLED) {
        var hubRes = await sb.schema('economy_map')
            .from('block_body_versions')
            .select('body_md,body_md_es')
            .eq('block_slug', 'agent-economy')
            .eq('status', 'draft')
            .order('created_at', { ascending: false })
            .limit(1);
        if (!hubRes.error && hubRes.data && hubRes.data.length) hubBodyMd = { body_md: hubRes.data[0].body_md, body_md_es: hubRes.data[0].body_md_es };
    }

    // Phase 18 (D-01): prod published-hub-body fetch — mirrors the loadBlock
    // published path (:674-677), flag-INDEPENDENT (NOT inside if (PREVIEW_ENABLED)),
    // so prod renders the PUBLISHED hub article instead of the hardcoded
    // HUB_STORYLINE constant once the hub body is published (D-01/D-02). The hub
    // row is resolved from the EXISTING loadHub blocks select above (no separate
    // hub-row read): the select reads all rows ordered by sort_order with NO tier
    // filter, so the 'agent-economy' row (tier 'hub', migration 043) is returned.
    // Gated on !hubBodyMd so the Phase-17 preview DRAFT fetch above keeps
    // precedence in preview mode — the exact draft-first/published-fallback
    // precedence loadBlock uses (:655-677). Per D-16 sb.schema('economy_map') sets
    // Accept-Profile automatically; per D-17 NO defensive .eq('status','published')
    // — anon RLS exposes ONLY published versions (the boundary). Graceful-degrade:
    // any error/empty leaves hubBodyMd null, never throws (mirrors :676).
    //
    // DOUBLE-SAFE deploy-first no-op proof (D-04 — same reasoning as the Phase-17
    // preview comment at :48-60): agent-economy.current_body_version_id is NULL
    // until the Phase-18 publish batch runs → hubRow.current_body_version_id is
    // null → this fetch is skipped → hubBodyMd stays null → renderHub falls back to
    // the HUB_STORYLINE constant. So shipping this app.js is a PROVABLE visual
    // no-op pre-publish (the NULL pointer → HUB_STORYLINE fallback is the proof).
    // AND independently, anon RLS exposes only status='published' versions, so even
    // a non-null pointer resolves only to published content — never a draft. No new
    // route/view/component/CSS class and no new blocks-select column: the only
    // behavioral change is populating hubBodyMd from the published path.
    var hubRow = data.find(function (b) { return b.slug === 'agent-economy'; });
    if (!hubBodyMd && hubRow && hubRow.current_body_version_id) {
        var hubBodyRes = await sb.schema('economy_map').from('block_body_versions')
            .select('body_md,body_md_es').eq('id', hubRow.current_body_version_id).single();
        if (!hubBodyRes.error && hubBodyRes.data) hubBodyMd = { body_md: hubBodyRes.data.body_md, body_md_es: hubBodyRes.data.body_md_es };
    }

    // Phase 17 (preview-only) — draft proposed_maturity per loaded block.
    // blocks.maturity is stale until the Phase-18 publish watermark (mig 038), so
    // the cards must read the draft's proposed_maturity to preview publish-ready,
    // and a draft-bearing block is no longer rendered DEFERRED. One query,
    // flag-gated; DORMANT in prod (no flag), NO-OP for anon (RLS exposes only
    // published). Migration 041 guarantees at most one open draft per slug.
    var draftMaturity = null;
    var draftSlugs = null;
    if (PREVIEW_ENABLED) {
        var dmRes = await sb.schema('economy_map')
            .from('block_body_versions')
            .select('block_slug,proposed_maturity')
            .eq('status', 'draft');
        if (!dmRes.error && dmRes.data) {
            draftMaturity = {};
            draftSlugs = {};
            // A draft row for a slug means a loaded draft body exists — the same
            // signal loadBlock keys body rendering off — so the card is NOT
            // deferred in preview. proposed_maturity may be null on a draft; the
            // pill then falls back to blocks.maturity rather than forcing DEFERRED.
            dmRes.data.forEach(function(r) {
                draftSlugs[r.block_slug] = true;
                if (r.proposed_maturity) draftMaturity[r.block_slug] = r.proposed_maturity;
            });
        }
    }

    // Phase 34 (LANG-05, D-06): stash renderHub's non-blocks args so
    // rerenderCurrentView() can re-render the hub from cache on a language toggle
    // WITHOUT refetching and without dropping the published hub body (which would
    // otherwise fall back to HUB_STORYLINE). window.currentBlocks already holds
    // the blocks array (set above); these three complete renderHub's arg tuple.
    window.currentHubBodyMd = hubBodyMd;
    window.currentHubDraftMaturity = draftMaturity;
    window.currentHubDraftSlugs = draftSlugs;

    renderHub(data, hubBodyMd, draftMaturity, draftSlugs);
}

function renderHub(data, hubBodyMd, draftMaturity, draftSlugs) {
    // 1. Updated stamp — latest last_synthesized_at across all blocks (D-06).
    //    ISO string-sort orders correctly; omit the stamp entirely when every
    //    block has a null last_synthesized_at (v1 state). Phase 13: the hub
    //    header renders INSIDE #map-view .content-area, not via updateHero()
    //    (Phase 12 scoped the shared .hero to the list route — PATTERNS gotcha).
    var latest = data.map(function(b) { return b.last_synthesized_at; }).filter(Boolean).sort().pop();
    var subline = latest
        ? '<p class="hero-date">updated ' + escapeHtml(formatDate(latest)) + '</p>'
        : '';

    // 2. Group by tier. The query is already sort_order-ascending, so each
    //    filtered array preserves the seed order (Phase 2 D-23): substrate 1-3,
    //    behavior 4-6, frame 7.
    var substrateBlocks = data.filter(function(b) { return b.tier === 'substrate'; });
    var behaviorBlocks = data.filter(function(b) { return b.tier === 'behavior'; });
    var frameBlocks = data.filter(function(b) { return b.tier === 'frame'; });

    // 3. Single card — whole <a> is the click target (D-14). encodeURIComponent
    //    on the slug is defense-in-depth; every DB string is escapeHtml'd. A
    //    block with no synthesized body (current_body_version_id null) renders
    //    as a full-width DEFERRED card with empty dots + a "· DEFERRED" tag
    //    (MAP-04, D-04). The deferred state is derived in JS from a column
    //    already in the loadHub select — NO .eq('status',…) filter (D-17, RLS).
    function renderTile(b) {
        // Phase 17 (preview-only): a draft-bearing block previews as publish-ready
        // — never DEFERRED (keyed off draft-body existence, the same signal
        // loadBlock uses), and its pill reflects the draft's proposed_maturity when
        // present (blocks.maturity is stale pre-publish). Both maps are null in prod
        // → identical pre-change behavior (deferred keyed off current_body_version_id).
        var hasDraftBody = !!(draftSlugs && draftSlugs[b.slug]);
        var previewMaturity = (draftMaturity && draftMaturity[b.slug]) ? draftMaturity[b.slug] : null;
        var deferred = !b.current_body_version_id && !hasDraftBody;
        var pillArg = previewMaturity ? { maturity: previewMaturity } : b;
        var cls = deferred ? 'card card-deferred' : 'card';
        var dotsRow = deferred
            ? '<div class="card-dots-row">' + renderMaturityPill(pillArg, true) +
                  '<span class="deferred-tag">· DEFERRED</span></div>'
            : renderMaturityPill(pillArg, false);
        // Phase 34 (LANG-06, D-01/D-03): title/subtitle read _es via pickLangField
        // with per-field English fallback; picked value stays INSIDE the existing
        // escapeHtml text context (no new attribute-context XSS surface). Aggregate
        // view — SILENT fallback (no note) but lang="en" on each fallen-back element,
        // gated on the per-field didLangFallBack (D-03/LANG-06).
        return '<a href="#/map/' + encodeURIComponent(b.slug) + '" class="' + cls + '">' +
                   '<h3 class="tile-title"' + (didLangFallBack(b, 'title') ? ' lang="en"' : '') + '>' + escapeHtml(pickLangField(b, 'title')) + '</h3>' +
                   '<p class="tile-subtitle"' + (didLangFallBack(b, 'subtitle') ? ' lang="en"' : '') + '>' + escapeHtml(pickLangField(b, 'subtitle')) + '</p>' +
                   dotsRow +
               '</a>';
    }

    // 4. Tier section wrapper — emits a <section class="tier-section"> with a
    //    <h2 class="tier-label"> heading ABOVE a <div class="grid"> of cards
    //    (MAP-01/03; the label sits above the grid, not inside it). Skips an
    //    empty array so no dangling heading appears (defensive; the seed always
    //    fills all three tiers).
    function tierSection(label, blocks) {
        if (!blocks.length) return '';
        return '<section class="tier-section">' +
                   '<h2 class="tier-label">' + label + '</h2>' +
                   '<div class="grid">' +
                       blocks.map(renderTile).join('') +
                   '</div>' +
               '</section>';
    }

    // 5. In-content hub header (D-06) + three tier grids, written to the
    //    #map-view's .content-area. Order: serif "The Agent Economy" page-title,
    //    optional mono "updated {date}" sub-line (only when latest exists),
    //    hub intro, then the tier grids. No eyebrow kicker (UI-SPEC §5).
    //    Phase 17 (D-06a/c, HUB-01): when a hub draft body is present (preview
    //    only), render the trimHubBody()'d intro via marked.parse (the same body
    //    path as :586 — no new capability); the trim drops the Tier-1/Tier-2
    //    prose block-list so it appears ONCE, as the cards. Graceful fallback to
    //    the escapeHtml'd HUB_STORYLINE constant pre-publish (P15-D-04) — the
    //    constant is NOT deleted. The marked.parse'd hub intro is also where the
    //    7 hub→block #/map/<slug> links would render, but click-through is
    //    already satisfied by the cards; the trimmed intro keeps the thesis +
    //    two-tier framing only.
    // Quick task 260609-ivq (HUB title de-dup): the hub chrome <h1> below renders
    // the canonical 'The Agent Economy' title, but the stored hub body still opens
    // with its own `# The Agent Economy` H1 → a duplicate under marked.parse. Run
    // trimHubBody FIRST (cuts the Tier-1/Tier-2 prose block-list tail), THEN
    // stripLeadingTitleH1 on the result (strips only the leading title H1 at the
    // head, tagline KEPT). Pass the exact chrome literal 'The Agent Economy' so the
    // body's leading H1 matches and is dropped. Pre-publish (null hubBodyMd) both
    // helpers return null → the HUB_STORYLINE fallback path is an unchanged no-op.
    // Phase 34 (LANG-05/LANG-06/LANG-07, D-01/D-02): hubBodyMd is a {body_md,
    // body_md_es} object — pick the language via pickLangField before trim/strip so a
    // lang toggle renders the ES hub body when present, English otherwise (per-field
    // fallback, D-01). The picked markdown is sanitized UNCONDITIONALLY via DOMPurify
    // before innerHTML (LANG-07 stored-XSS gate). When a real published hub body fell
    // back to English, the storyline region carries lang="en" + the coming-soon note
    // (D-02, the storyline IS a detail-like content region — the tiles stay silent
    // aggregate). The HUB_STORYLINE constant fallback (null body) is NOT a lang
    // fallback — it is the pre-publish English default, so no note there.
    // ART-06 (2026-09-14): el h1 'The Agent Economy' y el intro del hub (cuerpo publicado
    // o HUB_STORYLINE) quedaron ABSORBIDOS por el artículo vivo, que ahora abre la sección
    // #map por encima de este render (index.html ART-01) con su propio h1 y standfirst.
    // Renderizar ambos aquí sería duplicarlos en la misma pantalla. Este render queda como
    // DIRECTORIO: encabezado corto keyed (hub_directory) + leyenda + subline + rejillas.
    // hubBodyMd/trimHubBody/HUB_STORYLINE y sus fetches en loadHub quedan DORMANT, no
    // borrados: son el camino del cuerpo ES del hub y se retiran (o reusan para la
    // variante ES del artículo) cuando esa decisión se tome.

    // WIDTH-01 (D-03, RESEARCH Open Question #1): wrap the hub header trio — the
    // page-title, optional subline, and hub intro — in a .prose div so the
    // narrative reads at ~64ch, while the three tier card grids render OUTSIDE the
    // wrapper at the wide band established by the #map-view .content-area.wide
    // wrapper (index.html). Pure presentational wrap — no change to the trim/strip/
    // fallback body path, tierSection, or the grid column count.
    // GRID-02 (D-07): a maturity legend, ONCE, directly under the page-title
    // inside the .prose header. It MIRRORS the real 5-seg .maturity-pill the
    // cards use (data-stage="1" → 1 filled + 4 empty = ■ □ □ □ □) so the legend's
    // scale literally equals the cards' scale — that equality IS the requirement.
    // The pill here is a STATIC decorative sample (aria-hidden); the surrounding
    // mono labels carry the meaning. D-09: this adds NO new economy_map query —
    // per-card fill still derives from stored MATURITY_STAGE[b.maturity]
    // (renderMaturityPill), and the existing sb.schema('economy_map') read is
    // untouched. No DB value is interpolated here, so nothing to escapeHtml.
    var maturityLegend =
        '<div class="legend">' +
            '<span class="legend-label">Maturity</span>' +
            '<div class="maturity-pill" data-stage="1" aria-hidden="true">' +
                '<span class="seg"></span><span class="seg"></span><span class="seg"></span><span class="seg"></span><span class="seg"></span>' +
            '</div>' +
            '<span class="legend-label">nascent &rarr; established</span>' +
        '</div>';

    // CR-02: keyed labels. t('tier_'+key) falls back to English. ART-06: sin h1 ni
    // hubIntroHtml — el artículo es el argumento, esto es la navegación.
    var html =
        '<div class="prose">' +
            '<h2 class="tier-label">' + escapeHtml(t('hub_directory')) + '</h2>' +
            maturityLegend +
            subline +
        '</div>' +
        tierSection(t('tier_substrate'), substrateBlocks) +
        tierSection(t('tier_behavior'), behaviorBlocks) +
        tierSection(t('tier_frame'), frameBlocks);

    document.getElementById('map-view').querySelector('.content-area').innerHTML = html;
    window.scrollTo(0, 0);
}

async function loadBlock(slug) {
    showDetail('block');

    // D-11: reset expand state on every entry into a block page. The Wave 3
    // idle poll (plan 04-05) reads this flag to choose limit(30) vs unbounded.
    timelineExpanded = false;

    // Fire the blocks-row + timeline-entries queries in parallel (D-16). Per
    // D-17 NO defensive filters: no .eq('status', 'published') on blocks, no
    // .neq('block_slug', 'unsorted') on timeline — RLS is the boundary. The
    // .eq('block_slug', slug) filter is functional scoping, not security.
    var blockRes, timelineRes;
    var pair = await Promise.all([
        sb.schema('economy_map').from('blocks').select('*').eq('slug', slug).single(),
        sb.schema('economy_map').from('timeline_entries').select('block_slug,event_date,what_shifted,what_shifted_es,why_it_mattered,why_it_mattered_es,source_url').eq('block_slug', slug).order('event_date', { ascending: false }).limit(30)
    ]);
    blockRes = pair[0];
    timelineRes = pair[1];

    if (blockRes.error || !blockRes.data) {
        document.getElementById('block-content').innerHTML = '<p style="font-family:var(--serif);color:var(--ink-soft);">Block not found.</p>';
        updateHero('Block Not Found', '');
        console.error('loadBlock error:', blockRes.error);
        return;
    }

    // Timeline query failures degrade gracefully — the block still renders, just
    // without Evolution entries.
    var timelineEntries = (timelineRes.error || !timelineRes.data) ? [] : timelineRes.data;

    // Body resolution. Phase 17 (D-03, LINK-01 + preview-maturity fix): in preview
    // mode the loaded DRAFT takes precedence so the page shows exactly what Phase
    // 18 will publish — its body AND its proposed_maturity (blocks.maturity stays
    // stale until the publish watermark, mig 038). Flag-gated: prod (no flag)
    // skips the draft entirely and takes the unchanged published path below, so
    // the deployed render is a byte-for-byte no-op. Migration 041 guarantees at
    // most ONE open draft per slug, so .limit(1)+array (NOT .single()) returns 0/1
    // cleanly; created_at is the append-ordering column (15-CONTRACT §Body
    // storage). The .eq('status','draft') is the deliberate, flag-gated INVERSE of
    // the D-17-forbidden defensive .eq('status','published') — functional scoping
    // for the preview-only path, never reachable for anon. Graceful-degrade: any
    // error/empty leaves bodyMd null, never throws. renderBlock's marked.parse
    // (:586) turns the in-body #/map/<slug> links into real <a href> (LINK-01).
    // Phase 34 (LANG-05/D-06): bodyMd carries BOTH language variants as a
    // {body_md, body_md_es} object so a language toggle re-renders from cache without
    // a refetch and renderBlock's pickLangField picks the right one per currentLang.
    // Null until a body version resolves. The selects are widened with body_md_es.
    var bodyMd = null;
    if (PREVIEW_ENABLED) {
        var draftRes = await sb.schema('economy_map')
            .from('block_body_versions')
            .select('body_md,body_md_es,proposed_maturity')
            .eq('block_slug', slug)
            .eq('status', 'draft')
            .order('created_at', { ascending: false })
            .limit(1);
        if (!draftRes.error && draftRes.data && draftRes.data.length) {
            bodyMd = { body_md: draftRes.data[0].body_md, body_md_es: draftRes.data[0].body_md_es };
            // Preview the draft's proposed_maturity in the pill (blocks.maturity
            // is stale pre-publish). Overrides this local fetch row only.
            if (draftRes.data[0].proposed_maturity) blockRes.data.maturity = draftRes.data[0].proposed_maturity;
        }
    }

    // Published body (D-10 / D-17) — unchanged prod path. Per D-17 NO
    // .eq('status','published'); RLS exposes only published versions to anon. In
    // preview this is reached only when no draft was found above.
    if (!bodyMd && blockRes.data.current_body_version_id) {
        var bodyRes = await sb.schema('economy_map').from('block_body_versions').select('body_md,body_md_es').eq('id', blockRes.data.current_body_version_id).single();
        if (!bodyRes.error && bodyRes.data) bodyMd = { body_md: bodyRes.data.body_md, body_md_es: bodyRes.data.body_md_es };
    }

    // Stash for the Wave 3 idle poll (plan 04-05).
    window.currentBlock = blockRes.data;
    window.currentTimelineEntries = timelineEntries;
    // Phase 34 (LANG-05, D-06): stash the resolved body markdown so
    // rerenderCurrentView() can re-render the block from cache on a language
    // toggle WITHOUT refetching and without losing the body section. renderBlock's
    // body arg is not otherwise cached anywhere; this is the only cache home.
    window.currentBlockBodyMd = bodyMd;

    // Hero per D-02: title + synthesized date when non-null, else no date.
    // CR-02: keyed synth label ({date} slot). The .hero is hidden on detail routes
    // (showDetail), so this is belt-and-suspenders for language correctness.
    var dateText = blockRes.data.last_synthesized_at
        ? t('status_synthesized').replace('{date}', formatDate(blockRes.data.last_synthesized_at))
        : '';
    updateHero(pickLangField(blockRes.data, 'title'), dateText);

    renderBlock(blockRes.data, bodyMd, timelineEntries);
    window.scrollTo(0, 0);

    // Wave 3 (plan 04-05): start the visibility-aware 60s Evolution idle poll
    // (D-05/D-06/D-07). The block-not-found branch above returns BEFORE here, so
    // the poll only starts on the success path.
    startEvolutionPoll(slug);
}

// Six-part block-page composition (D-08): Title → tension → body → Evolution.
function renderBlock(block, bodyMd, entries) {
    // A. Header — always renders. D-09 inline pill, right-aligned (CSS). Phase 13
    //    (D-05): the per-tier accent attribute is dropped — the cascade it fed is
    //    retired; the inline pill recolors to the single --accent via CSS.
    // Phase 34 (LANG-06, D-01/D-02): title reads _es via pickLangField (per-field
    // English fallback); lang="en" on the <h1> when it fell back. The coming-soon
    // note (D-02) renders ONCE atop the detail content when a visible field (title,
    // tension, or body) fell back — composed at the end of this fn.
    var pickedTitle = pickLangField(block, 'title');
    // WR-01: only signal a fall-back when the picked (visible) English title actually
    // has content — an empty _es AND empty English title means nothing fell back TO
    // anything, so no lang="en" markup and (below) no coming-soon note.
    var titleFellBack = didLangFallBack(block, 'title') && !!pickedTitle;
    var headerHtml =
        '<header class="block-header">' +
            '<h1' + (titleFellBack ? ' lang="en"' : '') + '>' + escapeHtml(pickedTitle) + '</h1>' +
            renderMaturityPill(block) +
        '</header>';

    // B. Tension — D-10 quiet hide when the seed placeholder. Exact-string match
    //    against LIVE_TENSION_PLACEHOLDER (Phase 2 D-21 em-dash U+2014).
    //    Phase 34 (LANG-06, D-01): read live_tension via pickLangField ONCE into a
    //    local, then use that PICKED value for BOTH the placeholder guard AND the
    //    render — otherwise an ES tension with an EN-placeholder English mirror
    //    would mis-hide. lang="en" on the .block-tension section when it fell back.
    var pickedTension = pickLangField(block, 'live_tension');
    var tensionFellBack = didLangFallBack(block, 'live_tension');
    var tensionShown = !!(pickedTension && pickedTension !== LIVE_TENSION_PLACEHOLDER);
    var tensionHtml = '';
    if (tensionShown) {
        tensionHtml = '<section class="block-tension"' + (tensionFellBack ? ' lang="en"' : '') + '>' + escapeHtml(pickedTension) + '</section>';
    }

    // C. Body — D-10 hide when null/missing; D-18 marked.parse (the only path
    //    that bypasses escapeHtml — same precedent as renderArticle()). Residual
    //    XSS-via-markdown accepted under threat T-04-03-01; the Phase 9 publish
    //    gate (operator approval) is the compensating control.
    // Phase 34 (LANG-06/LANG-07, D-01): bodyMd is a {body_md, body_md_es} object (or
    // null) — pick the language via pickLangField (D-06 cache re-render). The picked
    // markdown is sanitized UNCONDITIONALLY via DOMPurify before innerHTML (LANG-07
    // stored-XSS gate for machine-translated _es content). lang="en" on the
    // .block-body section when it fell back.
    var bodyHtml = '';
    var pickedBody = pickLangField(bodyMd, 'body_md');
    var bodyFellBack = didLangFallBack(bodyMd, 'body_md');
    if (pickedBody) {
        // Bug fix (#/map/<slug> duplicate title): the header branch (A) already
        // renders block.title, but the published canonical bodies begin with their
        // own `# <Title>` H1 (Phase 16 load / Phase 18 publish), so marked.parse was
        // rendering a SECOND identical title. Strip that leading title H1 via the
        // shared guarded helper (quick task 260609-ivq refactor of the prior inline
        // strip — IDENTICAL behavior: title-matching H1 dropped, tagline KEPT, a
        // body opening with a DIFFERENT first heading is a byte-identical no-op).
        var renderMd = stripLeadingTitleH1(pickedBody, pickedTitle);
        bodyHtml = '<section class="block-body"' + (bodyFellBack ? ' lang="en"' : '') + '>' + DOMPurify.sanitize(marked.parse(renderMd)) + '</section>';
    }

    // D-02 note: ONE coming-soon note atop the block's detail content when a VISIBLE
    // field (title, the SHOWN tension, or the body) fell back to English. Never per
    // field. The tension only counts when it is actually rendered (tensionShown).
    var blockNote = (titleFellBack || (tensionShown && tensionFellBack) || (pickedBody && bodyFellBack)) ? comingSoonNote() : '';

    // D. Evolution — always renders (even with zero entries). Newest-first per
    //    RNDR-07 (the .order() clause already sorted the array). 30-cap +
    //    show-all per D-11: the button appears only when the result hit the cap
    //    and we are not already expanded.
    var evolutionHtml =
        '<section class="evolution">' +
            // CR-02: keyed Evolution heading + show-all label ({n} count slot).
            '<h2>' + escapeHtml(t('evolution_heading')) + '</h2>' +
            '<div id="evolution-entries">' + renderTimelineEntries(entries, timelineExpanded) + '</div>' +
            (entries.length === 30 && !timelineExpanded
                ? '<button class="timeline-show-all" onclick="expandTimeline()">' +
                    escapeHtml(t('evolution_show_all').replace('{n}', entries.length)) + '</button>'
                : '') +
        '</section>';

    // E. Compose. The ← Map back-link lives in the static plan-04-01 markup
    //    (sibling to #block-content), so the renderer does not emit it. The D-02
    //    coming-soon note (blockNote) sits atop the detail content, under the header.
    document.getElementById('block-content').innerHTML = headerHtml + blockNote + tensionHtml + bodyHtml + evolutionHtml;
}

// Evolution entry list — matches tokens-preview.html lines 114-125 (with source)
// and 128-137 (without source). Newest-first ordering is already in the array.
// Factored out so the Wave 3 idle poll (plan 04-05) can re-use it.
function renderTimelineEntries(entries, expanded) {
    if (!entries || entries.length === 0) {
        // Graceful empty state — distinct from D-10 hide-section; Evolution always
        // renders per D-08, just with this message when there are no entries yet.
        // CR-02: keyed empty-state copy.
        return '<p style="font-family:var(--serif);color:var(--ink-soft);">' + escapeHtml(t('evolution_empty')) + '</p>';
    }
    return entries.map(function(e) {
        // CR-01: only render the source link/attr when the URL is http(s). A
        // javascript:/data: URL fails safeHttpUrl and is dropped (no href, no
        // data-source) — escapeHtml alone would NOT make those schemes safe.
        var safeUrl = safeHttpUrl(e.source_url);
        var hasSource = safeUrl !== null;
        // event_date goes through formatDate; escapeHtml the result defensively.
        // what_shifted / why_it_mattered are HTML-escaped; source_url is both
        // scheme-validated (safeHttpUrl) and HTML-escaped.
        var dateText = escapeHtml(formatDate(e.event_date));
        // Phase 34 (LANG-06, D-01/D-03): what_shifted/why_it_mattered read _es via
        // pickLangField (per-field English fallback), staying inside the existing
        // escapeHtml text context. Aggregate view — SILENT fallback (no note) but
        // lang="en" on each fallen-back span, gated on per-field didLangFallBack.
        var line1 =
            '<div class="timeline-line1">' +
                '<time class="timeline-date">' + dateText + '</time>' +
                '<span class="timeline-sep">·</span>' +
                '<span class="timeline-what"' + (didLangFallBack(e, 'what_shifted') ? ' lang="en"' : '') + '>' + escapeHtml(pickLangField(e, 'what_shifted')) + '</span>' +
            '</div>';
        var line2Inner = '<span class="timeline-why"' + (didLangFallBack(e, 'why_it_mattered') ? ' lang="en"' : '') + '>' + escapeHtml(pickLangField(e, 'why_it_mattered')) + '</span>';
        if (hasSource) {
            line2Inner += '<a class="timeline-source" href="' + escapeHtml(safeUrl) + '" target="_blank" rel="noopener noreferrer">source ↗</a>';
        }
        var line2 = '<div class="timeline-line2">' + line2Inner + '</div>';
        // Source-null (or unsafe-scheme) variant omits the data-source attribute
        // entirely (T-04-03-03; style-map.css lines 91-94 contract).
        var open = hasSource
            ? '<article class="timeline-entry" data-source="' + escapeHtml(safeUrl) + '">'
            : '<article class="timeline-entry">';
        return open + line1 + line2 + '</article>';
    }).join('');
}

// Show-all expand (D-11) — one-shot. Top-level declaration so the inline
// onclick="expandTimeline()" can reach it (matches scrollToSubscribe pattern).
async function expandTimeline() {
    if (!window.currentBlock) return;
    timelineExpanded = true;
    var slug = window.currentBlock.slug;
    var res = await sb.schema('economy_map').from('timeline_entries').select('block_slug,event_date,what_shifted,what_shifted_es,why_it_mattered,why_it_mattered_es,source_url').eq('block_slug', slug).order('event_date', { ascending: false });
    if (res.error || !res.data) return;
    window.currentTimelineEntries = res.data;
    document.getElementById('evolution-entries').innerHTML = renderTimelineEntries(res.data, true);
    var btn = document.querySelector('.timeline-show-all');
    if (btn) btn.remove();  // one-shot per D-11
}

// Status page — the maturity snapshot surface (RNDR-03). Reads the SAME
// economy_map.blocks source as the hub (RNDR-04 one source of truth), trimmed to
// the columns a status row needs (drops live_tension + current_body_version_id
// vs loadHub). Per D-15 rows are non-clickable divs; per D-17 NO defensive
// .eq('status', ...) filter — RLS is the boundary.
async function loadStatus() {
    showDetail('status');

    var { data, error } = await sb
        .schema('economy_map')
        .from('blocks')
        .select('slug,title,title_es,subtitle,subtitle_es,accent,tier,sort_order,maturity,last_synthesized_at')
        .order('sort_order', { ascending: true });

    if (error || !data || data.length === 0) {
        document.getElementById('status-content').innerHTML = '<p style="font-family:var(--serif);color:var(--ink-soft);padding:20px 24px;">Status data unavailable.</p>';
        // CR-02: keyed status page header.
        updateHero(t('status_page_header'), '');
        console.error('loadStatus error:', error);
        return;
    }

    // Stash for symmetry with the other loaders (status has no re-render hooks in
    // v1 — no setMode dependency, no poll — but the assignment matches the pattern).
    window.currentStatusBlocks = data;

    // Hero per D-02: status page header + 'updated <NOW>'. If the operator finds
    // the "updated NOW" affordance noisy, that is a CSS-only follow-up.
    // CR-02: keyed status page header.
    updateHero(t('status_page_header'), 'updated ' + formatDate(new Date().toISOString()));

    renderStatus(data);
}

// Status renderer — one snapshot row per block, tier-grouped (D-15). Same three
// sections as the hub. Rows are <div>s, NOT links (status is the snapshot
// surface; the hub is navigation). Reuses the module-scoped renderMaturityPill.
function renderStatus(data) {
    // Group by tier the same way renderHub does. The query is already
    // sort_order-ascending, so each filtered array preserves seed order.
    var substrateBlocks = data.filter(function(b) { return b.tier === 'substrate'; });
    var behaviorBlocks = data.filter(function(b) { return b.tier === 'behavior'; });
    var frameBlocks = data.filter(function(b) { return b.tier === 'frame'; });

    // Single row (D-15): pill + title + (optional) subtitle + synth timestamp.
    // Phase 13 (D-05): the per-tier accent attribute is dropped — the left-border
    // stripe recolors to the single --accent via CSS. Every DB string and the
    // computed synthText passes through escapeHtml.
    function renderStatusRow(b) {
        // CR-02: keyed synth status; {date} slot substituted with the formatted date.
        var synthText = b.last_synthesized_at
            ? t('status_synthesized').replace('{date}', formatDate(b.last_synthesized_at))
            : t('status_never_synthesized');
        // Phase 34 (LANG-06, D-01/D-03): title/subtitle read _es via pickLangField
        // (per-field English fallback); read the PICKED subtitle for the truthiness
        // guard so an absent-subtitle row still renders clean. Aggregate view —
        // SILENT fallback (no note) but lang="en" on each fallen-back element, gated
        // on per-field didLangFallBack.
        var pickedSubtitle = pickLangField(b, 'subtitle');
        return '<div class="status-row">' +
                   renderMaturityPill(b) +
                   '<div class="status-title"' + (didLangFallBack(b, 'title') ? ' lang="en"' : '') + '>' + escapeHtml(pickLangField(b, 'title')) + '</div>' +
                   (pickedSubtitle ? '<div class="status-subtitle"' + (didLangFallBack(b, 'subtitle') ? ' lang="en"' : '') + '>' + escapeHtml(pickedSubtitle) + '</div>' : '') +
                   '<time class="status-synth">' + escapeHtml(synthText) + '</time>' +
               '</div>';
    }

    // Tier section wrapper — <section class="tier-section"> with a
    // <h2 class="tier-label"> heading, same as renderHub. Skip empty arrays
    // (defensive — the seed always fills all three tiers).
    function tierSection(label, blocks) {
        if (!blocks.length) return '';
        return '<section class="tier-section">' +
                   '<h2 class="tier-label">' + label + '</h2>' +
                   blocks.map(renderStatusRow).join('') +
               '</section>';
    }

    // CR-02: keyed tier labels (shared with the hub).
    var html =
        tierSection(t('tier_substrate'), substrateBlocks) +
        tierSection(t('tier_behavior'), behaviorBlocks) +
        tierSection(t('tier_frame'), frameBlocks);

    document.getElementById('status-content').innerHTML = html;
    window.scrollTo(0, 0);
}

// ─── Evolution Idle Poll (Phase 4 plan 04-05) ─────────────────────────────────

// Visibility-aware 60s idle poll that refreshes ONLY the Evolution section on a
// block page (D-05 no Realtime, D-06 timeline-only, D-07 60s + visibility-aware,
// D-11 respects timelineExpanded). RNDR-06: a new timeline_entries insert appears
// within ~60s while the operator stays on the block page.

// Clear any active poll. Idempotent — safe to call when no handle is set.
function stopEvolutionPoll() {
    if (evolutionPollHandle !== null) {
        clearInterval(evolutionPollHandle);
        evolutionPollHandle = null;
    }
}

// Re-query timeline_entries for the given slug and repaint #evolution-entries
// (matches the renderArticle/renderList innerHTML-replace idiom — PATTERNS
// §"No analog found" mitigation row 3). Async; the interval callback fires it
// fire-and-forget. Guards: visibility (D-07) and a hash/slug re-check (race —
// the operator may have navigated away between the tick and this fn running).
async function pollEvolution(slug) {
    if (document.visibilityState !== 'visible') return;  // D-07 visibility guard
    if (!window.location.hash.startsWith('#/map/' + slug)) return;  // race re-check
    // D-06: re-query ONLY timeline_entries — never blocks / block_body_versions.
    var query = sb.schema('economy_map').from('timeline_entries')
        .select('block_slug,event_date,what_shifted,why_it_mattered,source_url')
        .eq('block_slug', slug)
        .order('event_date', { ascending: false });
    if (!timelineExpanded) query = query.limit(30);  // D-11 — respect expand-state
    var { data, error } = await query;
    if (error || !data) return;  // graceful no-op on transient error
    window.currentTimelineEntries = data;
    var container = document.getElementById('evolution-entries');
    if (container) container.innerHTML = renderTimelineEntries(data, timelineExpanded);
    // Keep the Show-all button in sync with the (possibly changed) result. When
    // collapsed and the cap is hit but no button exists, append one; when
    // expanded, remove any leftover button (matches expandTimeline's one-shot).
    var btn = document.querySelector('.timeline-show-all');
    if (!timelineExpanded && data.length === 30 && !btn) {
        var evolutionSection = document.querySelector('.evolution');
        if (evolutionSection) {
            var newBtn = document.createElement('button');
            newBtn.className = 'timeline-show-all';
            newBtn.setAttribute('onclick', 'expandTimeline()');
            // CR-02: keyed show-all label ({n} count slot). textContent (not innerHTML)
            // since the label is plain text.
            newBtn.textContent = t('evolution_show_all').replace('{n}', data.length);
            evolutionSection.appendChild(newBtn);
        }
    }
    if (timelineExpanded && btn) {
        btn.remove();
    }
}

// Start a fresh 60s poll for the given slug. Defensively stops any prior handle so
// navigating between blocks never leaks a stale interval (T-04-05-01 / -04). The
// inner callback is non-async and fires-and-forgets the async pollEvolution.
function startEvolutionPoll(slug) {
    stopEvolutionPoll();  // defensive — ensure no stale handle
    evolutionPollHandle = setInterval(function() {
        pollEvolution(slug);
    }, 60000);  // D-07 cadence floor
}

// ─── Nav Shell: route-derived active tab (NAV-02) ─────────────────────────────

// Map the getRoute() view string → the nav tab that should be active, per the
// UI-SPEC route→tab table (verbatim): list/reader → newsletter; map/block/status
// → map; about → about; unsubscribe → none. Active state is ROUTE-derived (called
// inside route() on load + every hashchange), NOT click-derived. Defensive
// null-checks per PATTERNS §3 — if no .tab elements exist, no-op safely.
function setActiveTab(view) {
    var VIEW_TO_TAB = {
        list: 'newsletter',
        reader: 'newsletter',
        map: 'map',
        block: 'map',
        status: 'map',
        about: 'about'
        // unsubscribe → undefined → no active tab (utility page)
    };
    var targetTab = VIEW_TO_TAB[view]; // undefined for unsubscribe / unknown
    var tabs = document.querySelectorAll('.tab');
    if (!tabs || !tabs.length) return;
    tabs.forEach(function(el) {
        var isActive = el.dataset.tab === targetTab;
        el.classList.toggle('active', isActive);
        if (isActive) {
            el.setAttribute('aria-current', 'page');
        } else {
            el.removeAttribute('aria-current');
        }
    });
}

// ─── Scroll-Spy (SCROLL-02) ───────────────────────────────────────────────────

// R32-TABS: the set of landing section ids. STATIC LITERALS only — these ids are passed
// to getElementById and NEVER come from location.hash (Security V5 / T-21-04 — no hash
// value reaches a DOM sink). Used by showLanding()'s contained one-of-four display
// gating (show the active section, hide the rest). Order is not load-bearing anymore
// (nav order is index.html-driven) but is kept aligned to the nav for readability:
// Agent-Economy first per R32-DEFAULT is a nav concern; this array is a membership set.
var LANDING_SECTION_IDS = ['map', 'newsletter', 'signals', 'about'];

// Toggle the nav .active class + aria-current onto the .tab anchor whose href matches
// '#' + sectionId, clearing the rest. This replicates setActiveTab's classList.toggle
// + aria-current pair EXACTLY (NAV-02 a11y parity) — used by both the IO (on scroll)
// and showLanding's initial sync (Pitfall 3, before the IO takes over). Defensive
// null-check per PATTERNS §3.
function setActiveTabForSection(sectionId) {
    var tabs = document.querySelectorAll('.tab');
    if (!tabs || !tabs.length) return;
    tabs.forEach(function(el) {
        var isActive = el.getAttribute('href') === '#' + sectionId;
        el.classList.toggle('active', isActive);
        if (isActive) {
            el.setAttribute('aria-current', 'page');
        } else {
            el.removeAttribute('aria-current');
        }
    });
}

// R32-TABS (SCROLL-02): the IntersectionObserver scroll-spy was REMOVED. Under contained
// tabs there is no cross-tab scroll for it to observe — the active nav tab is set
// explicitly by setActiveTabForSection() on every landing route (in route() +
// showLanding()). This reverses the Phase-21 single-scroll + IO design (operator reversal
// 2026-09-09).

// ─── Init ────────────────────────────────────────────────────────────────────

// R32-TABS: branch on r.mode. DETAIL -> setActiveTab (detail-only) + the existing
// dispatch; the detail branch and its active-tab mapping are UNCHANGED so deep-links
// (#/edition/<n>, #/map/<slug>, #/status) still resolve and their owning tab highlights.
// LANDING -> showLanding(section) + setActiveTabForSection(section): contained tabs
// reset scroll to the top on every switch, so the old detail->back scroll-RESTORE dance
// (landingScrollY/cameFromDetail) is gone — clicking Back lands at the top of the owning tab.
function route() {
    window.currentNewsletter = null;
    var r = getRoute();
    if (r.mode === 'detail') {
        setActiveTab(r.view);
        switch (r.view) {
            case 'reader': loadEdition(r.edition); break;
            case 'unsubscribe': handleUnsubscribe(); break;
            case 'block': loadBlock(r.slug); break;
            case 'status': loadStatus(); break;
        }
    } else {
        // Contained landing: show only the active section + highlight its tab. showLanding
        // resets scroll to top; setActiveTabForSection owns the nav .active state (the
        // scroll-spy IO that previously drove it was removed — SCROLL-02).
        showLanding(r.section);
        setActiveTabForSection(r.section);
    }
}

document.addEventListener('DOMContentLoaded', function() {
    setMode(currentMode);
    // Phase 34 (LANG-04/LANG-05): setLang(currentLang) makes <html lang> + the
    // active EN/ES pill authoritative from first paint (mirrors setMode correcting
    // body.strategic); it also runs rerenderCurrentView(), which already calls
    // applyLang() to refresh the [data-i18n] chrome for the initial language.
    // IN-01: the previously-redundant trailing applyLang() was dropped — setLang's
    // rerenderCurrentView->applyLang already covers the initial chrome pass.
    setLang(currentLang);
    route();
    // R32-TABS: no scroll-spy registration — the active nav tab is set explicitly by
    // route()/showLanding() via setActiveTabForSection() (the IO was removed, SCROLL-02).
});

window.addEventListener('hashchange', route);

// Idle-poll cleanup — a SIBLING listener to the routing one above (kept separate
// per PATTERNS §"#8 Init"). Fires after route() (registration order). Stops the
// Evolution poll whenever the new hash leaves the #/map/<slug> space (e.g. to
// #/map, #/status, #/). Navigating to a DIFFERENT block keeps the '#/map/' prefix
// match, so this does NOT stop it — but the subsequent loadBlock() → startEvolutionPoll()
// defensively stops the prior handle and starts a fresh one for the new slug.
window.addEventListener('hashchange', function() {
    if (!window.location.hash.startsWith('#/map/')) {
        stopEvolutionPoll();
    }
});

// Optional (D-07): trigger an immediate refresh when the tab becomes visible so
// the operator does not wait up to 60s for the next tick after returning. The
// poll's inner visibility guard already short-circuits ticks while hidden; this
// only adds a one-shot catch-up. The 60s cadence floor is unchanged.
window.addEventListener('visibilitychange', function() {
    if (document.visibilityState === 'visible'
        && evolutionPollHandle !== null
        && window.currentBlock
        && window.location.hash.startsWith('#/map/')) {
        pollEvolution(window.currentBlock.slug);
    }
});
