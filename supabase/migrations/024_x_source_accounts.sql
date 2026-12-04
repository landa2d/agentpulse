-- Migration 024: X/Twitter source accounts for research pipeline scanning
-- Curated list of high-signal individual voices on the AI agent economy.
-- Accounts stored here can be managed via DB without code changes.

-- ═══════════════════════════════════════════════════════
-- x_source_accounts — X accounts scanned as research pipeline sources
-- ═══════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS x_source_accounts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    x_handle        TEXT UNIQUE NOT NULL,
    display_name    TEXT,
    category        TEXT NOT NULL,                      -- macro, builder, crypto, curation
    description     TEXT,                               -- Why this account is relevant
    active          BOOLEAN DEFAULT TRUE,
    priority        INT DEFAULT 5 CHECK (priority BETWEEN 1 AND 10),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    last_scanned_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_x_source_accounts_active
    ON x_source_accounts (active) WHERE active = TRUE;
CREATE INDEX IF NOT EXISTS idx_x_source_accounts_category
    ON x_source_accounts (category);

-- Seed the initial curated list
-- (seed list omitted from the public snapshot: curated source accounts are private)

-- Index on source_posts for x_source_* prefix (mirrors thought_leader index)
CREATE INDEX IF NOT EXISTS idx_source_posts_x_source
    ON source_posts(source) WHERE source LIKE 'x_source_%';

-- RLS policy (service_role bypasses, but for safety)
ALTER TABLE x_source_accounts ENABLE ROW LEVEL SECURITY;
