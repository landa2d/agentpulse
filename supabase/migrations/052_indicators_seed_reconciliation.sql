-- Migration 052: reconcile the 051 seed with the seed-of-record file
-- docs/indicators-seed-values.md (sources of record: docs/investigacion-capa-fisica-eeuu-sep2026.md
-- + docs/analisis-ratio-verificacion-produccion.md). Phase 38 / Plan 38-01 closeout.
--
-- Why this exists: 051 was applied before the seed file landed in-repo; its seed diverges
-- from the record in series DESIGN (not just values). Rules honored here:
--   - If a value is not in the seed file, it is not seeded (file §intro).
--   - Closed periods only (§3.2 plan): the Sep-2026 partial ratio row is NOT seeded.
--   - Append-only stands: the 051 rows are never updated/deleted. The wrong-unit FERC row
--     is superseded via corrects_value_id (first real use of the correction mechanism);
--     the combined vacancy row becomes unreachable by retiring its series from the public
--     surface (is_public=false + methodology note) — the row stays in the base table.
--   - Catalog rows (indicator_series) ARE mutable: family_key renames are safe today
--     because nothing consumes the keys yet (no frontend wiring, no commands, no jobs).
--     After 38-02/38-03 ship, renames require a series break instead.
--   - NET-NEW OBJECT beyond the approved three tables: indicator_player_facts (seed file
--     §4 mandates a destination that did not exist). Append-only, RLS, no anon policy;
--     public exposure is a 38-03 decision. Flagged for operator approval with this file.
--
-- Idempotent: UPDATE-by-old-key renames no-op on replay; all INSERTs are NOT EXISTS-guarded.

-- ─── (1) Catalog renames + corrections to match the seed file ──────────────────

-- u: name per record; methodology upgraded to the mandatory §3 note (graduation warning).
UPDATE public.indicator_series SET
    family_key = 'u_coef_utilizacion_fisica',
    methodology = 'Fracción de la capacidad energizada de datacenter EE.UU. con carga TI real. NO EXISTE MEDICIÓN PÚBLICA DIRECTA: el valor proviene de escenarios físicamente motivados de un preprint, no de una medición. Conflicto de versiones conocido: el borrador previo del mismo paper usaba 0.663 central → 1/u = 1.51, que cae al otro lado del umbral de 1.67. Esta serie no debe usarse para graduar ninguna predicción sin bajar min_evidence a mano y a sabiendas. Su ausencia es material publicable, no un campo pendiente. Cadencia 180 días por expectativa de seguimiento semestral de proxies.'
WHERE family_key = 'u_it_load_ratio';

-- DLR: key/unit/cadence per record; block link = clave de restricción del modelo
-- (sitio_energizado_fisico en model-params.json), el consumidor real de la calculadora.
UPDATE public.indicator_series SET
    family_key = 'dlr_lag_firma_inicio',
    unit = 'meses',
    expected_cadence_days = 90,
    block_slug = 'sitio_energizado_fisico',
    methodology = 'Desfase medio entre firma de contrato e inicio contractual reportado por Digital Realty en resultados. Es la prueba de que «arrendado» no significa «con carga». Declarado porque lo afirma la propia compañía, sin verificación independiente.'
WHERE family_key = 'dlr_signing_to_commencement_lag';

-- FERC: key/unit/evidence per record. Unit becomes GW → the 051 row (50000, escala MW,
-- derivado) queda mal a la nueva escala: fila de corrección más abajo en (4).
UPDATE public.indicator_series SET
    family_key = 'ferc_mw_energizados_us',
    name = 'Base energizada de datacenter EE. UU. (FERC IT load in service)',
    unit = 'GW',
    methodology = 'GW de IT load in service EE.UU. según FERC. Medido por el regulador. Cadencia anual + margen.'
WHERE family_key = 'mw_energizados_us';

-- CBRE bajo construcción: key per record.
UPDATE public.indicator_series SET
    family_key = 'cbre_bajo_construccion',
    name = 'MW bajo construcción en mercados primarios (CBRE)',
    unit = 'MW',
    is_public = TRUE,
    methodology = 'MW bajo construcción en mercados primarios EE.UU. según CBRE, con fracción preleased. Semestral (H1/H2).'
WHERE family_key = 'mw_construction_preleased';

-- CoreWeave: nombre de empresa A PROPÓSITO (seed file §3) — N=1 y autodeclarada; si algún
-- día se quiere una serie de arquetipo se construye agregando compañías con su propia
-- metodología, NUNCA renombrando esta.
UPDATE public.indicator_series SET
    family_key = 'coreweave_activo_vs_contratado',
    name = 'CoreWeave: capacidad activa frente a contratada',
    unit = '%',
    is_public = TRUE,
    methodology = 'Capacidad activa ÷ contratada declarada por CoreWeave en earnings. Nombrada por la compañía a propósito: es N=1 y autodeclarada, no una medida de utilización del sector. Si algún día se quiere una serie de arquetipo, se construye agregando varias compañías con su propia metodología, nunca renombrando esta. Trimestral + margen.'
WHERE family_key = 'neocloud_active_vs_contracted';

-- Ratio verificación: key/cadence per record + notas obligatorias §3. La serie NO se
-- alimenta automáticamente todavía (v_verification_tax_monthly y task_bucket_map son
-- 38-03 con autorización expresa, plan §6): sus valores históricos entran abajo a mano
-- desde el archivo.
UPDATE public.indicator_series SET
    family_key = 'verificacion_produccion_mensual',
    expected_cadence_days = 31,
    methodology = 'Tokens de verificación ÷ tokens de producción, mensual, del pipeline propio (llm_call_log clasificado; ver docs/analisis-ratio-verificacion-produccion.md). EXCLUYE la ventana 25-feb → 15-mar-2026 (prediction_assessment sin gobernanza: 248k llamadas, ~224M tokens; incluirla daría 3.73, dominado por un incidente — el incidente se documenta, no entra en la serie). El 99,4% del cubo de verificación es prediction_assessment; el camino puramente editorial da ≈0.018. LA SERIE MIDE VIGILANCIA DE CLAIMS PUBLICADOS, NO CONTROL DE CALIDAD PREVIO. Automática desde 38-03.'
WHERE family_key = 'verification_production_ratio';

-- Vacancy combinada (051): RETIRADA. El diseño de record es una fuente = una serie
-- (cbre_vacancy_primary + jll_ocupacion_primary). Su fila de valor permanece en la base
-- por append-only; retirada del catálogo público, motivo registrado.
UPDATE public.indicator_series SET
    is_public = FALSE,
    methodology = methodology || ' — RETIRADA 2026-09-13: diseño combinado CBRE+JLL sustituido por cbre_vacancy_primary y jll_ocupacion_primary (una fuente = una serie, docs/indicators-seed-values.md §2). El valor sembrado en 051 permanece en la tabla base por append-only y no es citable públicamente.'
WHERE family_key = 'vacancy_primary_markets';

-- ─── (2) Series nuevas del archivo de record ───────────────────────────────────

INSERT INTO public.indicator_series
    (family_key, name, unit, layer, expected_cadence_days, methodology, measured_directly, is_public, source_default)
VALUES
    ('cbre_vacancy_primary',
     'Vacancy mercados primarios (CBRE)', '%', 'fisica', 210,
     'Vacancy de mercados primarios EE.UU. según CBRE. Mide ESPACIO ARRENDADO FRENTE A NO ARRENDADO, NO utilización eléctrica — la confusión más cara de toda la capa física: una vacancy del 1,4% convive con un 42% de capacidad energizada que no entrega carga. Semestral (H1/H2) + margen.',
     TRUE, TRUE, 'CBRE North America Data Center Trends'),
    ('jll_ocupacion_primary',
     'Ocupación mercados primarios (JLL)', '%', 'fisica', 210,
     'Ocupación de mercados primarios EE.UU. según JLL. Mide ESPACIO ARRENDADO FRENTE A NO ARRENDADO, NO utilización eléctrica — no confundir con u. Semestral + margen.',
     TRUE, TRUE, 'JLL Data Center Report'),
    ('cbre_mw_disponibles',
     'MW disponibles en mercados primarios (CBRE)', 'MW', 'fisica', 210,
     'MW disponibles (no arrendados) en mercados primarios EE.UU. según CBRE. H1 2026: ≈6 meses de demanda al ritmo de absorción. Semestral + margen.',
     TRUE, TRUE, 'CBRE North America Data Center Trends'),
    ('cushman_mw_operacional_americas',
     'Capacidad operacional Américas (Cushman & Wakefield)', 'GW', 'fisica', 400,
     'GW operacionales en Américas según Cushman & Wakefield, Global Data Center Market Comparison. Anual + margen. Perímetro Américas — no mezclar con la base FERC (EE.UU.).',
     TRUE, TRUE, 'Cushman & Wakefield Global Data Center Market Comparison'),
    ('goldman_adiciones_energizadas',
     'Adiciones energizadas anuales EE. UU. (Goldman/Aterio)', 'GW', 'fisica', 400,
     'GW energizados añadidos por año EE.UU. según Goldman Sachs Research (datos Aterio). Derivado: agregación de analista sobre datos de terceros. Retrospectivo — las proyecciones forward de la misma fuente NO entran en esta serie (docs/indicators-seed-values.md §5).',
     TRUE, TRUE, 'Goldman Sachs Research (datos Aterio)'),
    ('synergy_hyperscaler_owned_growth',
     'Crecimiento capacidad hyperscaler-owned (Synergy)', '×/año', 'fisica', 365,
     'Multiplicador anual de capacidad hyperscaler-owned según Synergy Research Group («dobla en 2 años» → ×1.41/año). Declarado: cifra de firma de research sin metodología pública detallada. Cadencia anual, declaración puntual.',
     TRUE, TRUE, 'Synergy Research Group')
ON CONFLICT (family_key, methodology_version) DO NOTHING;

-- ─── (3) NET-NEW: hechos de player sin valor numérico (seed file §4) ───────────
-- No son series. Destino que el schema aprobado no tenía — objeto añadido con esta
-- migración, señalado para aprobación. Append-only como los valores; RLS sin policy
-- anon (la exposición pública se decide en 38-03 junto al frontend).

CREATE TABLE IF NOT EXISTS public.indicator_player_facts (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    player     TEXT NOT NULL,
    arquetipo  TEXT NOT NULL,
    claim      TEXT NOT NULL,
    as_of      DATE NOT NULL,
    evidence   TEXT NOT NULL CHECK (evidence IN ('medido','derivado','declarado')),
    source     TEXT NOT NULL,
    entered_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_player_facts_immutable ON public.indicator_player_facts;
CREATE TRIGGER trg_player_facts_immutable
    BEFORE UPDATE OR DELETE ON public.indicator_player_facts
    FOR EACH ROW EXECUTE FUNCTION public.indicator_values_immutable();

ALTER TABLE public.indicator_player_facts ENABLE ROW LEVEL SECURITY;
REVOKE UPDATE, DELETE ON public.indicator_player_facts FROM anon, authenticated;

INSERT INTO public.indicator_player_facts (player, arquetipo, claim, as_of, evidence, source, entered_by)
SELECT * FROM (VALUES
    ('Microsoft', 'Hyperscalers',
     'El cuello declarado no son chips sino «warm shells» donde enchufarlos',
     '2025-11-30'::date, 'declarado', 'Satya Nadella, BG2 Pod', 'seed:migration_052'),
    ('CoreWeave', 'Neoclouds',
     'Contrata capacidad muy por delante de lo que activa',
     '2025-06-30'::date, 'declarado', 'CoreWeave Q2 2025 earnings call', 'seed:migration_052'),
    ('Digital Realty', 'REITs de datacenter',
     'Espacio arrendado permanece sin carga entre 9 y 19 meses',
     '2026-06-30'::date, 'declarado', 'Digital Realty, resultados Q1/Q2 2026', 'seed:migration_052')
) AS f(player, arquetipo, claim, as_of, evidence, source, entered_by)
WHERE NOT EXISTS (
    SELECT 1 FROM public.indicator_player_facts p
    WHERE p.player = f.player AND p.as_of = f.as_of AND p.claim = f.claim
);

-- ─── (4) Valores del archivo de record ─────────────────────────────────────────
-- Solo periodos CERRADOS: la fila sep-2026 del ratio (mes parcial a día 12) NO se
-- siembra — entra al cierre del mes. Todo entered_by 'seed:migration_052'.

INSERT INTO public.indicator_values
    (series_id, as_of, value, value_low, value_high, range_type, evidence, source, ingest_method, entered_by, note, corrects_value_id)
SELECT s.id, x.as_of::date, x.value, x.value_low, x.value_high, x.range_type, x.evidence, x.source, 'manual', 'seed:migration_052', x.note,
       CASE WHEN x.corrects_051_ferc THEN (
            SELECT v.id FROM public.indicator_values v
            WHERE v.series_id = s.id AND v.entered_by = 'seed:migration_051' AND v.as_of = '2025-12-31'
       ) END
FROM (VALUES
    -- Corrección de la fila FERC de 051 (50000 a escala MW, derivado) → 50 GW, medido.
    ('ferc_mw_energizados_us', '2025-12-31', 50::numeric, NULL::numeric, NULL::numeric, NULL::text,
     'medido', 'FERC, IT load in service',
     'Corrige la fila seed:migration_051 (misma medición, escala MW y evidencia derivado erróneas frente al archivo de record).', TRUE),
    ('cbre_vacancy_primary', '2026-06-30', 1.4, NULL, NULL, NULL,
     'medido', 'CBRE, North America Data Center Trends H1 2026', NULL, FALSE),
    ('jll_ocupacion_primary', '2026-06-30', 99, NULL, NULL, NULL,
     'medido', 'JLL, Data Center Report H1 2026', NULL, FALSE),
    ('cbre_mw_disponibles', '2026-06-30', 1500, NULL, NULL, NULL,
     'medido', 'CBRE H1 2026', '≈6 meses de demanda al ritmo de absorción.', FALSE),
    ('cbre_bajo_construccion', '2026-06-30', 7481, NULL, NULL, NULL,
     'medido', 'CBRE H1 2026', '80,4% preleased sobre base primarios 10.903 MW.', FALSE),
    ('cushman_mw_operacional_americas', '2025-12-31', 43.4, NULL, NULL, NULL,
     'medido', 'Cushman & Wakefield, Global Data Center Market Comparison 2026', NULL, FALSE),
    ('goldman_adiciones_energizadas', '2024-12-31', 6.4, NULL, NULL, NULL,
     'derivado', 'Goldman Sachs Research (datos Aterio)', NULL, FALSE),
    ('goldman_adiciones_energizadas', '2025-12-31', 8.5, NULL, NULL, NULL,
     'derivado', 'Goldman Sachs Research (datos Aterio)', NULL, FALSE),
    ('synergy_hyperscaler_owned_growth', '2026-07-23', 1.41, NULL, NULL, NULL,
     'declarado', 'Synergy Research Group — «dobla en 2 años»', 'as_of = fecha de la declaración.', FALSE),
    ('coreweave_activo_vs_contratado', '2025-06-30', 21.4, NULL, NULL, NULL,
     'declarado', 'Michael Intrator, CoreWeave Q2 2025 earnings call (12-ago-2025)',
     '~470 MW activos sobre 2,2 GW contratados.', FALSE),
    -- Ratio mensual (histórico abr–ago; sep excluido: periodo abierto).
    ('verificacion_produccion_mensual', '2026-04-30', 0.33, NULL, NULL, NULL,
     'medido', 'llm_call_log + wallet_transactions', NULL, FALSE),
    ('verificacion_produccion_mensual', '2026-05-31', 0.12, NULL, NULL, NULL,
     'medido', 'llm_call_log + wallet_transactions', NULL, FALSE),
    ('verificacion_produccion_mensual', '2026-06-30', 0.18, NULL, NULL, NULL,
     'medido', 'llm_call_log + wallet_transactions', NULL, FALSE),
    ('verificacion_produccion_mensual', '2026-07-31', 0.04, NULL, NULL, NULL,
     'medido', 'llm_call_log + wallet_transactions', NULL, FALSE),
    ('verificacion_produccion_mensual', '2026-08-31', 0.57, NULL, NULL, NULL,
     'medido', 'llm_call_log + wallet_transactions', NULL, FALSE)
) AS x(family_key, as_of, value, value_low, value_high, range_type, evidence, source, note, corrects_051_ferc)
JOIN public.indicator_series s
  ON s.family_key = x.family_key AND s.methodology_version = 1
WHERE NOT EXISTS (
    SELECT 1 FROM public.indicator_values v
    WHERE v.series_id = s.id AND v.as_of = x.as_of::date AND v.entered_by = 'seed:migration_052'
);
