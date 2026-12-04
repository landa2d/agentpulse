-- Migration 051: Indicators layer — series, values, graduation rules + anon read surface.
-- Phase 38 indicators-layer / Plan 38-01. Design: docs/indicators-layer-plan.md (§3 decisions).
--
-- PRECONDITION (dictaminada 2026-09-13): zero dependency on migration 043 (043 touches
-- only economy_map.blocks; this file lives entirely in public and its only external FKs
-- are documents(id) and predictions(id), both present since 001/004 + document-ingest).
-- The 042→044 live-ledger gap remains a separate advisory (P3) — 043's effects ARE live.
--
-- What this migration owns, in this exact order:
--   (1) indicator_series        — the catalog. One row per series AND per methodology
--                                 version (§3.5: a series break is a NEW row linked via
--                                 superseded_by_id, never a silent splice).
--   (2) indicator_values        — append-only, no exceptions (§3.1). REVOKE + trigger:
--                                 corrections are new rows linking corrects_value_id.
--   (3) prediction_graduation_rules — machine-checkable graduation (§3.10: min_evidence
--                                 must be REACHABLE by the chosen series — enforced by a
--                                 fail-loud BEFORE INSERT trigger, never a silent dead rule).
--   (4) v_indicator_latest      — internal latest-per-series + stale flag. NOT anon.
--   (5) indicators_public       — THE anon surface (§3.8), migration-044 pattern verbatim:
--                                 security-DEFINER view (Postgres default — do NOT add
--                                 invoker rights: base tables have RLS + no anon policy,
--                                 an invoker view would return zero rows forever), explicit
--                                 column whitelist, GRANT SELECT TO anon. Exposes evidence,
--                                 stale and measured_directly (§3.11: u must read as
--                                 "nobody measures this", never as "not updated").
--   (6) RLS + grants            — RLS enabled on all 3 base tables with NO anon policy;
--                                 the view is the only public path. Explicit REVOKEs on
--                                 the internal view (Supabase default privileges would
--                                 otherwise auto-grant anon SELECT on new public objects).
--   (7) Seed                    — catalog (9 series, plan §4) AND real values with real
--                                 as_of/evidence/range_type (plan §4 "Siembra"): the u
--                                 seed is ~21 months old BY DESIGN so the freshness
--                                 circuit fires on day one (success criterion 5).
--                                 CoreWeave Q2'25 value: NOT in-repo — series seeded,
--                                 value pending operator /ind-add (never invented).
--
-- as_of convention (§3.2): LAST DAY of the measured period. H1 2026 → 2026-06-30;
-- fin-2025 → 2025-12-31; preprint window may-2024–abr-2025 → 2025-04-30.
--
-- Idempotency: CREATE TABLE IF NOT EXISTS / CREATE OR REPLACE / DROP TRIGGER IF EXISTS /
-- ON CONFLICT DO NOTHING on every seed. Safe to replay end to end.

-- ─── (1) indicator_series — the catalog ────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.indicator_series (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    family_key            TEXT NOT NULL,
    methodology_version   INT  NOT NULL DEFAULT 1,
    superseded_by_id      UUID REFERENCES public.indicator_series(id),
    name                  TEXT NOT NULL,
    unit                  TEXT NOT NULL,
    layer                 TEXT NOT NULL CHECK (layer IN ('fisica','capa0','demanda')),
    block_slug            TEXT,             -- loose link to economy_map.blocks.slug (validated at ingest, no cross-schema FK by convention)
    expected_cadence_days INT  NOT NULL CHECK (expected_cadence_days > 0),
    methodology           TEXT NOT NULL,    -- what it measures and what it does NOT ("mide arrendamiento, NO carga eléctrica" lives here)
    measured_directly     BOOLEAN NOT NULL DEFAULT TRUE,   -- §3.11: FALSE = deliberate absence (u), exposed publicly
    is_public             BOOLEAN NOT NULL DEFAULT FALSE,  -- curation gate into indicators_public (rastrear ≠ publicar)
    source_default        TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (family_key, methodology_version)
);

-- ─── (2) indicator_values — append-only, no exceptions ────────────────────────

CREATE TABLE IF NOT EXISTS public.indicator_values (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    series_id          UUID NOT NULL REFERENCES public.indicator_series(id),
    as_of              DATE NOT NULL,                       -- what period the datum MEASURES (§3.2)
    fetched_at         TIMESTAMPTZ NOT NULL DEFAULT now(),  -- when it was OBTAINED — never one field doing both
    value              NUMERIC NOT NULL,
    value_low          NUMERIC,
    value_high         NUMERIC,
    range_type         TEXT CHECK (range_type IN ('escenarios','fuentes_discrepantes','intervalo','proyecciones')),
    evidence           TEXT NOT NULL CHECK (evidence IN ('medido','derivado','declarado')),
    source             TEXT NOT NULL,
    source_url         TEXT,
    source_document_id UUID REFERENCES public.documents(id),          -- manual-entry provenance (PDF w/ sha256)
    ingest_method      TEXT NOT NULL CHECK (ingest_method IN ('auto','manual')),
    entered_by         TEXT NOT NULL,
    corrects_value_id  UUID REFERENCES public.indicator_values(id),   -- §3.1: explicit correction, never overwrite
    note               TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- §3.9: a band without declared semantics is not comparable — all-or-nothing.
    CONSTRAINT indicator_values_band_semantics CHECK (
        (value_low IS NULL AND value_high IS NULL AND range_type IS NULL)
        OR (value_low IS NOT NULL AND value_high IS NOT NULL AND range_type IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_indicator_values_series_asof
    ON public.indicator_values (series_id, as_of DESC, fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_indicator_values_corrects
    ON public.indicator_values (corrects_value_id) WHERE corrects_value_id IS NOT NULL;

-- Append-only enforcement, belt and braces (§3.1). The trigger blocks EVERYONE including
-- service_role (grants don't reach BEFORE triggers); relaxing it ever requires a conscious
-- migration, not a privileged connection. Same idiom as 033 §8 / 038's guard triggers.
CREATE OR REPLACE FUNCTION public.indicator_values_immutable()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    RAISE EXCEPTION 'indicator_values is append-only (design §3.1): % blocked. Corrections INSERT a new row with corrects_value_id.', TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS trg_indicator_values_immutable ON public.indicator_values;
CREATE TRIGGER trg_indicator_values_immutable
    BEFORE UPDATE OR DELETE ON public.indicator_values
    FOR EACH ROW EXECUTE FUNCTION public.indicator_values_immutable();

REVOKE UPDATE, DELETE ON public.indicator_values FROM anon, authenticated;

-- ─── (3) prediction_graduation_rules ───────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.prediction_graduation_rules (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_id      UUID NOT NULL REFERENCES public.predictions(id),
    series_id          UUID NOT NULL REFERENCES public.indicator_series(id),
    comparator         TEXT NOT NULL CHECK (comparator IN ('>=','<=','crosses_above','crosses_below')),
    threshold          NUMERIC NOT NULL,
    deadline           DATE NOT NULL,
    min_evidence       TEXT NOT NULL DEFAULT 'medido' CHECK (min_evidence IN ('medido','derivado','declarado')),
    proposed_verdict   TEXT CHECK (proposed_verdict IN ('confirmed','refuted','expired')),
    proposed_at        TIMESTAMPTZ,
    proposing_value_id UUID REFERENCES public.indicator_values(id),   -- the exact row that triggers — the defensible citation (§3.1)
    approved_at        TIMESTAMPTZ,                                   -- graduation NEVER touches predictions.status without this (§3.7 gate)
    approved_by        TEXT,
    created_by         TEXT NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- a proposal must cite the value that fired it
    CONSTRAINT graduation_proposal_cites CHECK (proposed_verdict IS NULL OR proposing_value_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS idx_graduation_rules_open
    ON public.prediction_graduation_rules (series_id) WHERE approved_at IS NULL;

-- §3.10: min_evidence must be REACHABLE by the chosen series, checked at rule creation,
-- fail-LOUD. Compared against the best evidence level that series has ever produced —
-- a series with zero values fails too (nothing produced yet ≠ silently-dead rule; add
-- the first value, then the rule). Lowering the bar is a manual, knowing act.
CREATE OR REPLACE FUNCTION public.evidence_rank(ev TEXT)
RETURNS INT
LANGUAGE sql IMMUTABLE
SET search_path = public
AS $$ SELECT CASE ev WHEN 'medido' THEN 3 WHEN 'derivado' THEN 2 WHEN 'declarado' THEN 1 ELSE 0 END $$;

CREATE OR REPLACE FUNCTION public.check_min_evidence_reachable()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    best_rank INT;
    best_label TEXT;
    fam TEXT;
BEGIN
    SELECT COALESCE(MAX(public.evidence_rank(v.evidence)), 0)
      INTO best_rank
      FROM public.indicator_values v
     WHERE v.series_id = NEW.series_id;

    SELECT s.family_key INTO fam FROM public.indicator_series s WHERE s.id = NEW.series_id;

    IF public.evidence_rank(NEW.min_evidence) > best_rank THEN
        best_label := CASE best_rank WHEN 3 THEN 'medido' WHEN 2 THEN 'derivado' WHEN 1 THEN 'declarado' ELSE 'NINGUNO (serie sin valores)' END;
        RAISE EXCEPTION
            'min_evidence=% is unreachable for series % — best evidence ever produced: %. Lower the bar knowingly or pick another series (design §3.10).',
            NEW.min_evidence, COALESCE(fam, NEW.series_id::text), best_label;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_graduation_min_evidence ON public.prediction_graduation_rules;
CREATE TRIGGER trg_graduation_min_evidence
    BEFORE INSERT ON public.prediction_graduation_rules
    FOR EACH ROW EXECUTE FUNCTION public.check_min_evidence_reachable();

-- ─── (4) v_indicator_latest — internal, NOT anon ───────────────────────────────
-- Latest un-corrected value per series (corrected rows excluded via corrects_value_id,
-- §3.1) + the stale flag (§3.4): as_of older than the series' declared cadence.

CREATE OR REPLACE VIEW public.v_indicator_latest AS
SELECT DISTINCT ON (v.series_id)
       v.series_id,
       v.id AS value_id,
       v.as_of,
       v.fetched_at,
       v.value, v.value_low, v.value_high, v.range_type,
       v.evidence, v.source, v.source_url, v.note,
       (CURRENT_DATE - v.as_of) > s.expected_cadence_days AS stale,
       (CURRENT_DATE - v.as_of)                            AS age_days
FROM public.indicator_values v
JOIN public.indicator_series s ON s.id = v.series_id
WHERE NOT EXISTS (SELECT 1 FROM public.indicator_values c WHERE c.corrects_value_id = v.id)
ORDER BY v.series_id, v.as_of DESC, v.fetched_at DESC;

-- Supabase default privileges auto-grant anon/authenticated on new public objects —
-- revoke explicitly: this view is service-side only.
REVOKE ALL ON public.v_indicator_latest FROM anon, authenticated;

-- ─── (5) indicators_public — THE anon surface (patrón 044) ─────────────────────
-- security-DEFINER (Postgres default, deliberately NOT invoker — see header) over
-- RLS-locked base tables. Column whitelist IS the exposure boundary. Only is_public
-- series; only series that HAVE data (the catalog itself is not the product).

CREATE OR REPLACE VIEW public.indicators_public AS
SELECT s.family_key,
       s.methodology_version,
       s.name,
       s.unit,
       s.layer,
       s.block_slug,
       s.measured_directly,        -- §3.11: FALSE = "nadie lo mide", not "sin actualizar"
       l.value, l.value_low, l.value_high, l.range_type,
       l.as_of,
       l.evidence,                 -- §3.3: derivado/declarado served as such, always
       l.stale,                    -- §3.4: an old value that looks alive is worse than none
       l.source
FROM public.indicator_series s
JOIN public.v_indicator_latest l ON l.series_id = s.id
WHERE s.is_public = TRUE
  AND s.superseded_by_id IS NULL   -- only the current methodology version of each family
ORDER BY s.layer, s.family_key;

GRANT SELECT ON public.indicators_public TO anon;

-- ─── (6) RLS — base tables invisible to anon; the view is the only public path ─

ALTER TABLE public.indicator_series           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.indicator_values           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prediction_graduation_rules ENABLE ROW LEVEL SECURITY;
-- No anon/authenticated policies ON PURPOSE (044 pattern): RLS-enabled + zero policies
-- = zero rows for anon even where legacy default-privilege grants exist. service_role
-- bypasses RLS for the processor/gato writers.

-- ─── (7) Seed — catalog AND real values (plan §4) ──────────────────────────────
-- entered_by 'seed:migration_051'; as_of per the last-day-of-period convention (§3.2).
-- ON CONFLICT DO NOTHING throughout: a replay never duplicates and never clobbers.

INSERT INTO public.indicator_series
    (family_key, name, unit, layer, expected_cadence_days, methodology, measured_directly, is_public, source_default)
VALUES
    ('u_it_load_ratio',
     'Carga TI real ÷ capacidad energizada (u)',
     'ratio', 'fisica', 180,
     'Fracción de la capacidad energizada de datacenter EE.UU. con carga TI real. NO EXISTE MEDICIÓN PÚBLICA DIRECTA — la serie rastrea proxies (preprints, LBNL, disclosures) y siempre entra como derivado/declarado; esa ausencia es tesis editorial, no hueco. Cadencia declarada 180 días por expectativa de seguimiento semestral de proxies (elección documentada, la fuente es irregular).',
     FALSE, TRUE,
     'Guidi et al. arXiv:2606.05420; LBNL'),
    ('vacancy_primary_markets',
     'Vacancy mercados primarios de datacenter EE.UU.',
     'fraction', 'fisica', 120,
     'Vacancy de colocation/hyperscale en mercados primarios EE.UU. Mide ARRENDAMIENTO, NO carga eléctrica — no confundir con u. Cadencia trimestral + margen de publicación (~30 días).',
     TRUE, TRUE,
     'CBRE North America Data Center Trends; JLL; Cushman & Wakefield'),
    ('mw_energizados_us',
     'Base energizada de datacenter EE. UU.',
     'MW', 'fisica', 400,
     'MW energizados totales EE.UU. Base FERC citada vía análisis secundarios — normalmente derivado. Cadencia anual + margen.',
     TRUE, TRUE,
     'FERC; Goldman Sachs Research; SemiAnalysis'),
    ('mw_construction_preleased',
     'MW bajo construcción y % preleased',
     'MW', 'fisica', 210,
     'Pipeline bajo construcción en mercados primarios y fracción preleased. Semestral (CBRE H1/H2).',
     TRUE, FALSE,
     'CBRE'),
    ('interconnection_queue_gw',
     'Colas de interconexión de gran carga',
     'GW', 'fisica', 120,
     'GW en cola de interconexión de gran carga (ERCOT large load queue; Dominion). Formatos rompibles; entrada manual hasta fase 39.',
     TRUE, FALSE,
     'ERCOT; Dominion'),
    ('dlr_signing_to_commencement_lag',
     'Desfase firma→inicio de contrato (Digital Realty)',
     'months', 'fisica', 120,
     'Meses entre firma de lease e inicio de facturación reportados por Digital Realty en earnings. Declarado por parte interesada, por definición. Trimestral + margen.',
     TRUE, TRUE,
     'Digital Realty earnings'),
    ('neocloud_active_vs_contracted',
     'Activo frente a contratado en neoclouds',
     'ratio', 'fisica', 120,
     'Capacidad activa ÷ contratada en CoreWeave y comparables, desde 10-Q/supplementals. Declarado. Trimestral + margen.',
     TRUE, FALSE,
     'CoreWeave 10-Q y comparables'),
    ('api_price_per_mtok_flagship',
     'Precio por millón de tokens — tier flagship',
     'USD/Mtok', 'capa0', 14,
     'Precio público de API del tier flagship por proveedor mayor. Alerta temprana de toda la capa física: cuando deja de caer, el margen físico se agotó. Ingesta semi-auto (hash-diff + confirmación) prevista en fase 39; hasta entonces manual semanal.',
     TRUE, FALSE,
     'Páginas públicas de pricing (OpenAI, Anthropic, DeepSeek, Google)'),
    ('verification_production_ratio',
     'Ratio verificación ÷ producción del pipeline',
     'ratio', 'capa0', 45,
     'Tokens de verificación ÷ tokens de producción, mensual, del pipeline propio (llm_call_log clasificado vía task_bucket_map; ver docs/analisis-ratio-verificacion-produccion.md). Se alimenta del job mensual (38-03) sobre v_verification_tax_monthly.',
     TRUE, TRUE,
     'Pipeline propio (llm_call_log)')
ON CONFLICT (family_key, methodology_version) DO NOTHING;

-- Values. u enters ~21 months old BY DESIGN → stale=true on day one (criterion 5:
-- the inaugural freshness digest must NOT be empty). CoreWeave Q2''25: series above,
-- value pending operator (figure not in-repo; never invented).

INSERT INTO public.indicator_values
    (series_id, as_of, value, value_low, value_high, range_type, evidence, source, ingest_method, entered_by, note)
SELECT s.id, x.as_of::date, x.value, x.value_low, x.value_high, x.range_type, x.evidence, x.source, 'manual', 'seed:migration_051', x.note
FROM (VALUES
    ('u_it_load_ratio', '2025-04-30', 0.58::numeric, 0.48::numeric, 0.70::numeric, 'escenarios',
     'derivado',
     'Guidi et al. arXiv:2606.05420 (ventana may-2024–abr-2025); LBNL 2024 usa u≈0.50 como hipótesis de planificación',
     'NO MEDIDO DIRECTAMENTE. Borrador previo del preprint usaba central 0.663 → cruza el umbral al otro lado; el número más frágil del modelo. as_of = fin de la ventana medida.'),
    ('vacancy_primary_markets', '2026-06-30', 0.014::numeric, 0.010::numeric, 0.014::numeric, 'fuentes_discrepantes',
     'medido',
     'CBRE North America Data Center Trends H1 2026 (vacancy 1.4%); JLL Data Center Report H1 2026 (ocupación 99% → vacancy implícita 1.0%)',
     'value = titular CBRE; banda = discrepancia CBRE/JLL. as_of = último día de H1 2026.'),
    ('mw_energizados_us', '2025-12-31', 50000::numeric, NULL::numeric, NULL::numeric, NULL,
     'derivado',
     'Base ~50 GW FERC citada en Goldman Sachs Research (13.6 GW adds 2026 sobre esa base); SemiAnalysis 20 GW energizados 2026',
     'Base energizada aproximada fin-2025; los adds 2026 discrepantes (13.6 vs 20 GW) alimentan g, no esta serie.'),
    ('dlr_signing_to_commencement_lag', '2026-03-31', 19::numeric, NULL::numeric, NULL::numeric, NULL,
     'declarado',
     'Digital Realty Q1 2026 earnings',
     'as_of = fin de Q1 2026.'),
    ('dlr_signing_to_commencement_lag', '2026-06-30', 9::numeric, NULL::numeric, NULL::numeric, NULL,
     'declarado',
     'Digital Realty Q2 2026 earnings',
     'as_of = fin de Q2 2026. Caída 19→9 meses en dos trimestres — la serie arranca con histórico y con la dispersión visible.')
) AS x(family_key, as_of, value, value_low, value_high, range_type, evidence, source, note)
JOIN public.indicator_series s
  ON s.family_key = x.family_key AND s.methodology_version = 1
WHERE NOT EXISTS (
    SELECT 1 FROM public.indicator_values v
    WHERE v.series_id = s.id AND v.as_of = x.as_of::date AND v.entered_by = 'seed:migration_051'
);
