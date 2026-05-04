"""One-shot SQLite → Postgres data port.

Run AFTER `alembic upgrade head` (which creates the Postgres schema).
Idempotent: uses ON CONFLICT DO NOTHING so reruns are safe.

Skipped tables (test-only with IP-based keys — schema recreated with user_id FK):
- watchlist          (1 row, dev IP)
- premium_purchases  (2 rows, dev IP)
- ai_summary_usage   (5 rows, dev IP)

Skipped (populated by migration 002):
- users

Usage:
    python scripts/migrate_sqlite_to_pg.py
    python scripts/migrate_sqlite_to_pg.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

# Make project root importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg  # noqa: E402

from config import DATABASE_URL, DB_PATH  # noqa: E402

PSYCOPG_URL = DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)

# Table → (columns, JSONB columns that need casting)
TABLES: list[tuple[str, list[str], set[str]]] = [
    ("companies", [
        "id", "name", "name_short", "sector", "edinet_code",
        "is_nikkei225", "created_at", "updated_at",
    ], set()),
    ("documents", [
        "id", "company_id", "doc_type", "fiscal_year", "fiscal_period", "title",
        "filing_date", "source", "source_doc_id", "pdf_path", "pdf_url",
        "text_content", "text_extracted", "metadata", "created_at",
    ], set()),
    ("reports", [
        "id", "company_id", "document_id", "tier", "report_data",
        "ai_model", "signal", "generated_at", "expires_at",
    ], set()),
    ("stock_prices", [
        "company_id", "date", "open", "high", "low", "close", "volume",
    ], set()),
    ("financial_data", [
        "id", "company_id", "document_id", "fiscal_year", "fiscal_period",
        "accounting_standard", "source", "extraction_method", "data",
        "extracted_at", "verified",
    ], {"data"}),
    ("earnings_calendar", [
        "id", "company_id", "expected_date", "fiscal_year", "fiscal_period",
        "confirmed", "source", "created_at",
    ], set()),
    ("premium_reports", [
        "id", "report_type", "company_id", "sector", "title", "summary",
        "preview", "content", "price_jpy", "published_at", "author", "tags",
        "cover_emoji",
    ], set()),
    ("agent_memos", [
        "id", "memo_type", "company_id", "fiscal_period", "content",
        "parent_memo_id", "agent_id", "created_at",
    ], set()),
    ("agent_runs", [
        "id", "run_type", "company_id", "query", "status", "result",
        "steps_log", "started_at", "completed_at",
    ], set()),
]

# stock_prices has no id PK in the new schema (BIGSERIAL), and unique constraint on (company_id, date).
# Use the UNIQUE index for ON CONFLICT.
CONFLICT_TARGETS: dict[str, str] = {
    "stock_prices": "(company_id, date)",
    "earnings_calendar": "(company_id, expected_date)",
}


_BAD_TS_LITERALS = {"(datetime('now'))", "CURRENT_TIMESTAMP", "datetime('now')"}


def _coerce(val, col: str, is_jsonb: bool):
    if val is None:
        return None
    if is_jsonb:
        if isinstance(val, (dict, list)):
            return json.dumps(val, ensure_ascii=False)
        return val  # already a JSON string
    # Timestamp-ish columns: strip SQLite default literals so Postgres default fires.
    if isinstance(val, str) and val in _BAD_TS_LITERALS:
        return None
    return val


def port_table(sqlite_conn: sqlite3.Connection, pg_conn, name: str,
               cols: list[str], jsonb_cols: set[str], dry_run: bool) -> int:
    cur_s = sqlite_conn.cursor()
    col_list = ", ".join(cols)
    rows = cur_s.execute(f"SELECT {col_list} FROM {name}").fetchall()
    if not rows:
        print(f"  {name}: 0 rows — skipping")
        return 0

    placeholders = ", ".join(
        f"%s::jsonb" if c in jsonb_cols else "%s" for c in cols
    )
    conflict = CONFLICT_TARGETS.get(name, "(id)")
    sql = (
        f"INSERT INTO {name} ({col_list}) "
        f"VALUES ({placeholders}) "
        f"ON CONFLICT {conflict} DO NOTHING"
    )

    if dry_run:
        print(f"  {name}: would insert {len(rows)} rows")
        return 0

    inserted = 0
    with pg_conn.cursor() as cur_p:
        batch: list[tuple] = []
        for row in rows:
            out = tuple(_coerce(row[i], cols[i], cols[i] in jsonb_cols) for i in range(len(cols)))
            batch.append(out)
            if len(batch) >= 500:
                cur_p.executemany(sql, batch)
                inserted += len(batch)
                batch.clear()
        if batch:
            cur_p.executemany(sql, batch)
            inserted += len(batch)
    pg_conn.commit()
    print(f"  {name}: inserted up to {inserted} rows (ON CONFLICT DO NOTHING)")
    return inserted


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not DB_PATH.exists():
        print(f"ERROR: SQLite DB not found at {DB_PATH}", file=sys.stderr)
        return 1

    print(f"Source SQLite: {DB_PATH}")
    print(f"Target Postgres: {DATABASE_URL}")
    print(f"Dry-run: {args.dry_run}")
    print()

    sqlite_conn = sqlite3.connect(str(DB_PATH))
    sqlite_conn.row_factory = sqlite3.Row

    pg_conn = psycopg.connect(PSYCOPG_URL, autocommit=False)

    total = 0
    try:
        for name, cols, jsonb_cols in TABLES:
            total += port_table(sqlite_conn, pg_conn, name, cols, jsonb_cols, args.dry_run)
    finally:
        sqlite_conn.close()
        pg_conn.close()

    print()
    print(f"Done. {total} rows inserted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
