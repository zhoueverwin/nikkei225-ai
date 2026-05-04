"""Initial schema — domain tables (Postgres port of SQLite schema) + auth/billing backbone.

Revision ID: 001_auth_billing
Revises:
Create Date: 2026-04-19

Notes:
- This is the FIRST migration. It creates all tables from scratch on Postgres.
- Pre-existing SQLite data is brought in by scripts/migrate_sqlite_to_pg.py (run AFTER this migration).
- Test rows from SQLite (1 watchlist, 2 premium_purchases, 5 ai_summary_usage — all dev IPs) are NOT ported.
  `watchlist`, `premium_purchases`, and `ai_summary_usage` are recreated here keyed by user_id instead of user_ip.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "001_auth_billing"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Domain tables (ported from pipeline/db.py SCHEMA_SQL)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE companies (
            id              TEXT PRIMARY KEY,
            name            TEXT NOT NULL,
            name_short      TEXT,
            sector          TEXT,
            edinet_code     TEXT,
            is_nikkei225    INTEGER DEFAULT 0,
            created_at      TIMESTAMPTZ DEFAULT NOW(),
            updated_at      TIMESTAMPTZ DEFAULT NOW()
        );

        CREATE TABLE documents (
            id              TEXT PRIMARY KEY,
            company_id      TEXT NOT NULL REFERENCES companies(id),
            doc_type        TEXT NOT NULL,
            fiscal_year     TEXT,
            fiscal_period   TEXT,
            title           TEXT,
            filing_date     TEXT,
            source          TEXT,
            source_doc_id   TEXT,
            pdf_path        TEXT,
            pdf_url         TEXT,
            text_content    TEXT,
            text_extracted  INTEGER DEFAULT 0,
            metadata        TEXT,
            created_at      TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE INDEX idx_documents_company ON documents(company_id);

        CREATE TABLE reports (
            id              TEXT PRIMARY KEY,
            company_id      TEXT NOT NULL REFERENCES companies(id),
            document_id     TEXT NOT NULL REFERENCES documents(id),
            tier            TEXT NOT NULL,
            report_data     TEXT,
            ai_model        TEXT,
            signal          TEXT,
            generated_at    TIMESTAMPTZ DEFAULT NOW(),
            expires_at      TIMESTAMPTZ
        );
        CREATE INDEX idx_reports_company ON reports(company_id);

        CREATE TABLE stock_prices (
            id              BIGSERIAL PRIMARY KEY,
            company_id      TEXT NOT NULL REFERENCES companies(id),
            date            TEXT NOT NULL,
            open            DOUBLE PRECISION,
            high            DOUBLE PRECISION,
            low             DOUBLE PRECISION,
            close           DOUBLE PRECISION,
            volume          BIGINT
        );
        CREATE UNIQUE INDEX idx_stock_prices_company_date
            ON stock_prices(company_id, date);

        CREATE TABLE financial_data (
            id                  TEXT PRIMARY KEY,
            company_id          TEXT NOT NULL REFERENCES companies(id),
            document_id         TEXT REFERENCES documents(id),
            fiscal_year         TEXT NOT NULL,
            fiscal_period       TEXT NOT NULL,
            accounting_standard TEXT,
            source              TEXT NOT NULL,
            extraction_method   TEXT,
            data                JSONB NOT NULL,
            extracted_at        TIMESTAMPTZ DEFAULT NOW(),
            verified            INTEGER DEFAULT 0
        );
        CREATE INDEX idx_financial_data_company ON financial_data(company_id);

        CREATE TABLE earnings_calendar (
            id              TEXT PRIMARY KEY,
            company_id      TEXT NOT NULL REFERENCES companies(id),
            expected_date   TEXT NOT NULL,
            fiscal_year     TEXT,
            fiscal_period   TEXT,
            confirmed       INTEGER DEFAULT 0,
            source          TEXT,
            created_at      TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE(company_id, expected_date)
        );
        CREATE INDEX idx_calendar_date ON earnings_calendar(expected_date);

        CREATE TABLE premium_reports (
            id              TEXT PRIMARY KEY,
            report_type     TEXT NOT NULL DEFAULT 'company',
            company_id      TEXT REFERENCES companies(id),
            sector          TEXT,
            title           TEXT NOT NULL,
            summary         TEXT,
            preview         TEXT,
            content         TEXT NOT NULL,
            price_jpy       INTEGER DEFAULT 980,
            published_at    TIMESTAMPTZ DEFAULT NOW(),
            author          TEXT DEFAULT 'AI Analyst',
            tags            TEXT,
            cover_emoji     TEXT DEFAULT '📊'
        );
        CREATE INDEX idx_premium_reports_company ON premium_reports(company_id);
        CREATE INDEX idx_premium_reports_published ON premium_reports(published_at DESC);

        CREATE TABLE agent_memos (
            id              TEXT PRIMARY KEY,
            memo_type       TEXT NOT NULL,
            company_id      TEXT,
            fiscal_period   TEXT,
            content         TEXT NOT NULL,
            parent_memo_id  TEXT,
            agent_id        TEXT NOT NULL,
            created_at      TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE INDEX idx_agent_memos_company ON agent_memos(company_id);
        CREATE INDEX idx_agent_memos_type ON agent_memos(memo_type);

        CREATE TABLE agent_runs (
            id              TEXT PRIMARY KEY,
            run_type        TEXT NOT NULL,
            company_id      TEXT,
            query           TEXT,
            status          TEXT DEFAULT 'running',
            result          TEXT,
            steps_log       TEXT,
            started_at      TIMESTAMPTZ DEFAULT NOW(),
            completed_at    TIMESTAMPTZ
        );
        """
    )

    # ------------------------------------------------------------------
    # users — extended for SaaS
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE users (
            id                  TEXT PRIMARY KEY,
            email               TEXT NOT NULL UNIQUE,
            name                TEXT,
            tier                TEXT DEFAULT 'free',
            role                TEXT DEFAULT 'user',
            auth_provider       TEXT DEFAULT 'password',
            password_hash       TEXT,
            google_sub          TEXT UNIQUE,
            email_verified_at   TIMESTAMPTZ,
            stripe_customer_id  TEXT UNIQUE,
            created_at          TIMESTAMPTZ DEFAULT NOW(),
            updated_at          TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE INDEX idx_users_email_lower ON users(LOWER(email));
        """
    )

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE sessions (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at  TIMESTAMPTZ NOT NULL,
            revoked_at  TIMESTAMPTZ,
            user_agent  TEXT,
            ip          TEXT
        );
        CREATE INDEX idx_sessions_user ON sessions(user_id);
        CREATE INDEX idx_sessions_expires ON sessions(expires_at) WHERE revoked_at IS NULL;
        """
    )

    # ------------------------------------------------------------------
    # Subscriptions (mirror of Stripe)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE subscriptions (
            id                      TEXT PRIMARY KEY,
            user_id                 TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            stripe_subscription_id  TEXT UNIQUE,
            status                  TEXT NOT NULL,
            price_id                TEXT,
            current_period_end      TIMESTAMPTZ,
            trial_end               TIMESTAMPTZ,
            cancel_at_period_end    BOOLEAN DEFAULT FALSE,
            updated_at              TIMESTAMPTZ DEFAULT NOW()
        );
        """
    )

    # ------------------------------------------------------------------
    # Usage events (replaces ai_summary_usage)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE usage_events (
            id           TEXT PRIMARY KEY,
            user_id      TEXT REFERENCES users(id) ON DELETE SET NULL,
            kind         TEXT NOT NULL,
            resource_id  TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            metadata     JSONB DEFAULT '{}'::jsonb
        );
        CREATE INDEX idx_usage_user_kind_time ON usage_events(user_id, kind, created_at DESC);
        CREATE INDEX idx_usage_kind_time ON usage_events(kind, created_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # Email verification + password reset tokens
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE email_verifications (
            token       TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at  TIMESTAMPTZ NOT NULL,
            consumed_at TIMESTAMPTZ
        );

        CREATE TABLE password_resets (
            token       TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at  TIMESTAMPTZ NOT NULL,
            consumed_at TIMESTAMPTZ
        );
        """
    )

    # ------------------------------------------------------------------
    # Stripe webhook idempotency ledger
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE webhook_events (
            stripe_event_id  TEXT PRIMARY KEY,
            type             TEXT NOT NULL,
            received_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            payload          JSONB
        );
        """
    )

    # ------------------------------------------------------------------
    # FIEA (金商法) audit log — uniform content distribution evidence
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE audit_log (
            id          TEXT PRIMARY KEY,
            user_id     TEXT REFERENCES users(id) ON DELETE SET NULL,
            action      TEXT NOT NULL,
            resource    TEXT NOT NULL,
            metadata    JSONB DEFAULT '{}'::jsonb,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_audit_user_time ON audit_log(user_id, created_at DESC);
        CREATE INDEX idx_audit_action_time ON audit_log(action, created_at DESC);
        CREATE INDEX idx_audit_resource ON audit_log(resource, created_at DESC);
        """
    )

    # ------------------------------------------------------------------
    # watchlist + premium_purchases — recreated with user_id FK
    # (test-only rows from SQLite are NOT ported — keyed by dev IPs)
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE watchlist (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            company_id  TEXT NOT NULL REFERENCES companies(id),
            created_at  TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE(user_id, company_id)
        );
        CREATE INDEX idx_watchlist_user ON watchlist(user_id);

        -- Retained for historical compatibility; /api/premium/{id}/unlock is deprecated.
        -- Subscription is the new paywall. This table may be dropped in a future migration.
        CREATE TABLE premium_purchases (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            report_id   TEXT NOT NULL REFERENCES premium_reports(id),
            paid_jpy    INTEGER NOT NULL,
            paid_at     TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE(user_id, report_id)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS premium_purchases CASCADE;
        DROP TABLE IF EXISTS watchlist CASCADE;
        DROP TABLE IF EXISTS audit_log CASCADE;
        DROP TABLE IF EXISTS webhook_events CASCADE;
        DROP TABLE IF EXISTS password_resets CASCADE;
        DROP TABLE IF EXISTS email_verifications CASCADE;
        DROP TABLE IF EXISTS usage_events CASCADE;
        DROP TABLE IF EXISTS subscriptions CASCADE;
        DROP TABLE IF EXISTS sessions CASCADE;
        DROP TABLE IF EXISTS users CASCADE;
        DROP TABLE IF EXISTS agent_runs CASCADE;
        DROP TABLE IF EXISTS agent_memos CASCADE;
        DROP TABLE IF EXISTS premium_reports CASCADE;
        DROP TABLE IF EXISTS earnings_calendar CASCADE;
        DROP TABLE IF EXISTS financial_data CASCADE;
        DROP TABLE IF EXISTS stock_prices CASCADE;
        DROP TABLE IF EXISTS reports CASCADE;
        DROP TABLE IF EXISTS documents CASCADE;
        DROP TABLE IF EXISTS companies CASCADE;
        """
    )
