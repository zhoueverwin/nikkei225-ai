"""
Database access layer.

Backend is selected by the DB_BACKEND env var:
  - "sqlite"   (default)  → local data/nikkei225ai.db
  - "postgres"            → Supabase (via DATABASE_URL), through a sqlite3-compatible wrapper

The Postgres wrapper translates SQLite SQL on the fly (?-placeholders, datetime('now'))
and normalises values back to SQLite-shaped types (timestamps as strings, JSONB as JSON
text), so the rest of this module's functions work identically on both backends.
"""

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from config import DB_PATH

DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite").lower()


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_connection(db_path: Path = None):
    if DB_BACKEND == "postgres":
        from config import DATABASE_URL  # local import: only needed when on Postgres
        from pipeline._compat_pg import connect

        # psycopg accepts the raw DSN; SQLAlchemy's `+psycopg` driver hint must be stripped.
        dsn = DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)
        return connect(dsn)

    # Default: SQLite
    path = str(db_path or DB_PATH)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def _now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---------------------------------------------------------------------------
# Schema — create tables if they don't exist
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS companies (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    name_short      TEXT,
    sector          TEXT,
    edinet_code     TEXT,
    is_nikkei225    INTEGER DEFAULT 0,
    created_at      TEXT DEFAULT (datetime('now')),
    updated_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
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
    created_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reports (
    id              TEXT PRIMARY KEY,
    company_id      TEXT NOT NULL REFERENCES companies(id),
    document_id     TEXT NOT NULL REFERENCES documents(id),
    tier            TEXT NOT NULL,
    report_data     TEXT,
    ai_model        TEXT,
    signal          TEXT,
    generated_at    TEXT DEFAULT (datetime('now')),
    expires_at      TEXT
);

CREATE TABLE IF NOT EXISTS stock_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id      TEXT NOT NULL REFERENCES companies(id),
    date            TEXT NOT NULL,
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    volume          INTEGER
);

CREATE TABLE IF NOT EXISTS financial_data (
    id                  TEXT PRIMARY KEY,
    company_id          TEXT NOT NULL REFERENCES companies(id),
    document_id         TEXT REFERENCES documents(id),
    fiscal_year         TEXT NOT NULL,
    fiscal_period       TEXT NOT NULL,
    accounting_standard TEXT,
    source              TEXT NOT NULL,
    extraction_method   TEXT,
    data                TEXT NOT NULL,
    extracted_at        TEXT DEFAULT (datetime('now')),
    verified            INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS users (
    id                  TEXT PRIMARY KEY,
    email               TEXT NOT NULL UNIQUE,
    name                TEXT,
    tier                TEXT DEFAULT 'free',
    stripe_customer_id  TEXT,
    created_at          TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS watchlist (
    id              TEXT PRIMARY KEY,
    user_ip         TEXT NOT NULL,
    company_id      TEXT NOT NULL REFERENCES companies(id),
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(user_ip, company_id)
);

CREATE TABLE IF NOT EXISTS earnings_calendar (
    id              TEXT PRIMARY KEY,
    company_id      TEXT NOT NULL REFERENCES companies(id),
    expected_date   TEXT NOT NULL,
    fiscal_year     TEXT,
    fiscal_period   TEXT,
    confirmed       INTEGER DEFAULT 0,
    source          TEXT,
    created_at      TEXT DEFAULT (datetime('now')),
    UNIQUE(company_id, expected_date)
);

CREATE TABLE IF NOT EXISTS premium_reports (
    id              TEXT PRIMARY KEY,
    report_type     TEXT NOT NULL DEFAULT 'company',  -- 'company' | 'industry' | 'macro' | 'theme'
    company_id      TEXT REFERENCES companies(id),     -- null for industry/macro reports
    sector          TEXT,                              -- for industry reports
    title           TEXT NOT NULL,
    summary         TEXT,
    preview         TEXT,
    content         TEXT NOT NULL,
    price_jpy       INTEGER DEFAULT 980,
    published_at    TEXT DEFAULT (datetime('now')),
    author          TEXT DEFAULT 'AI Analyst',
    tags            TEXT,
    cover_emoji     TEXT DEFAULT '📊'
);

CREATE TABLE IF NOT EXISTS ai_summary_usage (
    id              TEXT PRIMARY KEY,
    user_ip         TEXT NOT NULL,
    disclosure_id   TEXT NOT NULL,
    used_at         TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_summary_ip_date ON ai_summary_usage(user_ip, used_at);

CREATE TABLE IF NOT EXISTS premium_purchases (
    id              TEXT PRIMARY KEY,
    user_ip         TEXT NOT NULL,
    report_id       TEXT NOT NULL REFERENCES premium_reports(id),
    paid_jpy        INTEGER NOT NULL,
    paid_at         TEXT DEFAULT (datetime('now')),
    UNIQUE(user_ip, report_id)
);

CREATE INDEX IF NOT EXISTS idx_premium_reports_company ON premium_reports(company_id);
CREATE INDEX IF NOT EXISTS idx_premium_reports_published ON premium_reports(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_premium_purchases_ip ON premium_purchases(user_ip);

CREATE INDEX IF NOT EXISTS idx_watchlist_ip ON watchlist(user_ip);
CREATE INDEX IF NOT EXISTS idx_calendar_date ON earnings_calendar(expected_date);

CREATE TABLE IF NOT EXISTS agent_memos (
    id              TEXT PRIMARY KEY,
    memo_type       TEXT,
    company_id      TEXT NOT NULL,
    fiscal_period   TEXT,
    content         TEXT NOT NULL,
    parent_memo_id  TEXT,
    agent_id        TEXT,
    created_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_memos_company ON agent_memos(company_id);

CREATE TABLE IF NOT EXISTS agent_runs (
    id              TEXT PRIMARY KEY,
    run_type        TEXT,
    company_id      TEXT NOT NULL,
    query           TEXT,
    status          TEXT NOT NULL,
    agent           TEXT NOT NULL DEFAULT 'unknown',
    result          TEXT,
    started_at      TEXT,
    finished_at     TEXT,
    completed_at    TEXT,
    output          TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_company ON agent_runs(company_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_prices_company_date
    ON stock_prices(company_id, date);

CREATE INDEX IF NOT EXISTS idx_documents_company
    ON documents(company_id);

CREATE INDEX IF NOT EXISTS idx_reports_company
    ON reports(company_id);

CREATE INDEX IF NOT EXISTS idx_financial_data_company
    ON financial_data(company_id);
"""


def init_db(db_path: Path = None):
    """Create all tables if they don't exist.

    No-op on Postgres — schema is managed by alembic (`alembic upgrade head`).
    """
    if DB_BACKEND == "postgres":
        return
    conn = get_connection(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.close()


# ---------------------------------------------------------------------------
# Companies
# ---------------------------------------------------------------------------

def upsert_company(conn: sqlite3.Connection, code: str, name: str,
                   sector: str = None, name_short: str = None,
                   edinet_code: str = None):
    conn.execute(
        """INSERT INTO companies (id, name, name_short, sector, edinet_code, is_nikkei225)
           VALUES (?, ?, ?, ?, ?, 1)
           ON CONFLICT(id) DO UPDATE SET
               name = excluded.name,
               sector = COALESCE(excluded.sector, companies.sector),
               name_short = COALESCE(excluded.name_short, companies.name_short),
               edinet_code = COALESCE(excluded.edinet_code, companies.edinet_code),
               is_nikkei225 = 1,
               updated_at = datetime('now')""",
        (code, name, name_short, sector, edinet_code),
    )


def get_company(conn: sqlite3.Connection, code: str) -> dict | None:
    row = conn.execute("SELECT * FROM companies WHERE id = ?", (code,)).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

def insert_document(conn: sqlite3.Connection, *,
                    company_id: str, doc_type: str, fiscal_year: str = None,
                    fiscal_period: str = None, title: str = None,
                    filing_date: str = None, source: str = None,
                    source_doc_id: str = None, pdf_path: str = None,
                    pdf_url: str = None) -> str:
    doc_id = str(uuid4())
    conn.execute(
        """INSERT INTO documents
           (id, company_id, doc_type, fiscal_year, fiscal_period, title,
            filing_date, source, source_doc_id, pdf_path, pdf_url)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (doc_id, company_id, doc_type, fiscal_year, fiscal_period, title,
         filing_date, source, source_doc_id, pdf_path, pdf_url),
    )
    return doc_id


def get_latest_document(conn: sqlite3.Connection, company_id: str,
                        doc_type: str = "kessan_tanshin") -> dict | None:
    rows = conn.execute(
        """SELECT * FROM documents
           WHERE company_id = ? AND doc_type = ?
           ORDER BY filing_date DESC LIMIT 5""",
        (company_id, doc_type),
    ).fetchall()
    # Prefer documents with absolute, existing PDF paths
    for row in rows:
        d = dict(row)
        if d.get("pdf_path") and Path(d["pdf_path"]).exists():
            return d
    # Fallback to first result
    return dict(rows[0]) if rows else None


def get_document(conn: sqlite3.Connection, doc_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def get_documents_for_company(conn: sqlite3.Connection, company_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM documents WHERE company_id = ? ORDER BY filing_date DESC",
        (company_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def find_document_by_source(conn: sqlite3.Connection, source_doc_id: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM documents WHERE source_doc_id = ?", (source_doc_id,)
    ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Financial Data
# ---------------------------------------------------------------------------

def upsert_financial_data(conn: sqlite3.Connection, *,
                          company_id: str, document_id: str = None,
                          fiscal_year: str, fiscal_period: str,
                          accounting_standard: str = None,
                          source: str, extraction_method: str = None,
                          data: dict) -> str:
    # Check for existing
    row = conn.execute(
        """SELECT id FROM financial_data
           WHERE company_id = ? AND fiscal_year = ? AND fiscal_period = ?""",
        (company_id, fiscal_year, fiscal_period),
    ).fetchone()

    data_json = json.dumps(data, ensure_ascii=False)

    if row:
        fd_id = row["id"]
        conn.execute(
            """UPDATE financial_data SET
                document_id = COALESCE(?, document_id),
                accounting_standard = COALESCE(?, accounting_standard),
                source = ?, extraction_method = ?, data = ?,
                extracted_at = datetime('now')
               WHERE id = ?""",
            (document_id, accounting_standard, source, extraction_method, data_json, fd_id),
        )
        return fd_id
    else:
        fd_id = str(uuid4())
        conn.execute(
            """INSERT INTO financial_data
               (id, company_id, document_id, fiscal_year, fiscal_period,
                accounting_standard, source, extraction_method, data)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (fd_id, company_id, document_id, fiscal_year, fiscal_period,
             accounting_standard, source, extraction_method, data_json),
        )
        return fd_id


def get_financial_data(conn: sqlite3.Connection, company_id: str,
                       fiscal_year: str = None, fiscal_period: str = None) -> dict | None:
    if fiscal_year and fiscal_period:
        row = conn.execute(
            """SELECT * FROM financial_data
               WHERE company_id = ? AND fiscal_year = ? AND fiscal_period = ?""",
            (company_id, fiscal_year, fiscal_period),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT * FROM financial_data
               WHERE company_id = ? ORDER BY extracted_at DESC LIMIT 1""",
            (company_id,),
        ).fetchone()
    if row:
        d = dict(row)
        d["data"] = json.loads(d["data"])
        return d
    return None


def get_financial_history(conn: sqlite3.Connection, company_id: str,
                          limit: int = 10) -> list[dict]:
    rows = conn.execute(
        """SELECT * FROM financial_data
           WHERE company_id = ?
           ORDER BY fiscal_year DESC, fiscal_period DESC
           LIMIT ?""",
        (company_id, limit),
    ).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["data"] = json.loads(d["data"])
        result.append(d)
    return result


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def insert_report(conn: sqlite3.Connection, *,
                  company_id: str, document_id: str, tier: str,
                  report_data: dict, ai_model: str = None,
                  signal: str = None) -> str:
    report_id = str(uuid4())
    conn.execute(
        """INSERT INTO reports
           (id, company_id, document_id, tier, report_data, ai_model, signal)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (report_id, company_id, document_id, tier,
         json.dumps(report_data, ensure_ascii=False), ai_model, signal),
    )
    return report_id


def get_latest_report(conn: sqlite3.Connection, company_id: str,
                      tier: str = "free") -> dict | None:
    row = conn.execute(
        """SELECT * FROM reports
           WHERE company_id = ? AND tier = ?
           ORDER BY generated_at DESC LIMIT 1""",
        (company_id, tier),
    ).fetchone()
    if row:
        d = dict(row)
        d["report_data"] = json.loads(d["report_data"]) if d["report_data"] else {}
        return d
    return None


# ---------------------------------------------------------------------------
# Stock Prices
# ---------------------------------------------------------------------------

def upsert_stock_price(conn: sqlite3.Connection, *,
                       company_id: str, date: str,
                       open: float, high: float, low: float,
                       close: float, volume: int = None):
    conn.execute(
        """INSERT INTO stock_prices (company_id, date, open, high, low, close, volume)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(company_id, date) DO UPDATE SET
               open = excluded.open, high = excluded.high,
               low = excluded.low, close = excluded.close,
               volume = excluded.volume""",
        (company_id, date, open, high, low, close, volume),
    )


def get_stock_prices(conn: sqlite3.Connection, company_id: str,
                     days: int = 90) -> list[dict]:
    rows = conn.execute(
        """SELECT * FROM stock_prices
           WHERE company_id = ?
           ORDER BY date DESC LIMIT ?""",
        (company_id, days),
    ).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------------------------------------------------------------------------
# Seed companies from nikkei225_list
# ---------------------------------------------------------------------------

def seed_companies(conn: sqlite3.Connection):
    """Insert all 225 companies from nikkei225_list.py."""
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from nikkei225_list import NIKKEI225_STOCKS

    count = 0
    for code, name, sector in NIKKEI225_STOCKS:
        upsert_company(conn, code, name, sector=sector)
        count += 1
    conn.commit()
    print(f"  Seeded {count} companies")
