# web — Caddy + static SPA. Runs as non-root on a read-only rootfs (A6, 2026-12-02).
FROM caddy:2-alpine

# Public values only: the URL and the PUBLISHABLE key ship to every browser anyway.
# Baked at build time (compose build.args) instead of sed-at-startup, so the container
# needs no write access to /srv and no secrets in its environment.
ARG SUPABASE_URL
ARG SUPABASE_ANON_KEY

RUN addgroup -S -g 1000 web && adduser -S -D -H -u 1000 -G web -s /sbin/nologin web

COPY Caddyfile /etc/caddy/Caddyfile
COPY site/ /srv/

# Fail the BUILD loud if config is missing — never ship a dead SPA (WS-24).
RUN set -eu; \
    test -n "$SUPABASE_URL" || { echo "SUPABASE_URL build arg missing" >&2; exit 1; }; \
    test -n "$SUPABASE_ANON_KEY" || { echo "SUPABASE_ANON_KEY build arg missing" >&2; exit 1; }; \
    sed -i "s|__SUPABASE_URL__|${SUPABASE_URL}|g; s|__SUPABASE_ANON_KEY__|${SUPABASE_ANON_KEY}|g" /srv/app.js; \
    ! grep -q "__SUPABASE_" /srv/app.js

USER web
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
