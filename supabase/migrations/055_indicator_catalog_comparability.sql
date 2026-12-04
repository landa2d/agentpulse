-- Migration 055: comparabilidad de catálogo — unidad de escasez real, ventana de
-- calibración y base de demanda.
-- Record: docs/protocolo-de-blindaje.md §3.2 (qué campo necesita cada detector) y §2
-- (homogeneidad de las h) + docs/mapa-v2-deriva-intensidad-estado.md §6.
-- Numeración: la 054 sigue reservada al trío RLS (todos/pending/2026-09-15-rls-trio-
-- migracion-054.md); esta se redactó después pero puede aplicarse antes — el orden de
-- aplicación lo registra Supabase, el nombre registra la autoría.
--
-- Qué añade y para qué detector (fase 40):
--   unidad_de_escasez_real       → UNIT-MISMATCH / AGG-NONFUNGIBLE / ASSUM-ZERO.
--                                  La unidad que RESTRINGE el bloque, separada de la
--                                  unidad en que se MIDE la serie (bits vs stacks;
--                                  obleas/mes vs aceleradores; nominal vs utilizable).
--                                  Cuando difieren de `unit`, advertencia.
--   ventana_calibracion_inicio/  → REGIME-AVERAGE. La ventana de la serie con la que se
--   ventana_calibracion_fin        derivó cada tasa, EXPLÍCITA; aviso automático si dos
--                                  series comparadas tienen ventanas distintas. (El CAGR
--                                  de 5 años que promediaba la pared de memoria con el
--                                  régimen anterior no describe ninguno de los dos.)
--   base_de_demanda              → homogeneidad (protocolo §2, bloqueante estructural).
--                                  TRES valores, no dos (dictamen operador 14-sep — el
--                                  binario forzó un error de categoría en el borrador):
--                                  la pregunta operativa no es «¿oferta o neta?» sino
--                                  «¿esta serie ya contiene una PROYECCIÓN de demanda a
--                                  futuro?», porque eso es lo que convierte aplicar
--                                  nuestro D^t o un m_i en doble conteo.
--                                    'oferta'               solo oferta (MW añadidos,
--                                                           slots CoWoS, obleas)
--                                    'cociente_instantaneo' ya es oferta÷demanda en un
--                                                           momento, SIN pronóstico
--                                                           (u_coef, vacancy, cuota IA N3)
--                                    'neta_de_pronostico'   incluye proyección de demanda
--                                                           a futuro (déficit HBM Goldman)
--   variante_de_producto         → SCENARIO-MISMATCH (dictamen 14-sep: campo propio, NO
--                                  queda para 40-01). El caso que lo dictamina: nuestra
--                                  serie de hardware comparó HGX B200 (1.000 W, 2.250
--                                  TFLOPS FP16 densos) contra GB300 (1.400 W, 2.500) sin
--                                  darse cuenta — variantes del mismo producto con
--                                  relojes y TDP distintos. Un methodology en texto libre
--                                  no permite que un detector compare mecánicamente dos
--                                  filas y vea que no son la misma variante.
--
-- Semántica del NULL en los tres: SIN DECLARAR. Para el motor de salud eso es un
-- HALLAZGO («sin declarar»), nunca un OK implícito — por eso no hay DEFAULT ni NOT NULL.
--
-- Qué NO hace esta migración (dictamen: trabajo de sistema, no de modelo):
--   - No recalibra nada. model-params.json rev 2 es el record del modelo.
--   - No puebla unidad_de_escasez_real ni ventanas: declararlas por serie es un acto de
--     calibración → pasa por un doc seed-of-record (pasada futura), como todo seed.
--   - ÚNICA excepción de backfill: hbm_holgura = 'neta_de_pronostico' — el único caso
--     sólido (el déficit de Goldman es oferta contra un PRONÓSTICO de demanda; protocolo
--     §2). El borrador rellenaba tres más con interpretaciones propias (u_coef, silicio,
--     cowos como 'oferta'); dictamen operador 14-sep: los tres son COCIENTES, no oferta,
--     y quedan NULL = sin declarar — un NULL que provoca una pregunta vale más que una
--     etiqueta plausible que nadie vuelve a mirar.
--
-- Idempotente: ADD COLUMN IF NOT EXISTS / constraint con guard / UPDATEs con
-- base_de_demanda IS NULL / CREATE OR REPLACE VIEW.

-- ─── (1) Columnas ──────────────────────────────────────────────────────────────

ALTER TABLE public.indicator_series
    ADD COLUMN IF NOT EXISTS unidad_de_escasez_real     TEXT,
    ADD COLUMN IF NOT EXISTS ventana_calibracion_inicio DATE,
    ADD COLUMN IF NOT EXISTS ventana_calibracion_fin    DATE,
    ADD COLUMN IF NOT EXISTS base_de_demanda            TEXT
        CHECK (base_de_demanda IN ('oferta','cociente_instantaneo','neta_de_pronostico')),
    ADD COLUMN IF NOT EXISTS variante_de_producto       TEXT;

COMMENT ON COLUMN public.indicator_series.unidad_de_escasez_real IS
    'La unidad que RESTRINGE el bloque, separada de unit (la unidad en que se mide la serie). Si difieren → UNIT-MISMATCH. NULL = sin declarar (hallazgo, no OK). Protocolo de blindaje §3.2.';
COMMENT ON COLUMN public.indicator_series.ventana_calibracion_inicio IS
    'Inicio de la ventana con la que se derivó la tasa de esta serie. Dos series comparadas con ventanas distintas → REGIME-AVERAGE. NULL = sin declarar.';
COMMENT ON COLUMN public.indicator_series.ventana_calibracion_fin IS
    'Fin de la ventana de calibración. Ambas fechas o ninguna (constraint).';
COMMENT ON COLUMN public.indicator_series.base_de_demanda IS
    '''oferta'' = solo oferta, sin demanda dentro (MW añadidos, slots CoWoS, obleas). ''cociente_instantaneo'' = ya es oferta÷demanda en un momento, SIN pronóstico (u_coef, vacancy, cuota IA de N3). ''neta_de_pronostico'' = incluye una proyección de demanda a futuro (déficit HBM de Goldman). REGLA OPERATIVA: D^t y m_i se aplican a los dos primeros y NUNCA al tercero — aplicarlos a una serie neta de pronóstico es doble conteo. Series con distinta base NO se comparan (protocolo §2). NULL = sin declarar (hallazgo, no OK).';
COMMENT ON COLUMN public.indicator_series.variante_de_producto IS
    'Variante exacta del producto que mide la serie (p. ej. ''HGX B200'' vs ''GB300'': relojes y TDP distintos). Permite a SCENARIO-MISMATCH comparar mecánicamente dos filas y ver que no son la misma variante — un methodology en texto libre no lo permite. NULL = sin declarar (para series donde el concepto no aplica, también NULL: el detector solo compara cuando AMBAS filas declaran).';

-- Ventana: ambas fechas o ninguna, y fin >= inicio.
DO $$ BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'indicator_series_ventana_calibracion'
    ) THEN
        ALTER TABLE public.indicator_series
            ADD CONSTRAINT indicator_series_ventana_calibracion CHECK (
                (ventana_calibracion_inicio IS NULL AND ventana_calibracion_fin IS NULL)
                OR (ventana_calibracion_inicio IS NOT NULL
                    AND ventana_calibracion_fin IS NOT NULL
                    AND ventana_calibracion_fin >= ventana_calibracion_inicio)
            );
    END IF;
END $$;

-- ─── (2) Backfill mínimo de record — SOLO HBM (dictamen operador 14-sep) ───────
-- El único caso sólido: el déficit de Goldman es oferta contra un PRONÓSTICO de demanda.
-- u_coef, silicio_holgura y cowos_holgura son COCIENTES (y cowos posiblemente artefacto
-- de convención comercial — red team §3): quedan NULL = sin declarar, y así deben
-- aparecer en el motor de salud como hallazgo.

UPDATE public.indicator_series SET base_de_demanda = 'neta_de_pronostico'
WHERE family_key = 'hbm_holgura' AND base_de_demanda IS NULL;

-- ─── (3) indicators_public: exponer los tres campos ────────────────────────────
-- El consumidor público es exactamente quien no debe comparar lo incomparable: scope ya
-- está en la vista (053); estos tres viajan con él. Columnas nuevas SOLO al final
-- (requisito de CREATE OR REPLACE VIEW). Cuerpo idéntico al de 053 + 4 columnas.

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
       (l.series_id IS NULL) AS unpopulated,
       s.unidad_de_escasez_real,
       s.ventana_calibracion_inicio,
       s.ventana_calibracion_fin,
       s.base_de_demanda,
       s.variante_de_producto
FROM public.indicator_series s
LEFT JOIN public.v_indicator_latest l ON l.series_id = s.id
WHERE s.is_public = TRUE
  AND s.superseded_by_id IS NULL
  AND (l.series_id IS NOT NULL OR s.is_decisive)
ORDER BY s.layer, s.family_key;

GRANT SELECT ON public.indicators_public TO anon;
