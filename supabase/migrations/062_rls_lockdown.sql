-- ============================================================================
-- 062_rls_lockdown.sql — Cierre de la superficie anon heredada
-- Limpieza de seguridad 2026-11 · hallazgos D1–D6 del informe de auditoría
-- (quedará en docs/security-cleanup-2026-11.md tras la rotación de claves)
-- ============================================================================
--
-- APLICACIÓN: MANUAL por el operador vía MCP (apply_migration), tras revisar
-- este archivo y ejecutar las consultas de verificación de §V (estado ANTES).
-- Tras aplicar: repetir §V (estado DESPUÉS) y correr las pruebas de denegación de §T.
--
-- ESTADO: APLICADA EN VIVO 2026-11-30 ~12:25 UTC (orden del operador, vía MCP).
--   §V ANTES = lo descrito abajo · §M limpio (0 approved sin publicar, agent_tasks
--   solo processor/analyst con task_types conocidos, 1 arco activo de mar-2026, 0 bajas
--   en 30 d) · §V DESPUÉS = lo esperado (V2 0 filas, V3 7×false, V4 t,t,t,t) · §T: las 7
--   pruebas anon → 401, control newsletters → 200, rpc subscribe alcanzable (400 de
--   validación con email inválido) · logs de servicios sin 42501/401 tras aplicar.
--
-- QUÉ CIERRA (verificado contra la base VIVA el 2026-11-26, solo lectura):
--
--   D1  x_content_candidates  política "Service role full access" creada sin
--       cláusula TO (021:71) → roles={public} → la clave anon del sitio web
--       tenía SELECT/INSERT/UPDATE/DELETE. Vector real: editar final_content
--       de un candidato status='approved' → post_approved_x_content() lo
--       publica en la cuenta de X de la marca.
--   D2  agent_tasks           misma política (030:54-58) → inyección/robo de
--       tareas que consumen los pollers (prompt injection interna).
--   D3  x_editorial_arc       misma política (026:20) → manipular post_sequence/
--       arc_thesis = prompt injection en la generación de contenido.
--   D5  x_api_budget          misma política (021:72) → sabotear el tope $5/sem.
--       x_watchlist           misma política (021:73).
--   D4  subscribers           "Allow public resubscribe update" (019:35-36):
--       UPDATE ciego público (reescribir emails, des-suscripción masiva,
--       oráculo de pertenencia por conteo de filas afectadas) + 2 políticas
--       INSERT públicas vestigiales desde que existe la RPC subscribe() (022).
--   D6  RPCs de dinero/tareas con EXECUTE por defecto para PUBLIC/anon:
--       reserve_agent_balance, settle_agent_balance, transfer_between_agents,
--       record_agent_spend, topup_agent_wallet, claim_agent_task,
--       claim_research_task. Todas SECURITY INVOKER (owner postgres), así que
--       hoy el RLS de las tablas las frena — se revocan por higiene y defensa
--       en profundidad.
--
-- POR QUÉ NO ROMPE NADA (verificado leyendo, no suponiendo):
--   · Los 7 servicios backend crean su cliente con
--     `os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY")` y la
--     service key está presente → todos operan como service_role, que tiene
--     BYPASSRLS y no depende de políticas ni de grants a anon. Las políticas
--     "Service role only" que se crean aquí son cinturón-y-tirantes (patrón 057).
--   · La superficie anon del sitio público (docker/web/site/app.js) es:
--     SELECT newsletters / signals_feed / economy_map.{blocks,block_body_versions,
--     timeline_entries} + rpc('subscribe') (app.js:1039) + rpc('unsubscribe')
--     (app.js:1093). NADA de eso se toca aquí: subscribe()/unsubscribe() son
--     SECURITY DEFINER y conservan su GRANT a anon.
--   · El sitio NO hace ninguna escritura directa con anon (cero .from('subscribers'),
--     cero .insert/.update en todo app.js/article-live.js — verificado 2026-11-26).
--
-- ============================================================================
-- §V · CONSULTAS DE VERIFICACIÓN — ejecutar ANTES y DESPUÉS de aplicar
-- ============================================================================
--
-- V1. Políticas vigentes en las tablas objetivo:
--
--   select tablename, policyname, roles::text, cmd, qual, with_check
--   from pg_policies
--   where schemaname = 'public'
--     and tablename in ('x_content_candidates','x_editorial_arc','x_api_budget',
--                       'x_watchlist','agent_tasks','subscribers')
--   order by tablename, policyname;
--
--   ANTES:   5 tablas con "Service role full access" roles={public} qual=true;
--            subscribers con "Allow public resubscribe update" (UPDATE, {public}),
--            "Allow public subscribe" + "allow_public_subscribe" (INSERT, {public})
--            y las 3 service_role_* (predicado auth.role()).
--   DESPUÉS: solo políticas {service_role} ("Service role only") en las 5 tablas;
--            en subscribers solo las 3 service_role_*.
--
-- V2. Grants de anon/authenticated sobre las tablas objetivo:
--
--   select table_name, grantee,
--          string_agg(privilege_type, ',' order by privilege_type) as privs
--   from information_schema.role_table_grants
--   where table_schema = 'public' and grantee in ('anon','authenticated')
--     and table_name in ('x_content_candidates','x_editorial_arc','x_api_budget',
--                        'x_watchlist','agent_tasks','subscribers')
--   group by 1, 2 order by 1, 2;
--
--   ANTES:   12 filas (6 tablas × 2 roles) con todos los privilegios.
--   DESPUÉS: 0 filas.
--
-- V3. EXECUTE de anon en las RPC:
--
--   select p.proname, has_function_privilege('anon', p.oid, 'execute') as anon_exec
--   from pg_proc p join pg_namespace n on n.oid = p.pronamespace
--   where n.nspname = 'public'
--     and p.proname in ('reserve_agent_balance','settle_agent_balance',
--                       'transfer_between_agents','record_agent_spend',
--                       'topup_agent_wallet','claim_agent_task','claim_research_task')
--   order by 1;
--
--   ANTES: true en las 7.  DESPUÉS: false en las 7.
--
-- V4. La superficie que el sitio SÍ usa no cambia (antes Y después: todo true):
--
--   select has_table_privilege('anon','public.newsletters','select')          as nl_read,
--          has_table_privilege('anon','public.signals_feed','select')         as feed_read,
--          has_function_privilege('anon','public.subscribe(text,text,text)','execute')  as rpc_subscribe,
--          has_function_privilege('anon','public.unsubscribe(uuid)','execute')          as rpc_unsubscribe;
--
-- ============================================================================
-- §T · PRUEBAS DE DENEGACIÓN CON LA CLAVE ANON (PostgREST) — tras aplicar
-- ============================================================================
-- Desde /opt/agentpulse (las claves salen de config/.env, no se imprimen):
--
--   set -a; source <(grep -E '^(SUPABASE_URL|SUPABASE_ANON_KEY)=' config/.env); set +a
--   AH=(-H "apikey: $SUPABASE_ANON_KEY" -H "Authorization: Bearer $SUPABASE_ANON_KEY" \
--       -H "Content-Type: application/json")
--
--   # Lectura: ANTES devuelve 200 con datos (demuestra la exposición);
--   #          DESPUÉS 401/403 (permission denied).
--   curl -s -o /dev/null -w 'GET  x_content_candidates  -> %{http_code}\n' \
--     "$SUPABASE_URL/rest/v1/x_content_candidates?select=id&limit=1" "${AH[@]}"
--
--   # Escrituras (ejecutar SOLO DESPUÉS de aplicar; esperado 401/403 en todas).
--   # El PATCH apunta a un id imposible: incluso en un entorno sin 062 sería no-op.
--   curl -s -o /dev/null -w 'PATCH x_content_candidates -> %{http_code}\n' -X PATCH \
--     "$SUPABASE_URL/rest/v1/x_content_candidates?id=eq.00000000-0000-0000-0000-000000000000" \
--     "${AH[@]}" -d '{"status":"rejected"}'
--   curl -s -o /dev/null -w 'POST  agent_tasks          -> %{http_code}\n' -X POST \
--     "$SUPABASE_URL/rest/v1/agent_tasks" "${AH[@]}" \
--     -d '{"task_type":"sec_probe_062","created_by":"sec_probe"}'
--   curl -s -o /dev/null -w 'PATCH x_editorial_arc      -> %{http_code}\n' -X PATCH \
--     "$SUPABASE_URL/rest/v1/x_editorial_arc?id=eq.00000000-0000-0000-0000-000000000000" \
--     "${AH[@]}" -d '{"arc_thesis":"probe"}'
--   curl -s -o /dev/null -w 'PATCH subscribers          -> %{http_code}\n' -X PATCH \
--     "$SUPABASE_URL/rest/v1/subscribers?email=eq.noexiste@example.invalid" \
--     "${AH[@]}" -d '{"status":"unsubscribed"}'
--   curl -s -o /dev/null -w 'RPC   topup_agent_wallet   -> %{http_code}\n' -X POST \
--     "$SUPABASE_URL/rest/v1/rpc/topup_agent_wallet" "${AH[@]}" \
--     -d '{"p_agent_name":"sec_probe_062","p_amount_sats":1}'
--
--   # Control positivo (el sitio sigue vivo; esperado 200):
--   curl -s -o /dev/null -w 'GET  newsletters          -> %{http_code}\n' \
--     "$SUPABASE_URL/rest/v1/newsletters?select=id&status=eq.published&limit=1" "${AH[@]}"
--
-- ============================================================================
-- DDL
-- ============================================================================

begin;

-- ----------------------------------------------------------------------------
-- D1 / D2 / D3 / D5 — reemplazar las políticas {public} USING(true) por
-- políticas scoped a service_role (patrón de la casa, 057). service_role no
-- las necesita (BYPASSRLS): quedan como registro explícito de intención.
-- ----------------------------------------------------------------------------
drop policy if exists "Service role full access" on public.x_content_candidates;
drop policy if exists "Service role full access" on public.x_editorial_arc;
drop policy if exists "Service role full access" on public.x_api_budget;
drop policy if exists "Service role full access" on public.x_watchlist;
drop policy if exists "Service role full access" on public.agent_tasks;

create policy "Service role only" on public.x_content_candidates
  for all to service_role using (true) with check (true);
create policy "Service role only" on public.x_editorial_arc
  for all to service_role using (true) with check (true);
create policy "Service role only" on public.x_api_budget
  for all to service_role using (true) with check (true);
create policy "Service role only" on public.x_watchlist
  for all to service_role using (true) with check (true);
create policy "Service role only" on public.agent_tasks
  for all to service_role using (true) with check (true);

-- Cinturón y tirantes: retirar los grants por defecto de PostgREST, de modo
-- que un intento anon falle con 42501 explícito (y una futura política
-- permisiva por error no re-exponga la tabla).
revoke all on public.x_content_candidates,
              public.x_editorial_arc,
              public.x_api_budget,
              public.x_watchlist,
              public.agent_tasks
  from anon, authenticated;

-- ----------------------------------------------------------------------------
-- D4 — subscribers: fuera el UPDATE ciego público y los INSERT directos.
-- La única vía pública de escritura queda la RPC subscribe() (SECURITY
-- DEFINER, validación server-side de 058) y unsubscribe(uuid) — intactas.
-- Las políticas service_role_* existentes (predicado auth.role()) se conservan.
-- ----------------------------------------------------------------------------
drop policy if exists "Allow public resubscribe update" on public.subscribers;
drop policy if exists "Allow public subscribe"          on public.subscribers;
drop policy if exists "allow_public_subscribe"          on public.subscribers;

revoke all on public.subscribers from anon, authenticated;

-- ----------------------------------------------------------------------------
-- D6 — RPCs de dinero/tareas: EXECUTE solo para service_role.
-- Firmas verificadas contra pg_proc en vivo (2026-11-26).
-- ----------------------------------------------------------------------------
revoke execute on function public.reserve_agent_balance(text, bigint, boolean)            from public, anon, authenticated;
revoke execute on function public.settle_agent_balance(text, bigint, bigint)              from public, anon, authenticated;
revoke execute on function public.transfer_between_agents(text, text, bigint, text, uuid) from public, anon, authenticated;
revoke execute on function public.record_agent_spend(text, bigint, text, text, text)      from public, anon, authenticated;
revoke execute on function public.topup_agent_wallet(text, bigint)                        from public, anon, authenticated;
revoke execute on function public.claim_agent_task(text, integer)                         from public, anon, authenticated;
revoke execute on function public.claim_research_task(integer)                            from public, anon, authenticated;

grant execute on function public.reserve_agent_balance(text, bigint, boolean)             to service_role;
grant execute on function public.settle_agent_balance(text, bigint, bigint)               to service_role;
grant execute on function public.transfer_between_agents(text, text, bigint, text, uuid)  to service_role;
grant execute on function public.record_agent_spend(text, bigint, text, text, text)       to service_role;
grant execute on function public.topup_agent_wallet(text, bigint)                         to service_role;
grant execute on function public.claim_agent_task(text, integer)                          to service_role;
grant execute on function public.claim_research_task(integer)                             to service_role;

commit;

-- ============================================================================
-- §M · DETECCIÓN DE MANIPULACIÓN PREVIA — ejecutar ANTES de aplicar (lectura)
-- ============================================================================
-- Limitación honesta: ninguna de estas tablas tiene updated_at ni trigger de
-- auditoría, así que un UPDATE silencioso (p. ej. editar final_content de un
-- candidato approved antiguo) NO deja marca temporal. La revisión fiable es de
-- CONTENIDO sobre las filas con consecuencias pendientes, no de fechas.
-- (Pendiente propuesto: añadir updated_at + trigger a estas tablas.)
--
-- M1. Candidatos approved AÚN NO publicados — revisar su contenido a mano
--     ANTES del próximo run de post_approved_x_content():
--
--   select id, content_type, content_category, language, daily_index,
--          verification_status, created_at, scheduled_for,
--          left(coalesce(final_content, draft_content), 200) as contenido
--   from public.x_content_candidates
--   where status = 'approved' and posted_at is null
--   order by created_at desc;
--
-- M2. Candidatos creados en los últimos 30 días (inserciones anómalas):
--
--   select id, status, content_type, created_at, posted_at,
--          left(coalesce(final_content, draft_content), 160) as contenido
--   from public.x_content_candidates
--   where created_at >= now() - interval '30 days'
--   order by created_at desc;
--
-- M3. agent_tasks tocadas en los últimos 30 días (la "fecha de modificación"
--     más cercana disponible es greatest(created/started/completed)):
--
--   select id, task_type, status, assigned_to, created_by, priority,
--          created_at, started_at, completed_at,
--          greatest(created_at,
--                   coalesce(started_at,  '-infinity'::timestamptz),
--                   coalesce(completed_at,'-infinity'::timestamptz)) as last_touch,
--          left(input_data::text, 200) as input_head
--   from public.agent_tasks
--   where greatest(created_at,
--                  coalesce(started_at,  '-infinity'::timestamptz),
--                  coalesce(completed_at,'-infinity'::timestamptz))
--         >= now() - interval '30 days'
--   order by last_touch desc;
--
--   Señales de inyección: created_by inesperado, task_type fuera del catálogo,
--   input_data con instrucciones dirigidas al LLM.
--
-- M4. x_editorial_arc de los últimos 30 días (y cualquier arco activo):
--
--   select id, pillar, arc_title, week_start, status, created_at,
--          left(arc_thesis, 160) as thesis_head, post_sequence
--   from public.x_editorial_arc
--   where created_at >= now() - interval '30 days'
--      or week_start >= current_date - 30
--      or status not in ('archived','completed')
--   order by coalesce(week_start, created_at::date) desc;
--
--   Revisar post_sequence/arc_thesis buscando texto que no dictó el operador.
--
-- M5. subscribers — anomalías de lista (el UPDATE ciego era el riesgo):
--
--   select status, count(*) from public.subscribers group by status order by 2 desc;
--
--   select email, status, unsubscribed_at
--   from public.subscribers
--   where unsubscribed_at >= now() - interval '30 days'
--   order by unsubscribed_at desc;
--
-- ============================================================================
-- §R · ROLLBACK — restaura EXACTAMENTE el estado previo (vulnerable).
-- Solo para emergencia operativa; no ejecutar como parte de la migración.
-- ============================================================================
--
-- begin;
-- drop policy if exists "Service role only" on public.x_content_candidates;
-- drop policy if exists "Service role only" on public.x_editorial_arc;
-- drop policy if exists "Service role only" on public.x_api_budget;
-- drop policy if exists "Service role only" on public.x_watchlist;
-- drop policy if exists "Service role only" on public.agent_tasks;
-- -- (sin cláusula TO ⇒ roles={public}: el estado original)
-- create policy "Service role full access" on public.x_content_candidates for all using (true) with check (true);
-- create policy "Service role full access" on public.x_editorial_arc     for all using (true) with check (true);
-- create policy "Service role full access" on public.x_api_budget        for all using (true) with check (true);
-- create policy "Service role full access" on public.x_watchlist         for all using (true) with check (true);
-- create policy "Service role full access" on public.agent_tasks         for all using (true) with check (true);
-- grant all on public.x_content_candidates, public.x_editorial_arc, public.x_api_budget,
--              public.x_watchlist, public.agent_tasks to anon, authenticated;
-- create policy "Allow public resubscribe update" on public.subscribers for update using (true) with check (true);
-- create policy "Allow public subscribe"          on public.subscribers for insert with check (true);
-- create policy "allow_public_subscribe"          on public.subscribers for insert with check (true);
-- grant all on public.subscribers to anon, authenticated;
-- grant execute on function public.reserve_agent_balance(text, bigint, boolean)            to public;
-- grant execute on function public.settle_agent_balance(text, bigint, bigint)              to public;
-- grant execute on function public.transfer_between_agents(text, text, bigint, text, uuid) to public;
-- grant execute on function public.record_agent_spend(text, bigint, text, text, text)      to public;
-- grant execute on function public.topup_agent_wallet(text, bigint)                        to public;
-- grant execute on function public.claim_agent_task(text, integer)                         to public;
-- grant execute on function public.claim_research_task(integer)                            to public;
-- commit;
