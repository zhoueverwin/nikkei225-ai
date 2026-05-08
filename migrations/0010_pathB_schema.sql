-- Nikkei225 AI — Path B schema (Supabase Auth + leaner SaaS plumbing)
-- Replaces 0001_schema.sql + the abandoned alembic 001/002/003 plan.
--
-- Key design choices:
--   * User identity: auth.users (Supabase-managed). public.users mirrors with app fields.
--   * user_id is uuid (matches auth.users.id), not text.
--   * Domain tables keep my type improvements: DATE for filing_date/expected_date, JSONB for blobs.
--   * watchlist + premium_purchases rebuilt with user_id FK (existing IP-keyed rows are dev test data — discarded).
--   * Sessions/email_verifications/password_resets dropped — Supabase Auth handles them.

-- ============================================================
-- DOMAIN TABLES (data layer — direct port of SQLite, with type improvements)
-- ============================================================

CREATE TABLE companies (
    id            text PRIMARY KEY,
    name          text NOT NULL,
    name_short    text,
    sector        text,
    edinet_code   text,
    is_nikkei225  boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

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

CREATE TABLE financial_data (
    id                   text PRIMARY KEY,
    company_id           text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    document_id          text REFERENCES documents(id) ON DELETE SET NULL,
    fiscal_year          text,
    fiscal_period        text,
    accounting_standard  text,
    source               text NOT NULL,
    extraction_method    text,
    data                 jsonb NOT NULL,
    extracted_at         timestamptz NOT NULL DEFAULT now(),
    verified             boolean NOT NULL DEFAULT false
);
CREATE INDEX idx_financial_data_company        ON financial_data(company_id);
CREATE INDEX idx_financial_data_company_period ON financial_data(company_id, fiscal_year DESC, fiscal_period DESC);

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

CREATE TABLE earnings_calendar (
    id             text PRIMARY KEY,
    company_id     text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    expected_date  date,
    fiscal_year    text,
    fiscal_period  text,
    confirmed      boolean NOT NULL DEFAULT false,
    source         text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, expected_date)
);
CREATE INDEX idx_calendar_date ON earnings_calendar(expected_date);

CREATE TABLE agent_runs (
    id            text PRIMARY KEY,
    company_id    text NOT NULL,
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
    search_text     text
);
CREATE INDEX idx_agent_memos_company       ON agent_memos(company_id);
CREATE INDEX idx_agent_memos_type_created  ON agent_memos(memo_type, created_at DESC);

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

-- ============================================================
-- USERS — extends Supabase auth.users with app-specific fields.
-- ============================================================

CREATE TABLE users (
    id                  uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email               text,                                                          -- denorm for joins
    name                text,
    tier                text NOT NULL DEFAULT 'free' CHECK (tier IN ('free', 'pro', 'premium')),
    role                text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    stripe_customer_id  text UNIQUE,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_users_email_lower ON users(LOWER(email));

-- Auto-create public.users row whenever auth.users gets a new entry.
CREATE OR REPLACE FUNCTION handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, auth
AS $$
BEGIN
    INSERT INTO public.users (id, email, name)
    VALUES (NEW.id, NEW.email, COALESCE(NEW.raw_user_meta_data->>'name', NULL))
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION handle_new_auth_user();

-- ============================================================
-- SAAS PLUMBING (Stripe + tier gating)
-- ============================================================

CREATE TABLE subscriptions (
    id                      text PRIMARY KEY,
    user_id                 uuid NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    stripe_subscription_id  text UNIQUE,
    status                  text NOT NULL,                                              -- active|trialing|past_due|canceled|...
    price_id                text,
    current_period_end      timestamptz,
    trial_end               timestamptz,
    cancel_at_period_end    boolean NOT NULL DEFAULT false,
    updated_at              timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_subscriptions_status ON subscriptions(status);

CREATE TABLE webhook_events (
    stripe_event_id  text PRIMARY KEY,
    type             text NOT NULL,
    received_at      timestamptz NOT NULL DEFAULT now(),
    payload          jsonb
);

CREATE TABLE usage_events (
    id           text PRIMARY KEY,
    user_id      uuid REFERENCES users(id) ON DELETE SET NULL,
    kind         text NOT NULL,                                  -- e.g. 'ai_summary', 'rapid_rating', 'deep_research'
    resource_id  text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    metadata     jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX idx_usage_user_kind_time ON usage_events(user_id, kind, created_at DESC);
CREATE INDEX idx_usage_kind_time      ON usage_events(kind, created_at DESC);

CREATE TABLE audit_log (
    id          text PRIMARY KEY,
    user_id     uuid REFERENCES users(id) ON DELETE SET NULL,
    action      text NOT NULL,
    resource    text NOT NULL,
    metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_user_time     ON audit_log(user_id, created_at DESC);
CREATE INDEX idx_audit_action_time   ON audit_log(action, created_at DESC);
CREATE INDEX idx_audit_resource      ON audit_log(resource, created_at DESC);

-- ============================================================
-- USER-OWNED FEATURES (rebuilt with user_id FK)
-- ============================================================

CREATE TABLE watchlist (
    id          text PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    company_id  text NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, company_id)
);
CREATE INDEX idx_watchlist_user ON watchlist(user_id);

CREATE TABLE premium_purchases (
    id          text PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    report_id   text NOT NULL REFERENCES premium_reports(id) ON DELETE RESTRICT,
    paid_jpy    integer NOT NULL,
    paid_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, report_id)
);
CREATE INDEX idx_premium_purchases_user ON premium_purchases(user_id);

-- ============================================================
-- PERSISTENT CHAT (per-user, per-stock chat history with replayable JSONB blocks)
-- ============================================================

CREATE TABLE chat_threads (
    id            text PRIMARY KEY,
    user_id       uuid REFERENCES users(id) ON DELETE CASCADE,
    anon_session  text,                                                                 -- for unauthenticated users (anon cookie)
    code          text NOT NULL,                                                        -- stock code, e.g. '9984'
    title         text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    archived_at   timestamptz,
    -- Enforce XOR: a thread is owned by one identity, never both.
    CONSTRAINT chat_threads_identity_xor CHECK (
        (user_id IS NOT NULL AND anon_session IS NULL)
        OR (user_id IS NULL AND anon_session IS NOT NULL)
    )
);
CREATE INDEX idx_chat_threads_user_code ON chat_threads(user_id, code) WHERE user_id IS NOT NULL;
CREATE INDEX idx_chat_threads_anon_code ON chat_threads(anon_session, code) WHERE anon_session IS NOT NULL;

CREATE TABLE chat_messages (
    id          text PRIMARY KEY,
    thread_id   text NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    role        text NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content     text,
    blocks      jsonb,                                                                  -- typed SSE event stream replay
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_chat_messages_thread_time ON chat_messages(thread_id, created_at);

-- ============================================================
-- OPS (parity dashboard + sync heartbeat)
-- ============================================================

CREATE TABLE admin_drift_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint    text NOT NULL,
    params      jsonb,
    diff        jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_drift_endpoint_created ON admin_drift_log(endpoint, created_at DESC);

CREATE TABLE sync_runs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_name    text NOT NULL,
    status      text NOT NULL CHECK (status IN ('started', 'completed', 'failed')),
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    rows_in     integer,
    rows_out    integer,
    error       text,
    metadata    jsonb
);
CREATE INDEX idx_sync_runs_job_started ON sync_runs(job_name, started_at DESC);

-- ============================================================
-- RLS — lock everything down by default; service-role bypasses.
-- Real per-user policies added in 0011_rls_policies.sql once auth is wired.
-- ============================================================

ALTER TABLE companies          ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents          ENABLE ROW LEVEL SECURITY;
ALTER TABLE financial_data     ENABLE ROW LEVEL SECURITY;
ALTER TABLE stock_prices       ENABLE ROW LEVEL SECURITY;
ALTER TABLE reports            ENABLE ROW LEVEL SECURITY;
ALTER TABLE earnings_calendar  ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_runs         ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_memos        ENABLE ROW LEVEL SECURITY;
ALTER TABLE premium_reports    ENABLE ROW LEVEL SECURITY;
ALTER TABLE users              ENABLE ROW LEVEL SECURITY;
ALTER TABLE subscriptions      ENABLE ROW LEVEL SECURITY;
ALTER TABLE webhook_events     ENABLE ROW LEVEL SECURITY;
ALTER TABLE usage_events       ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log          ENABLE ROW LEVEL SECURITY;
ALTER TABLE watchlist          ENABLE ROW LEVEL SECURITY;
ALTER TABLE premium_purchases  ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_threads       ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_messages      ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_drift_log    ENABLE ROW LEVEL SECURITY;
ALTER TABLE sync_runs          ENABLE ROW LEVEL SECURITY;
