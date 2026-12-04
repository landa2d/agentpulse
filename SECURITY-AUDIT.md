# Security audit — November / December 2026

Before this repository was made public, the running system was audited and hardened. This
document says what was found, what was changed and how each change was verified.
Host-specific details (addresses, paths, account names) are left out on purpose.

**Threat model in one paragraph.** One server runs ten containers. Two things are exposed to
the internet: the static website, and a Telegram bot that controls everything else. The
valuable assets are LLM provider keys (money), the Supabase service key (all data) and the
ability to publish under the operator's name: newsletter, X posts. The design goal was to
remove whole classes of risk, not just make them less likely.

## Rules followed during the audit

- **Secrets were never printed.** Each check compared a prefix, or a truncated SHA-256 of
  the value, against the live configuration. New secrets were generated on the server and
  written straight into its environment file. When a value had to be checked from outside,
  only its hash left the server.
- **Every fix was verified against the live system**, not just in code. The "Verified"
  column below says how.
- **Every change was deployed one service at a time, with a rollback image kept.**

## Findings

### Access control

| # | Finding | Fix | Verified |
|---|---|---|---|
| A1 | **Any Telegram user could reach the assistant.** The third-party bot framework then in use ran its message middleware *before* its own allowlist, so every user's message reached the backend. One stranger had used it, only to say hello. | Replaced the framework with `telegram-relay`, about 140 lines. It forwards messages from one configured owner id and ignores everyone else without replying. | Owner commands answered. Non-owner messages are dropped, and only the sender id is logged. |
| A2 | Privileged commands (approve X posts, change newsletter state, cost reports) had no owner check of their own inside the backend. | Second-layer owner gate in `/chat`, so these commands are refused even if the relay were bypassed. | Non-owner tier receives "owner-only" for each command; the owner's commands still work. |
| A4 | Internal HTTP endpoints had no authentication, and two of them could start expensive embedding jobs. | Unused endpoints removed. The rest require a shared-secret header, compared in constant time. | No secret or a wrong one → 401. Correct secret → 200. Removed endpoints → 404. |

### Containment

| # | Finding | Fix | Verified |
|---|---|---|---|
| A3 | **The chat service had the Docker socket mounted**, which is root on the host. It also ran as root, with write access to the repository and a code-execution feature. | The code-execution feature was retired. Docker access goes through an HAProxy allowlist that permits read-only `GET`s on container lists and logs, and no `inspect`, because inspect would expose every container's environment. The chat service runs as uid 1000 with a read-only root filesystem, all capabilities dropped and `no-new-privileges`. The repository is mounted read-only. | Allowed status calls work and everything else is denied. Inside the container: uid 1000, the root filesystem refuses writes, and the secrets file is unreadable. |
| A5 | **Every container received the entire secrets file**, around 57 variables. Real provider keys were in 8 of 9 containers, including the internet-facing web server. | No `env_file` anywhere. Each service lists exactly the variables it reads, found by searching its code. Provider keys exist **only** in `llm-proxy`. | Variable names and prefixes listed inside each container. The relay holds 3 values and no LLM key. |
| A6 | The web server (the only internet-facing service) ran as root and rewrote its own files at startup. | Caddy runs as uid 1000 with a read-only root filesystem, no capabilities and an explicit unprivileged-port sysctl. Public config is baked in at build time, so its environment holds no secret. | HTTPS 200, HTTP → HTTPS redirect, TLS certificate kept, health check green. |

### Secrets

| # | Finding | Fix | Verified |
|---|---|---|---|
| S1 | **The Telegram bot token was in the logs.** The HTTP client logs each URL at INFO, and the Bot API puts the token in the URL. | HTTP-client logging set to WARNING in every Python service. The relay also scrubs the token from any exception it logs. Token rotated. | The old token is rejected by Telegram, and logs no longer contain the new one. |
| S2 | Supabase used the legacy JWT `service_role` / `anon` keys. | Migrated to the new secret/publishable key system and disabled the legacy keys. | Old keys → 401. New secret → 200. The site still reads. |
| S3 | **Proxy keys were in git history.** Three found at first; a fourth (live) found later. The default gitleaks rules do not recognise the project's own key format. | All four rotated. Custom gitleaks rules for the project formats (proxy keys, Telegram tokens, Supabase keys). gitleaks runs in pre-commit and CI. | Each historical key tested against the live proxy → 401. |
| S4 | **Revoked proxy keys stayed valid until the proxy restarted.** Its key cache was merged on refresh, never replaced. | The cache is replaced on each refresh; a failed refresh keeps the last good cache. Regression test added. | Live test with a throwaway agent: active → authenticates; deactivated in the DB → 401 within ~30 s, no restart. |
| S5 | Copies of live keys outside the deploy directory: old deployment copies, editor and assistant histories, shell history, an orphaned volume. | Deleted. A read-only deploy key replaced a personal access token embedded in the git remote. A leftover token was stripped to zero scopes. | Final sweep: the SHA-256 of every live secret, searched across the whole disk and all of git history → no copy outside the one secrets file. |

### Data layer and host

| # | Finding | Fix | Verified |
|---|---|---|---|
| D1 | The anonymous (public) database role could reach tables and RPCs the site does not need: X drafts, agent tasks, subscribers, money RPCs. | RLS migration: the public key can read published content and call subscribe/unsubscribe, nothing else. | Publishable key → 401 on the closed tables. The site still reads editions. |
| D2 | A whole legacy product schema was still exposed through the API. | Unexposed, then dropped. | The API lists only the schemas the site uses. |
| H1 | SSH: root login with password was already off, but the hardening was minimal. | Key-only login, `MaxAuthTries 3`, a short login grace time, no X11 forwarding, and fail2ban on the SSH journal. | A new login verified after each change. The fail2ban filter was tested against real log lines. |
| H2 | Test users and one stranger's account remained in the user table. | Deleted with their sessions, logs and two pending test entries in the editorial queue. | Only the owner remains. |

## Accepted / remaining

- **Git history of the private working repository** still contains the rotated, dead keys.
  The public repository is a fresh single-commit snapshot, so none of that history is
  published.
- **The single server is a single point of failure.** There is no staging environment.
  Deploys are scoped to one service, with rollback images.
- **Prompt injection.** Source content is untrusted data. The synthesis prompts say so
  explicitly, and nothing an LLM writes is published without human approval. That approval
  is the real control.
