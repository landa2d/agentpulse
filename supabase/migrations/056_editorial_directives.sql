-- 056_editorial_directives.sql — punto 14: la segunda entrada a editorial_direction
-- (plan 6 semanas §1.2; diseño: docs/editorial-direction-plan.md, aprobado 2026-09-30).
--
-- Operator-authored editorial direction with a verbatim-restrictions field that reaches
-- the writer prompt. Structural enforcement over application checks (dictamen 2026-05-26):
--   (1) table               — append-only content; status is the only mutable surface
--   (2) transition trigger  — pending → consumed|cancelled ONLY, editorial fields
--                             immutable, DELETE always blocked (BEFORE triggers bind
--                             every caller, service_role included)
--   (3) RPCs                — consume/cancel conveniences (SECURITY DEFINER)
--   (4) RLS                 — enabled, ZERO anon policies (044/051 pattern): operator
--                             editorial intent is not public surface
--   (5) seed                — the Ghost Rails encargo (22-sep) as a CONSUMED historical
--                             row: the acceptance test is that this design represents it
--                             fully (angle + thesis + 3 verbatim restrictions + PDF
--                             provenance). ON CONFLICT DO NOTHING: replay-safe.

-- ─── (1) table ────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS public.editorial_directives (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at              timestamptz NOT NULL DEFAULT now(),
    author                  text        NOT NULL DEFAULT 'operator',
    target_cycle_date       date,                 -- Friday generation date; NULL = next cycle
    status                  text        NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'consumed', 'cancelled')),
    chosen_angle            text        NOT NULL CHECK (length(btrim(chosen_angle)) > 0),
    thesis_context          text,
    restrictions            jsonb       NOT NULL DEFAULT '[]'::jsonb,
    clusters_to_emphasize   jsonb       NOT NULL DEFAULT '[]'::jsonb,
    clusters_to_avoid       jsonb       NOT NULL DEFAULT '[]'::jsonb,
    reference_document_ids  uuid[]      NOT NULL DEFAULT '{}',
    consumed_by             uuid        REFERENCES public.newsletters(id),
    consumed_at             timestamptz
);

COMMENT ON TABLE public.editorial_directives IS
    'Operator-authored editorial direction (punto 14). Append-only content; only the '
    'pending→consumed|cancelled transition is mutable (trigger-enforced). Consumed by the '
    'newsletter writer merge (docs/editorial-direction-plan.md §4).';

CREATE INDEX IF NOT EXISTS editorial_directives_pending_idx
    ON public.editorial_directives (created_at)
    WHERE status = 'pending';

-- ─── (2) transition trigger ──────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.editorial_directives_guard()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'editorial_directives is append-only: DELETE is blocked (cancel via RPC)';
    END IF;

    -- UPDATE: only the pending → consumed|cancelled transition, content immutable.
    IF OLD.status <> 'pending' THEN
        RAISE EXCEPTION 'editorial_directives: row % is % — terminal states are immutable',
            OLD.id, OLD.status;
    END IF;
    IF NEW.status NOT IN ('consumed', 'cancelled') THEN
        RAISE EXCEPTION 'editorial_directives: only pending→consumed|cancelled transitions are allowed';
    END IF;
    IF NEW.chosen_angle          IS DISTINCT FROM OLD.chosen_angle
       OR NEW.thesis_context     IS DISTINCT FROM OLD.thesis_context
       OR NEW.restrictions       IS DISTINCT FROM OLD.restrictions
       OR NEW.clusters_to_emphasize IS DISTINCT FROM OLD.clusters_to_emphasize
       OR NEW.clusters_to_avoid  IS DISTINCT FROM OLD.clusters_to_avoid
       OR NEW.reference_document_ids IS DISTINCT FROM OLD.reference_document_ids
       OR NEW.target_cycle_date  IS DISTINCT FROM OLD.target_cycle_date
       OR NEW.author             IS DISTINCT FROM OLD.author
       OR NEW.created_at         IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'editorial_directives: editorial fields are immutable — create a new directive instead';
    END IF;
    IF NEW.status = 'consumed' AND NEW.consumed_by IS NULL THEN
        RAISE EXCEPTION 'editorial_directives: consumed requires consumed_by (the newsletter id)';
    END IF;
    NEW.consumed_at := CASE WHEN NEW.status = 'consumed'
                            THEN COALESCE(NEW.consumed_at, now()) END;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS editorial_directives_guard_upd ON public.editorial_directives;
CREATE TRIGGER editorial_directives_guard_upd
    BEFORE UPDATE ON public.editorial_directives
    FOR EACH ROW EXECUTE FUNCTION public.editorial_directives_guard();

DROP TRIGGER IF EXISTS editorial_directives_guard_del ON public.editorial_directives;
CREATE TRIGGER editorial_directives_guard_del
    BEFORE DELETE ON public.editorial_directives
    FOR EACH ROW EXECUTE FUNCTION public.editorial_directives_guard();

-- ─── (3) RPCs ────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.consume_editorial_directive(
    p_directive_id uuid,
    p_newsletter_id uuid
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public
AS $$
BEGIN
    UPDATE public.editorial_directives
       SET status = 'consumed', consumed_by = p_newsletter_id
     WHERE id = p_directive_id AND status = 'pending';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'consume_editorial_directive: % not found or not pending', p_directive_id;
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.cancel_editorial_directive(
    p_directive_id uuid
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public
AS $$
BEGIN
    UPDATE public.editorial_directives
       SET status = 'cancelled'
     WHERE id = p_directive_id AND status = 'pending';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'cancel_editorial_directive: % not found or not pending', p_directive_id;
    END IF;
END;
$$;

REVOKE ALL ON FUNCTION public.consume_editorial_directive(uuid, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.cancel_editorial_directive(uuid)        FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.consume_editorial_directive(uuid, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.cancel_editorial_directive(uuid)        TO service_role;

-- ─── (4) RLS ─────────────────────────────────────────────────────────────────

ALTER TABLE public.editorial_directives ENABLE ROW LEVEL SECURITY;
-- No anon/authenticated policies ON PURPOSE (044/051 pattern): RLS-enabled + zero
-- policies = zero rows for anon. service_role (processor/gato_brain) bypasses RLS;
-- the transition trigger still binds it.
REVOKE ALL ON public.editorial_directives FROM anon, authenticated;

-- ─── (5) seed: the Ghost Rails encargo as consumed history ───────────────────
-- Acceptance test of the design (plan 6 semanas punto 14): the real dictated encargo,
-- restrictions verbatim, provenance to the ingested PDF. consumed_by = the hand-drafted
-- directed edition row (quick 260930-hn6) once inserted; seeded here WITHOUT consumed_by
-- linkage (unknown at migration time) is not possible under the trigger contract —
-- so the row is seeded as 'cancelled' historical record instead: the directive was
-- fulfilled OUTSIDE the mechanism (hand-drafted edition), not consumed BY it.
INSERT INTO public.editorial_directives
    (id, created_at, author, target_cycle_date, status, chosen_angle, thesis_context,
     restrictions, reference_document_ids)
VALUES (
    'e0c22be5-9e22-4c0e-8f10-000000000014',
    '2026-09-22T18:12:10Z',
    'operator',
    '2026-09-25',
    'cancelled',
    'Quién captura el valor cuando el coste por transacción tiende a cero — los agentes '
    'como primer usuario real de los raíles de pago (tesis Ghost Rails, 22V Research)',
    'Edición en relación con la tesis del informe «Ghost Rails» (Jordi Visser, 22V '
    'Research, sep-2026): la infraestructura cripto de 15 años espera a su usuario real; '
    'ese usuario serán los agentes de IA. Redactar desde el texto completo del informe, '
    'no desde la cobertura pública. Cumplido FUERA del mecanismo: edición dirigida '
    'redactada a mano el 30-sep (quick 260930-hn6) tras los FP del juez.',
    '["NO usar las analogías del informe: ni ciudad fantasma / ghost rails como imagen propia, ni la brecha Netscape→App Store (Andreessen 2014), ni la fibra oscura de los 90",
      "Pasa la puerta de relevancia por derecho propio: cambia una conclusión sobre la economía de agentes (quién es el primer usuario real de los raíles de pago) — no es una edición sobre cripto",
      "R4 en toda cifra citada: as_of + medido/derivado/declarado (el $90T es DECLARADO por Visser, no medido)"]'::jsonb,
    ARRAY['eb24b584-abae-4307-ba4f-4954061bc1ed']::uuid[]
)
ON CONFLICT (id) DO NOTHING;
