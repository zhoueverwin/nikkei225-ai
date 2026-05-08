-- Nikkei225 AI — Postgres schema (Supabase)
-- Migrated from SQLite at data/nikkei225ai.db
-- Phase 0 of SQLite → Supabase migration

-- ============================================================
-- Reference / master tables
-- ============================================================

CREATE TABLE companies (
    id            text PRIMARY KEY,                       -- stock code, e.g. "9984"
    name          text NOT NULL,
    name_short    text,
    sector        text,
    edinet_code   text,
    is_nikkei225  boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

-- ============================================================
-- Document corpus (EDINET 有報 + TDnet 適時開示, unified)
-- ============================================================

CREATE TABLE documents (
    id              text PRIMARY KEY,
    company_id      text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    doc_type        text NOT NULL,
    fiscal_year     text,
    fiscal_period   text,
    title           text,
    filing_date     date,
    source          text,
    source_doc_id   text,
    pdf_path        text,
    pdf_url         text,
    text_content    text,
    text_extracted  boolean NOT NULL DEFAULT false,
    metadata        jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_documents_company         ON documents(company_id);
CREATE INDEX idx_documents_company_filing  ON documents(company_id, filing_date DESC);
CREATE INDEX idx_documents_doctype_filing  ON documents(doc_type, filing_date DESC);
CREATE INDEX idx_documents_source_doc_id   ON documents(source, source_doc_id);

-- ============================================================
-- Extracted financials (one row per company × fiscal_year × fiscal_period)
-- ============================================================

CREATE TABLE financial_data (
    id                   text PRIMARY KEY,
    company_id           text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    document_id          text REFERENCES documents(id) ON DELETE SET NULL,
    fiscal_year          text NOT NULL,
    fiscal_period        text NOT NULL,
    accounting_standard  text,
    source               text NOT NULL,
    extraction_method    text,
    data                 jsonb NOT NULL,
    extracted_at         timestamptz NOT NULL DEFAULT now(),
    verified             boolean NOT NULL DEFAULT false
);

CREATE INDEX idx_financial_data_company        ON financial_data(company_id);
CREATE INDEX idx_financial_data_company_period ON financial_data(company_id, fiscal_year DESC, fiscal_period DESC);

-- ============================================================
-- Daily OHLCV — largest table, ~1.4M rows
-- ============================================================

CREATE TABLE stock_prices (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id  text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    date        date NOT NULL,
    open        double precision,
    high        double precision,
    low         double precision,
    close       double precision,
    volume      bigint,
    UNIQUE (company_id, date)
);

CREATE INDEX idx_stock_prices_date ON stock_prices(date);

-- ============================================================
-- AI-generated reports (per-stock research summaries)
-- ============================================================

CREATE TABLE reports (
    id            text PRIMARY KEY,
    company_id    text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    document_id   text NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tier          text NOT NULL CHECK (tier IN ('free', 'pro', 'premium')),
    report_data   jsonb,
    ai_model      text,
    signal        text,
    generated_at  timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz
);

CREATE INDEX idx_reports_company           ON reports(company_id);
CREATE INDEX idx_reports_company_generated ON reports(company_id, generated_at DESC);

-- ============================================================
-- Earnings calendar
-- ============================================================

CREATE TABLE earnings_calendar (
    id             text PRIMARY KEY,
    company_id     text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    expected_date  date NOT NULL,
    fiscal_year    text,
    fiscal_period  text,
    confirmed      boolean NOT NULL DEFAULT false,
    source         text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, expected_date)
);

CREATE INDEX idx_calendar_date ON earnings_calendar(expected_date);

-- ============================================================
-- Agent system: runs (audit log) and memos (cross-feed knowledge)
-- ============================================================

CREATE TABLE agent_runs (
    id            text PRIMARY KEY,
    company_id    text NOT NULL,                          -- not FK: agent runs may reference codes outside companies (ETFs etc.)
    agent         text NOT NULL CHECK (agent IN ('rapid_rating', 'deep_research')),
    status        text NOT NULL CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    started_at    timestamptz,
    finished_at   timestamptz,
    completed_at  timestamptz,
    output        text,
    run_type      text,
    query         text,
    result        jsonb
);

CREATE INDEX idx_agent_runs_company        ON agent_runs(company_id);
CREATE INDEX idx_agent_runs_status_started ON agent_runs(status, started_at DESC);

CREATE TABLE agent_memos (
    id              text PRIMARY KEY,
    memo_type       text,
    company_id      text NOT NULL,
    fiscal_period   text,
    content         jsonb NOT NULL,
    parent_memo_id  text REFERENCES agent_memos(id) ON DELETE SET NULL,
    agent_id        text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    -- BM25/tsvector search column. Populated by trigger or in app code.
    -- For Japanese, we use pg_bigm bigram tokenization in Phase 1.5.
    search_text     text  -- staging column: raw concat of memo content text for tokenization
);

CREATE INDEX idx_agent_memos_company        ON agent_memos(company_id);
CREATE INDEX idx_agent_memos_type_created   ON agent_memos(memo_type, created_at DESC);
-- GIN index on search_text added in 0002_bm25_search.sql once pg_bigm is enabled

-- ============================================================
-- Premium content (gated reports, IP-based purchases for now)
-- ============================================================

CREATE TABLE premium_reports (
    id            text PRIMARY KEY,
    report_type   text NOT NULL DEFAULT 'company' CHECK (report_type IN ('company', 'industry', 'macro', 'theme')),
    company_id    text REFERENCES companies(id) ON DELETE CASCADE,
    sector        text,
    title         text NOT NULL,
    summary       text,
    preview       text,
    content       text NOT NULL,
    price_jpy     integer NOT NULL DEFAULT 980,
    published_at  timestamptz NOT NULL DEFAULT now(),
    author        text NOT NULL DEFAULT 'AI Analyst',
    tags          text,
    cover_emoji   text DEFAULT '📊'
);

CREATE INDEX idx_premium_reports_company   ON premium_reports(company_id);
CREATE INDEX idx_premium_reports_published ON premium_reports(published_at DESC);

CREATE TABLE premium_purchases (
    id         text PRIMARY KEY,
    user_ip    text NOT NULL,
    report_id  text NOT NULL REFERENCES premium_reports(id) ON DELETE RESTRICT,
    paid_jpy   integer NOT NULL,
    paid_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_ip, report_id)
);

CREATE INDEX idx_premium_purchases_ip ON premium_purchases(user_ip);

-- ============================================================
-- Free-tier rate limiting (IP-based)
-- ============================================================

CREATE TABLE ai_summary_usage (
    id             text PRIMARY KEY,
    user_ip        text NOT NULL,
    disclosure_id  text NOT NULL,
    used_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_ai_summary_ip_date ON ai_summary_usage(user_ip, used_at);

-- ============================================================
-- User accounts (schema only; not yet used — Auth migration deferred)
-- ============================================================

CREATE TABLE users (
    id                  text PRIMARY KEY,
    email               text NOT NULL UNIQUE,
    name                text,
    tier                text NOT NULL DEFAULT 'free' CHECK (tier IN ('free', 'pro', 'premium')),
    stripe_customer_id  text,
    created_at          timestamptz NOT NULL DEFAULT now()
);

-- ============================================================
-- Watchlist (IP-based for now; Phase 5 migrates to user_id)
-- ============================================================

CREATE TABLE watchlist (
    id          text PRIMARY KEY,
    user_ip     text NOT NULL,
    company_id  text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_ip, company_id)
);

CREATE INDEX idx_watchlist_ip ON watchlist(user_ip);

-- ============================================================
-- Operations: drift log for shadow-read comparisons during Phase 4
-- ============================================================

CREATE TABLE admin_drift_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint    text NOT NULL,
    params      jsonb,
    diff        jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX idx_drift_endpoint_created ON admin_drift_log(endpoint, created_at DESC);

-- ============================================================
-- Operations: sync run log (heartbeat for scheduled syncs)
-- ============================================================

CREATE TABLE sync_runs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_name    text NOT NULL,                    -- e.g. 'fetch_stock_prices', 'fetch_edinet'
    status      text NOT NULL CHECK (status IN ('started', 'completed', 'failed')),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    rows_in     integer,
    rows_out    integer,
    error       text,
    metadata    jsonb
);

CREATE INDEX idx_sync_runs_job_started ON sync_runs(job_name, started_at DESC);
