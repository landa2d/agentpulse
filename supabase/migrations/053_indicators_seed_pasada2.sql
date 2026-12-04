-- Migration 053: seed pasada 2 — empaquetado (CoWoS), memoria HBM, silicio de lógica.
-- Seed of record: docs/indicators-seed-values-pasada2.md (COMPLEMENTA a
-- docs/indicators-seed-values.md, no lo sustituye). Fuente de evidencia:
-- docs/investigacion-maquinas-empaquetado-hbm-silicio.md
-- [PENDIENTE DE COMMIT: el archivo no estaba en el repo al redactar esta migración].
--
-- Reglas honradas (mismas que 052):
--   - Si un valor no está en el archivo de record, no se siembra.
--   - silicio_porcion_ia_n3 NO lleva valor (dictamen del operador 2026-09-13): la cifra
--     que circula (~60% en 2026, SemiAnalysis) es una PROYECCIÓN de año completo, no una
--     medición, y las proyecciones no se siembran junto a retrospectivas. Ni ahora ni al
--     cierre del año por esa fuente: el primer valor será una medición retrospectiva del
--     reparto real del output N3. La columna vacía es el dato.
--   - NO se siembran (record §"Lo que NO se siembra"): la lectura «anunciada» de CoWoS
--     (contaminada), la cifra Morgan Stanley «2% of demand» de HBM, las proyecciones 2027.
--   - Catalog rows siguen siendo mutables (nada consume family_keys aún — pre 38-02/38-03).
--
-- Novedades de schema en este archivo (pedidas por el operador en el brief de pasada 2):
--   (a) indicator_series.scope — el ámbito deja de vivir solo en prosa. Taxonomía mínima:
--       'us' | 'americas' | 'global' | 'entidad'. 'entidad' = métrica de una sola
--       organización (CoreWeave, Digital Realty, pipeline propio): compararla
--       aritméticamente con un agregado de mercado es tan inválido como cruzar US/global.
--       El aviso en prosa de methodology se mantiene ADEMÁS del campo (§1 del record).
--       NOT NULL tras backfill: un 051 replay ciego fallaría en voz alta — deseable,
--       su seed quedó superseded por el archivo de record.
--   (b) indicator_series.is_decisive — «indicador que decide la tesis» como hecho de
--       catálogo, no de prosa. Índice único parcial: SOLO UNO decisivo a la vez (entre
--       versiones vigentes). Cambiar de indicador decisivo = migración consciente.
--   (c) indicators_public expone scope + is_decisive + unpopulated (columnas añadidas
--       AL FINAL — requisito de CREATE OR REPLACE VIEW). El JOIN pasa a LEFT JOIN
--       ACOTADO: una serie sin valores solo aparece si is_decisive — la tesis central
--       descansa hoy en un indicador sin dato y eso debe ser VISIBLE, no inferible
--       (mismo espíritu que measured_directly para u). Las demás series vacías siguen
--       fuera: el catálogo no es el producto.
--
-- REGLA PARA 38-03 (dictamen del operador, fijada aquí para que no se descubra por las
-- malas): las series scope='entidad' son EVIDENCIA, no restricciones — prueban argumentos
-- (el 21,4% de CoreWeave prueba el acaparamiento) pero no tienen holgura que pueda
-- apretar. Cualquier cálculo del estado del mapa que itere sobre series DEBE excluir
-- scope='entidad'. Hoy no existe tal cálculo (nada consume model-params.json todavía);
-- cuando 38-03 construya el renderer, además debe mostrar el grupo apretado como GRUPO
-- empatado (resultado.grupo_apretado del JSON), nunca como argmin único.
--
-- Deuda registrada para 38-02 (no se resuelve aquí): v_indicator_latest solo ve series
-- CON valores → el digest de frescura debe LEFT JOIN el catálogo para alertar de series
-- sin poblar; hbm_crecimiento_bits_2026 (decisiva, vacía a propósito) es alerta de día uno.
--
-- Idempotente: ADD COLUMN IF NOT EXISTS / UPDATE con guard / ON CONFLICT DO NOTHING /
-- NOT EXISTS en todas las siembras.

-- ─── (1) Schema: scope + is_decisive ───────────────────────────────────────────

ALTER TABLE public.indicator_series
    ADD COLUMN IF NOT EXISTS scope TEXT CHECK (scope IN ('us','americas','global','entidad'));
ALTER TABLE public.indicator_series
    ADD COLUMN IF NOT EXISTS is_decisive BOOLEAN NOT NULL DEFAULT FALSE;

-- Solo puede haber un indicador decisivo vigente. Un series-break del decisivo debe
-- marcar superseded_by_id en la fila vieja ANTES de insertar la nueva (o en la misma
-- sentencia), o el índice falla en voz alta — ese es el punto.
CREATE UNIQUE INDEX IF NOT EXISTS idx_indicator_series_single_decisive
    ON public.indicator_series ((TRUE))
    WHERE is_decisive AND superseded_by_id IS NULL;

-- Backfill de la pasada 1 (perímetros según docs/indicators-seed-values.md y 052):
UPDATE public.indicator_series SET scope = 'us' WHERE scope IS NULL AND family_key IN
    ('u_coef_utilizacion_fisica','cbre_vacancy_primary','jll_ocupacion_primary',
     'ferc_mw_energizados_us','cbre_bajo_construccion','cbre_mw_disponibles',
     'interconnection_queue_gw','goldman_adiciones_energizadas','vacancy_primary_markets');
UPDATE public.indicator_series SET scope = 'americas' WHERE scope IS NULL AND family_key =
    'cushman_mw_operacional_americas';
UPDATE public.indicator_series SET scope = 'global' WHERE scope IS NULL AND family_key IN
    ('synergy_hyperscaler_owned_growth','api_price_per_mtok_flagship');
UPDATE public.indicator_series SET scope = 'entidad' WHERE scope IS NULL AND family_key IN
    ('coreweave_activo_vs_contratado','dlr_lag_firma_inicio','verificacion_produccion_mensual');

ALTER TABLE public.indicator_series ALTER COLUMN scope SET NOT NULL;

-- ─── (2) indicators_public: exponer scope + is_decisive + unpopulated ──────────
-- Mismo cuerpo que 051 con columnas nuevas SOLO al final. El consumidor público es
-- exactamente quien no debe comparar índices entre ámbitos — el campo va a la vista.
-- LEFT JOIN acotado: una serie SIN valores solo entra si is_decisive (unpopulated=true,
-- columnas de valor a NULL) — que se vea que la afirmación central está pendiente de un
-- número que nadie publica gratis. El resto de series vacías no aparecen.

CREATE OR REPLACE VIEW public.indicators_public AS
SELECT s.family_key,
       s.methodology_version,
       s.name,
       s.unit,
       s.layer,
       s.block_slug,
       s.measured_directly,
       l.value, l.value_low, l.value_high, l.range_type,
       l.as_of,
       l.evidence,
       l.stale,
       l.source,
       s.scope,
       s.is_decisive,
       (l.series_id IS NULL) AS unpopulated
FROM public.indicator_series s
LEFT JOIN public.v_indicator_latest l ON l.series_id = s.id
WHERE s.is_public = TRUE
  AND s.superseded_by_id IS NULL
  AND (l.series_id IS NOT NULL OR s.is_decisive)
ORDER BY s.layer, s.family_key;

GRANT SELECT ON public.indicators_public TO anon;

-- ─── (3) Relevo del indicador decisivo: u → hbm_crecimiento_bits_2026 ──────────
-- (record §3: «Este sustituye a u como el indicador que decide la tesis».)

UPDATE public.indicator_series SET
    methodology = methodology || ' — RELEVO 2026-09-13 (pasada 2): deja de ser el indicador que decide la tesis central; ese papel pasa a hbm_crecimiento_bits_2026. u sigue decidiendo el bloque de sitio energizado: cuándo la asignación se despeja y el techo físico toma el control.'
WHERE family_key = 'u_coef_utilizacion_fisica'
  AND methodology NOT LIKE '%RELEVO 2026-09-13%';

-- ─── (4) Catálogo pasada 2 — 8 series, todas globales ──────────────────────────
-- block_slug enlaza con las claves de restricción de model-params.json (mismo criterio
-- que 052 con sitio_energizado_fisico). Cadencias y range_type NO vienen fijados en el
-- seed doc (salvo los 90 días de la decisiva): elecciones documentadas en methodology,
-- a revisar por el operador con este archivo.

INSERT INTO public.indicator_series
    (family_key, name, unit, layer, scope, block_slug, expected_cadence_days, methodology, measured_directly, is_public, is_decisive, source_default)
VALUES
    ('cowos_holgura_fisica',
     'Holgura física CoWoS (capacidad en producción ÷ demanda)',
     'ratio', 'fisica', 'global', 'empaquetado_cowos', 120,
     'Capacidad CoWoS EN PRODUCCIÓN ÷ demanda. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. NO usar la lectura «anunciada» (h 1.5–1.9): mezcla capacidad anunciada e instalada con en producción y usa cifras de salida de año como media anual — descartada por contaminada en el informe de record; no entra ni como serie alternativa. Evidencia central de la Capa 1 (Epoch AI, mar 2026): «A medida que TSMC amplió su capacidad CoWoS a lo largo de 2025, este cuello de botella se alivió… Cuando el empaquetado se aflojó, el HBM se tensó» — migración del cuello OBSERVADA, no modelada. Cadencia trimestral + margen (elección documentada; TrendForce publica trimestral).',
     TRUE, TRUE, FALSE,
     'TrendForce'),
    ('cowos_crecimiento_comprometido',
     'Crecimiento comprometido de capacidad CoWoS',
     '×/año', 'fisica', 'global', 'empaquetado_cowos', 120,
     'Multiplicador anual de la capacidad CoWoS comprometida. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. Declarado: guidance de la propia TSMC, sin verificación independiente. Banda como escenarios: bajo = guidance forward 2026→2027 (~125k→170k WPM); alto = ramp observado 2025→2026 (75k→125k). Cadencia trimestral + margen (el guidance se revisa en earnings).',
     TRUE, TRUE, FALSE,
     'TSMC guidance; TrendForce'),
    ('hbm_holgura',
     'Holgura de suministro HBM',
     'ratio', 'fisica', 'global', 'memoria_hbm', 120,
     'Suministro ÷ demanda de HBM. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. Valores <1 = déficit (sold-out estructural). Cadencia trimestral + margen (Goldman/TrendForce publican trimestral).',
     TRUE, TRUE, FALSE,
     'Goldman Sachs Research; TrendForce'),
    ('hbm_crecimiento_suministro',
     'Crecimiento de suministro HBM',
     '×/año', 'fisica', 'global', 'memoria_hbm', 120,
     'Multiplicador anual del suministro de HBM. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. SERIE PARTIDA: dos derivaciones incompatibles — por déficit g≈1.55–1.60 (índice 1.83–2.02) frente a por cuota de bits g≈1.30–1.40 (índice 1.41–1.66) — que no se resuelven con lo publicado. Se registra el punto medio con la banda completa y NO se elige lectura. La resolución corresponde a hbm_crecimiento_bits_2026 (indicador decisivo). Cadencia trimestral + margen.',
     TRUE, TRUE, FALSE,
     'TrendForce; Goldman Sachs Research; Epoch AI'),
    ('hbm_crecimiento_bits_2026',
     'Crecimiento interanual de bits HBM 2026 (decisivo)',
     '%', 'fisica', 'global', 'memoria_hbm', 90,
     'Crecimiento interanual del suministro de bits de HBM en 2026, en % (40 = +40%; en model-params.json los mismos umbrales van en fracción: 0.40/0.37). Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. INDICADOR DECISIVO DE LA TESIS — sustituye a u en ese papel: ≥ +40% → HBM queda por encima de la banda apretada y no es cuello; < +37% → cae dentro y aprieta junto al empaquetado; zona 37–40 no concluyente. Fuente esperada de pago (TrendForce HBM Industry Analysis 2Q26, RP260429DH3; o bit-supply de Omdia) — no hay fuente pública limpia. Arranca SIN VALOR a propósito: el digest de frescura (38-02) debe tratar «serie decisiva sin poblar» como alerta desde el día uno.',
     TRUE, TRUE, TRUE,
     'TrendForce HBM Industry Analysis; Omdia'),
    ('silicio_holgura_capacidad_total',
     'Holgura de silicio de lógica (capacidad total reasignable)',
     'ratio', 'fisica', 'global', 'silicio_logica', 180,
     'Capacidad total de lógica de vanguardia ÷ consumo IA. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. La IA consume ~11–12% de la capacidad de lógica de vanguardia; el resto es reasignable pujando. La lectura relevante a 18 meses es la TOTAL, no la porción IA de N3 (agotada, h≈1.0) — vigilar silicio_porcion_ia_n3. Cadencia semestral por expectativa (elección documentada; Epoch publica irregular).',
     TRUE, TRUE, FALSE,
     'Epoch AI'),
    ('silicio_crecimiento',
     'Crecimiento de capacidad de nodo avanzado',
     '×/año', 'fisica', 'global', 'silicio_logica', 270,
     'Multiplicador anual de capacidad de nodos avanzados (mezcla N3/N2). Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. Declarado: N3 +40%, N2 ~+100% según prensa sectorial (Economic Daily) y TrendForce. Cadencia 270 días AUNQUE la fuente sea anual: g es el parámetro que decide el modelo entero (el umbral en h depende fuertemente de g) — se sobre-alerta a propósito antes que descubrir tarde un g rancio (dictamen del operador, 2026-09-13).',
     TRUE, TRUE, FALSE,
     'Economic Daily; TrendForce'),
    ('silicio_porcion_ia_n3',
     'Porción IA del output N3',
     '%', 'fisica', 'global', 'silicio_logica', 400,
     'Porcentaje del output del nodo N3 consumido por IA. Ámbito global. No comparable aritméticamente con las series de ámbito EE. UU. Señal de agotamiento del margen reasignable: vigilar si supera 80–85%. SERIE VACÍA A PROPÓSITO: la cifra que circula (~60% en 2026, SemiAnalysis) es una PROYECCIÓN de año completo, no una medición, y las proyecciones no se siembran junto a retrospectivas — el primer valor será una medición retrospectiva del reparto real del output N3. La columna vacía es el dato. Las proyecciones (86% en 2027) tampoco entran — familia separada si algún día entran. Cadencia anual + margen.',
     TRUE, TRUE, FALSE,
     'SemiAnalysis')
ON CONFLICT (family_key, methodology_version) DO NOTHING;

-- ─── (5) Valores pasada 2 — 6 filas (periodos cerrados) ────────────────────────
-- silicio_porcion_ia_n3: SIN VALOR — la cifra que circula es proyección, no medición
-- (dictamen del operador; ver header y methodology). hbm_crecimiento_bits_2026: vacío
-- a propósito (record §3).

INSERT INTO public.indicator_values
    (series_id, as_of, value, value_low, value_high, range_type, evidence, source, ingest_method, entered_by, note)
SELECT s.id, x.as_of::date, x.value, x.value_low, x.value_high, x.range_type, x.evidence, x.source, 'manual', 'seed:migration_053', x.note
FROM (VALUES
    ('cowos_holgura_fisica', '2026-06-30', 1.00::numeric, 0.95::numeric, 1.05::numeric, 'intervalo',
     'derivado', 'TrendForce, jun 2026',
     'Líneas en producción agotadas; gap de demanda ~10–20%. La lectura «anunciada» (h 1.5–1.9) está contaminada y no se siembra.'),
    ('cowos_crecimiento_comprometido', '2026-04-30', 1.35, 1.35, 1.60, 'escenarios',
     'declarado', 'Guidance TSMC 2026→2027 ~125k→170k WPM (bajo); ramp 2025→2026 75k→125k WPM (alto)',
     'Se usa el forward (guidance) como central por consistencia con el resto de bloques. as_of = fecha del guidance.'),
    ('hbm_holgura', '2026-06-30', 0.975, 0.95, 1.00, 'intervalo',
     'medido', 'Sold-out 2026; déficit HBM 5,1% (Goldman Sachs, jun 2026)',
     NULL),
    ('hbm_crecimiento_suministro', '2026-06-30', 1.45, 1.30, 1.60, 'fuentes_discrepantes',
     'derivado', 'TrendForce (demanda +70%); Goldman Sachs (déficit 5,1%); cuota de bits HBM 8%→9% sobre DRAM +20%',
     'PARTIDO: por déficit ~+62% (arriba-abajo desde precios y déficit); por cuota de bits ~+35% (abajo-arriba del output real). +62% vs +35% no es ruido — o los bits DRAM crecen más del +20% asumido, o el déficit efectivo es bastante mayor del 5,1%. Punto medio con banda completa; no se elige lectura. Resuelve hbm_crecimiento_bits_2026.'),
    ('silicio_holgura_capacidad_total', '2026-03-31', 1.65, 1.30, 2.00, 'intervalo',
     'medido', 'Epoch AI, mar 2026',
     'La IA consume ~11–12% de la capacidad de lógica de vanguardia; el resto es reasignable pujando.'),
    ('silicio_crecimiento', '2026-04-30', 1.40, 1.35, 1.50, 'intervalo',
     'declarado', 'N3 +40%, N2 ~+100% (Economic Daily/TrendForce)',
     NULL)
) AS x(family_key, as_of, value, value_low, value_high, range_type, evidence, source, note)
JOIN public.indicator_series s
  ON s.family_key = x.family_key AND s.methodology_version = 1
WHERE NOT EXISTS (
    SELECT 1 FROM public.indicator_values v
    WHERE v.series_id = s.id AND v.as_of = x.as_of::date AND v.entered_by = 'seed:migration_053'
);

-- ─── (6) Hechos de player (record §5) ──────────────────────────────────────────

INSERT INTO public.indicator_player_facts (player, arquetipo, claim, as_of, evidence, source, entered_by)
SELECT * FROM (VALUES
    ('TSMC', 'Empaquetado avanzado',
     'La capacidad CoWoS «sigue extremadamente ajustada y agotada hasta 2026»; a la vez da la bienvenida a ofertas de empaquetado de rivales para aliviar presión',
     '2026-06-30'::date, 'declarado', 'C.C. Wei, junta de accionistas y Q2 2026', 'seed:migration_053'),
    ('NVIDIA', 'Compradores de capacidad',
     '~800.000–850.000 wafers reservados para 2026, ≈60% del output de TSMC; más del 50% de la expansión 2026–2027',
     '2026-07-31'::date, 'declarado', 'Morgan Stanley, vía agregador', 'seed:migration_053'),
    ('Amkor · SPIL · ASE', 'OSATs / segundo suministro',
     'Segunda cadena de empaquetado emergiendo: Amkor 180–190k wafers/año, SPIL 60–80k, ASE con CoWoP 20–25k WPM',
     '2026-06-30'::date, 'declarado', 'TrendForce', 'seed:migration_053'),
    ('SK hynix · Samsung · Micron', 'Memoria HBM',
     'Los cuatro grandes diseñadores de IA representan ~92% de la demanda de HBM; su gasto pasó de ~$12.000M (2024) a ~$32.000M (2025)',
     '2025-12-31'::date, 'derivado', 'Epoch AI', 'seed:migration_053')
) AS f(player, arquetipo, claim, as_of, evidence, source, entered_by)
WHERE NOT EXISTS (
    SELECT 1 FROM public.indicator_player_facts p
    WHERE p.player = f.player AND p.as_of = f.as_of AND p.claim = f.claim
);
