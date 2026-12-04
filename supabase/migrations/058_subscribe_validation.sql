-- 058_subscribe_validation.sql — server-side input validation for the public
-- subscribe RPC (quick 260930-sb0 follow-up, 2026-09-30).
--
-- Found while probing the 057 hardening: subscribe() inserted 'not-an-email' as an
-- ACTIVE subscriber (demonstrated live, row deleted). The RPC is anon-executable by
-- design (the website's only write path), so the server is the only trustworthy
-- validation layer — client-side checks don't bind an attacker with the anon key.
-- Poisoned rows feed the welcome-email job → Resend bounces / list pollution.
--
-- Same signature, same semantics for valid input; malformed input now fails loudly.

CREATE OR REPLACE FUNCTION public.subscribe(p_email text, p_mode text, p_language text DEFAULT 'en'::text)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF p_email IS NULL
       OR length(p_email) > 254
       OR p_email !~* '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]{2,}$' THEN
        RAISE EXCEPTION 'invalid email address';
    END IF;
    IF p_mode IS NULL OR p_mode NOT IN ('builder', 'impact', 'both') THEN
        RAISE EXCEPTION 'invalid mode';
    END IF;
    IF p_language IS NULL OR p_language NOT IN ('en', 'es') THEN
        RAISE EXCEPTION 'invalid language';
    END IF;

    INSERT INTO subscribers (email, mode_preference, status, language)
    VALUES (p_email, p_mode, 'active', p_language)
    ON CONFLICT (email) DO UPDATE SET
        mode_preference = p_mode,
        status = 'active',
        unsubscribed_at = NULL,
        language = p_language;
END;
$function$;
