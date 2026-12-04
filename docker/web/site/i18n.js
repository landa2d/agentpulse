// ─── i18n.js — static-string dictionary + t() helper (LANG-03) ────────────────
//
// Plain ES5-safe <script> (no imports/exports, no build step). Loaded BEFORE
// app.js (see index.html) so I18N + t() are defined when app.js module-level
// code and setLang() (Plan 34-02) run. A parse error here blanks the whole SPA
// (it loads before app.js), so `node --check docker/web/site/i18n.js` MUST exit 0.
//
// Shape (design spec §2): two dictionaries I18N.en / I18N.es over the SAME key
// set, plus a global t(key) that returns the active-language value and falls
// back to the English value on a missing key — it NEVER returns the raw key
// (LANG-03). The active language is read at CALL time from window.currentLang
// (declared in app.js, which loads AFTER this file) — late-bound so the
// cross-file reference resolves when t() fires, not when this file loads.
//
// Register: es values are authored in the TÚ register with es-MX conventions
// (consistent with the Phase 35 pinned prompt contract — this dictionary is the
// house Spanish-voice reference). No usted / su-as-formal-you constructions.
//
// Scope: ONLY static UI chrome. Signals HEADLINES stay English by design
// (LANG out-of-scope) — only Signals CHROME strings are keyed here.

(function () {
    'use strict';

    var I18N = {
        en: {
            // ── Nav tabs + subscribe (index.html nav :28-31, :33) ──
            tab_newsletter: 'Newsletter',
            tab_signals: 'Signals',
            tab_map: 'Agent Economy',
            tab_about: 'What is AgentPulse',
            nav_subscribe: 'SUBSCRIBE',

            // ── Mode toggle labels + subtitles (app.js MODES :11-26; index.html :65-68) ──
            mode_strategic: 'Strategic',
            mode_technical: 'Technical',
            mode_subtitle_strategic: 'Markets, strategy, implications',
            mode_subtitle_technical: 'Architecture, code, implementation',

            // ── Subscribe section (index.html :192-193, :197-201) ──
            subscribe_heading: 'Get the Intelligence Brief',
            subscribe_tagline: 'Weekly analysis delivered to your inbox, every Monday.',
            subscribe_lens_note: 'The email edition is the Strategic version. The Technical version of every edition is right here on the site.',
            // ── Language radio row (index.html #subscribe-foot .lang-preference, Plan 37-01) ──
            // Language names are conventionally NOT translated (identical in both dicts).
            subscribe_lang_en: 'English',
            subscribe_lang_es: 'Español',
            subscribe_button: 'Subscribe',
            subscribe_email_placeholder: 'you@example.com',

            // ── Subscribe JS status messages (app.js :718, :723, :739, :743, :747) ──
            subscribe_invalid_email: 'Please enter a valid email.',
            subscribe_submitting: 'Subscribing...',
            subscribe_success: "You're in! You'll receive the next edition.",
            subscribe_error: 'Something went wrong. Try again.',

            // ── Unsubscribe page copy (app.js :759, :770-782) ──
            unsubscribe_title: 'Unsubscribe',
            unsubscribe_invalid_heading: 'Invalid unsubscribe link',
            unsubscribe_invalid_body: 'No subscriber ID found.',
            unsubscribe_done_heading: 'Unsubscribed',
            unsubscribe_done_body: 'You have been removed from the AgentPulse mailing list.',
            // {home} is an interpolation slot — app.js substitutes the homepage <a> link.
            unsubscribe_resubscribe: 'You can re-subscribe anytime from the {home}.',
            unsubscribe_home_link: 'homepage',
            unsubscribe_failed_heading: 'Unsubscribe failed',
            unsubscribe_failed_body: 'Something went wrong. Please try again.',

            // ── Back-links (index.html :165, :173, :181) ──
            back_to_newsletter: '← Back to Newsletter',
            back_to_map: '← Back to the map',

            // ── Reader / article chrome (app.js renderArticle :661) ──
            edition_label: 'Edition',

            // ── Signals chrome (app.js renderSignals :582, :623, :642; headlines stay EN) ──
            signals_eyebrow: 'Tier-1 Source Links',
            signals_title: 'Signals',
            signals_subtitle: "The week's tier-1 sources, newest first",
            signals_intro: 'The Signals feed surfaces the primary sources behind each edition — the tier-1 posts the pipeline ingests, linked straight through.',
            signals_empty: 'No tier-1 signals this week.',
            signals_error: 'Signals feed is temporarily unavailable.',
            // {n} is an interpolation slot — app.js substitutes the count.
            signals_view_all: 'View all signals ({n})',

            // ── Hub / Agent Economy chrome (app.js HUB_STORYLINE :32) ──
            hub_storyline: 'Synthesis with editorial integrity. Eight blocks, seven shipped, one deferred — the agent economy as a living map.',
            hub_title: 'The Agent Economy',
            // ART-06: el h1/storyline del hub los absorbió el artículo vivo; este es el
            // encabezado del directorio de bloques que queda debajo (renderHub).
            hub_directory: 'The block directory',

            // ── Status / maturity snapshot chrome (app.js STATUS_PAGE_HEADER :35, :1324-1326) ──
            status_page_header: 'Maturity Snapshot',
            // "synthesized {date}" — {date} is the formatted date slot.
            status_synthesized: 'synthesized {date}',
            status_never_synthesized: 'never synthesized',

            // ── Tier labels (app.js TIER_LABELS :41) ──
            tier_substrate: 'SUBSTRATE',
            tier_behavior: 'BEHAVIOR',
            tier_frame: 'FRAME',

            // ── Block-page Evolution chrome (app.js :1212, :1215/:1399, :1231) ──
            evolution_heading: 'Evolution',
            // {n} is the entry-count slot.
            evolution_show_all: 'Show all ({n} or more) ↓',
            evolution_empty: 'No timeline entries yet.',

            // ── About / What is AgentPulse stub (index.html :122-145) ──
            about_eyebrow: 'Behind the Briefing',
            about_title: 'What is AgentPulse',
            about_subtitle: 'A newsletter written by a multi-agent system',
            about_p1: 'AgentPulse is a weekly intelligence briefing on the AI agent economy — its economics, governance, and trust infrastructure. Each edition is produced by eight cooperating services that ingest the week’s signals, synthesize findings, and draft the briefing.',
            about_p2: 'Specialized agents each own one job and hand work between each other through a background scheduler. Every model call is metered against a per-agent wallet, so the cost of producing an edition is itself part of what we track.',
            about_p3: 'Four of those services form the content pipeline that runs in sequence each week; the others make up the supporting layer beneath it.',
            about_pipeline_head: 'The pipeline · in order',
            about_svc_processor: 'Background scheduler — scrapes sources, runs the pipelines, and posts.',
            about_svc_analyst: 'Scores and clusters incoming signals into findings.',
            about_svc_research: "Deepens context on the week's tier-1 stories.",
            about_svc_newsletter: 'Synthesizes the dual-mode (Strategic / Technical) editions.',
            about_svc_gato: 'Telegram operator interface and coding surface.',
            about_svc_gatobrain: 'Conversational middleware that routes operator commands.',
            about_svc_proxy: 'Governs budgets and per-agent wallets across every model call.',
            about_svc_web: 'Serves the published site you are reading now.',
            about_support_head: 'The supporting layer',
            about_approval: 'Nothing publishes without human approval. Every edition is drafted by the system and shipped only after an operator signs off.',

            // ── Bottom bar (index.html :209-210) ──
            bottom_bar_text: 'Weekly conviction-driven analysis on the agent economy',
            bottom_bar_subscribe: 'Subscribe',

            // ── Fallback note (design-spec literal — D-02). Identical in both dicts
            //    because it is a Spanish literal by design ("coming soon in Spanish"). ──
            note_coming_soon_es: 'próximamente en español'
        },

        es: {
            // ── Nav tabs + subscribe ──
            tab_newsletter: 'Newsletter',
            tab_signals: 'Señales',
            tab_map: 'Economía de agentes',
            tab_about: '¿Qué es AgentPulse?',
            nav_subscribe: 'SUSCRÍBETE',

            // ── Mode toggle labels + subtitles ──
            mode_strategic: 'Estratégico',
            mode_technical: 'Técnico',
            mode_subtitle_strategic: 'Mercados, estrategia, implicaciones',
            mode_subtitle_technical: 'Arquitectura, código, implementación',

            // ── Subscribe section ──
            subscribe_heading: 'Recibe el informe de inteligencia',
            subscribe_tagline: 'Análisis semanal directo a tu correo, cada lunes.',
            subscribe_lens_note: 'Por correo llega la versión Estratégica. La versión Técnica de cada edición está aquí mismo, en el sitio.',
            // ── Language radio row (index.html #subscribe-foot .lang-preference, Plan 37-01) ──
            // Language names are conventionally NOT translated (identical in both dicts).
            subscribe_lang_en: 'English',
            subscribe_lang_es: 'Español',
            subscribe_button: 'Suscribirte',
            subscribe_email_placeholder: 'tu@ejemplo.com',

            // ── Subscribe JS status messages ──
            subscribe_invalid_email: 'Escribe un correo válido.',
            subscribe_submitting: 'Suscribiendo...',
            subscribe_success: '¡Listo! Vas a recibir la próxima edición.',
            subscribe_error: 'Algo salió mal. Inténtalo de nuevo.',

            // ── Unsubscribe page copy ──
            unsubscribe_title: 'Cancelar suscripción',
            unsubscribe_invalid_heading: 'Enlace de cancelación no válido',
            unsubscribe_invalid_body: 'No se encontró ningún ID de suscriptor.',
            unsubscribe_done_heading: 'Suscripción cancelada',
            unsubscribe_done_body: 'Te quitamos de la lista de correo de AgentPulse.',
            unsubscribe_resubscribe: 'Puedes volver a suscribirte cuando quieras desde la {home}.',
            unsubscribe_home_link: 'página principal',
            unsubscribe_failed_heading: 'No se pudo cancelar la suscripción',
            unsubscribe_failed_body: 'Algo salió mal. Inténtalo de nuevo.',

            // ── Back-links ──
            back_to_newsletter: '← Volver al newsletter',
            back_to_map: '← Volver al mapa',

            // ── Reader / article chrome ──
            edition_label: 'Edición',

            // ── Signals chrome ──
            signals_eyebrow: 'Enlaces a fuentes de nivel 1',
            signals_title: 'Señales',
            signals_subtitle: 'Las fuentes de nivel 1 de la semana, de lo más reciente',
            signals_intro: 'El feed de Señales muestra las fuentes primarias detrás de cada edición — las publicaciones de nivel 1 que ingiere el pipeline, enlazadas directo.',
            signals_empty: 'No hay señales de nivel 1 esta semana.',
            signals_error: 'El feed de Señales no está disponible por ahora.',
            signals_view_all: 'Ver todas las señales ({n})',

            // ── Hub / Agent Economy chrome ──
            hub_storyline: 'Síntesis con integridad editorial. Ocho bloques, siete publicados, uno pendiente — la economía de agentes como un mapa vivo.',
            hub_title: 'La economía de agentes',
            hub_directory: 'El directorio de bloques',

            // ── Status / maturity snapshot chrome ──
            status_page_header: 'Panorama de madurez',
            status_synthesized: 'sintetizado {date}',
            status_never_synthesized: 'nunca sintetizado',

            // ── Tier labels ──
            tier_substrate: 'SUSTRATO',
            tier_behavior: 'COMPORTAMIENTO',
            tier_frame: 'MARCO',

            // ── Block-page Evolution chrome ──
            evolution_heading: 'Evolución',
            evolution_show_all: 'Ver todo ({n} o más) ↓',
            evolution_empty: 'Aún no hay entradas de línea de tiempo.',

            // ── About / What is AgentPulse stub ──
            about_eyebrow: 'Detrás del informe',
            about_title: '¿Qué es AgentPulse?',
            about_subtitle: 'Un newsletter escrito por un sistema multiagente',
            about_p1: 'AgentPulse es un informe de inteligencia semanal sobre la economía de agentes de IA — su economía, gobernanza e infraestructura de confianza. Cada edición la producen ocho servicios que cooperan: ingieren las señales de la semana, sintetizan los hallazgos y redactan el informe.',
            about_p2: 'Cada agente especializado se encarga de una sola tarea y se pasa el trabajo entre sí mediante un planificador en segundo plano. Cada llamada a un modelo se mide contra la cartera de su agente, así que el costo de producir una edición forma parte de lo que rastreamos.',
            about_p3: 'Cuatro de esos servicios forman el pipeline de contenido que corre en secuencia cada semana; los demás son la capa de apoyo que lo sostiene.',
            about_pipeline_head: 'El pipeline · en orden',
            about_svc_processor: 'Planificador de fondo — rastrea fuentes, corre los pipelines y publica.',
            about_svc_analyst: 'Puntúa y agrupa las señales entrantes en hallazgos.',
            about_svc_research: 'Profundiza el contexto de las historias tier-1 de la semana.',
            about_svc_newsletter: 'Sintetiza las ediciones de doble modo (Estratégico / Técnico).',
            about_svc_gato: 'Interfaz de operador por Telegram y superficie de código.',
            about_svc_gatobrain: 'Middleware conversacional que enruta los comandos del operador.',
            about_svc_proxy: 'Gobierna presupuestos y carteras por agente en cada llamada a modelo.',
            about_svc_web: 'Sirve el sitio publicado que estás leyendo ahora.',
            about_support_head: 'La capa de apoyo',
            about_approval: 'Nada se publica sin aprobación humana. El sistema redacta cada edición y solo se envía después de que un operador da el visto bueno.',

            // ── Bottom bar ──
            bottom_bar_text: 'Análisis semanal con convicción sobre la economía de agentes',
            bottom_bar_subscribe: 'Suscribirte',

            // ── Fallback note (Spanish literal — identical in both dicts) ──
            note_coming_soon_es: 'próximamente en español'
        }
    };

    // t(key) — active-language lookup with English fallback. NEVER returns the
    // raw key (LANG-03): missing in the active dict -> English value; missing in
    // both -> empty string. window.currentLang is read at CALL time (late-bound;
    // app.js owns the variable and loads after this file).
    function t(key) {
        var lang = (typeof window !== 'undefined' && window.currentLang) ? window.currentLang : 'en';
        var active = I18N[lang];
        if (active && Object.prototype.hasOwnProperty.call(active, key)) {
            return active[key];
        }
        if (Object.prototype.hasOwnProperty.call(I18N.en, key)) {
            return I18N.en[key];
        }
        // Absent from both dicts — return empty string, never the raw key.
        return '';
    }

    // Expose as globals for the raw-served SPA (no module system).
    if (typeof window !== 'undefined') {
        window.I18N = I18N;
        window.t = t;
    }
    // Also attach to globalThis so `node -e` / `node --check` verification and
    // any non-window host can reach them (the acceptance-criteria probe runs
    // under node with a shimmed global.window).
    if (typeof globalThis !== 'undefined') {
        globalThis.I18N = I18N;
        globalThis.t = t;
    }
})();
