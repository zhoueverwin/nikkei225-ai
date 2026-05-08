#!/usr/bin/env python3
"""Bulk import: SQLite → Supabase Postgres via session pooler.

Idempotent: skips tables that already have rows in target.
Streaming COPY: handles 1.4M stock_prices rows without OOM.

Usage:
    python migrations/bulk_import.py                  # all tables
    python migrations/bulk_import.py --table reports  # one table
    python migrations/bulk_import.py --reset          # TRUNCATE first
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")

SQLITE_DB = ROOT / "data" / "nikkei225ai.db"
PG_URL = os.environ["SUPABASE_DB_URL"]

# Dependency order: parents before children for FK satisfaction.
# User-keyed tables (watchlist, premium_purchases, users, ai_summary_usage) skipped:
# they're rebuilt in Path B keyed by uuid → auth.users(id). Old IP-keyed test data discarded.
TABLES = [
    "companies",
    "documents",
    "financial_data",
    "stock_prices",
    "reports",
    "earnings_calendar",
    "agent_runs",
    "agent_memos",
    "premium_reports",
]

# Path A — alembic schema. Booleans stored as INTEGER (matching SQLite shape).
# No conversion needed — alembic uses INT for is_nikkei225, text_extracted, verified, confirmed.
BOOLEAN_COLUMNS: dict[str, set[str]] = {}

# stock_prices is BIGSERIAL in alembic; let it auto-generate.
SKIP_COLUMNS = {
    "stock_prices": {"id"},
}

# Path A keeps alembic's TEXT date columns — no conversion needed (placeholders
# like "未定_Undecided" pass through as text).
DATE_COLUMNS: dict[str, set[str]] = {}

# Custom ORDER BY for FK ordering
ORDER_BY = {
    # Load NULL parents first; created_at ASC for deterministic order
    "agent_memos": "(parent_memo_id IS NOT NULL), created_at",
}

BATCH_SIZE = {
    "stock_prices": 20000,   # narrow rows, big batches
    "documents": 200,        # wide rows (text_content), small batches
    "financial_data": 500,
    "reports": 500,
}
DEFAULT_BATCH = 5000


def get_sqlite_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    cur = conn.execute(f"PRAGMA table_info({table})")
    return [row[1] for row in cur.fetchall()]


def transform(val, col: str, table: str):
    if val is None:
        return None
    if col in BOOLEAN_COLUMNS.get(table, set()):
        return "true" if int(val) == 1 else "false"
    if col in DATE_COLUMNS.get(table, set()):
        sval = str(val)
        if not _DATE_RE.match(sval):
            return None
    return str(val)


def import_table(sqlite_conn, pg_conn, table: str) -> int:
    pg_cur = pg_conn.cursor()
    pg_cur.execute(f"SELECT count(*) FROM {table}")
    existing = pg_cur.fetchone()[0]
    if existing > 0:
        print(f"  [skip] {table}: already has {existing:,} rows")
        return existing

    sqlite_cols = get_sqlite_columns(sqlite_conn, table)
    skip = SKIP_COLUMNS.get(table, set())
    cols = [c for c in sqlite_cols if c not in skip]
    cols_quoted = ",".join(f'"{c}"' for c in cols)

    order = ORDER_BY.get(table, "")
    order_sql = f" ORDER BY {order}" if order else ""
    select_sql = f'SELECT {",".join(f"`{c}`" for c in cols)} FROM {table}{order_sql}'

    sqlite_cur = sqlite_conn.execute(select_sql)
    batch_size = BATCH_SIZE.get(table, DEFAULT_BATCH)
    total = 0
    start = time.time()

    while True:
        rows = sqlite_cur.fetchmany(batch_size)
        if not rows:
            break

        buf = io.StringIO()
        writer = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        for row in rows:
            writer.writerow([transform(v, cols[i], table) for i, v in enumerate(row)])
        buf.seek(0)

        copy_sql = f"COPY {table} ({cols_quoted}) FROM STDIN WITH (FORMAT CSV, NULL '')"
        pg_cur.copy_expert(copy_sql, buf)
        total += len(rows)

        elapsed = time.time() - start
        rate = total / elapsed if elapsed > 0 else 0
        print(f"  {table}: {total:>10,} rows  ({rate:>8,.0f}/s)", end="\r", flush=True)

    pg_conn.commit()
    print(f"  {table}: {total:>10,} rows  ({time.time()-start:.1f}s)" + " " * 20)
    return total


def verify_counts(sqlite_conn, pg_conn) -> bool:
    print("\n=== row count verification ===")
    pg_cur = pg_conn.cursor()
    all_ok = True
    for t in TABLES:
        sqlite_n = sqlite_conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        pg_cur.execute(f"SELECT count(*) FROM {t}")
        pg_n = pg_cur.fetchone()[0]
        ok = sqlite_n == pg_n
        all_ok &= ok
        flag = "✓" if ok else "✗"
        print(f"  {flag} {t}: sqlite={sqlite_n:,} pg={pg_n:,}")
    return all_ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--table")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    print(f"Source: {SQLITE_DB}")
    print(f"Target: {urlparse(PG_URL).hostname}\n")

    sqlite_conn = sqlite3.connect(str(SQLITE_DB))
    pg_conn = psycopg2.connect(PG_URL)
    pg_conn.autocommit = False

    if args.verify_only:
        verify_counts(sqlite_conn, pg_conn)
        return

    if args.reset:
        with pg_conn.cursor() as cur:
            for t in reversed(TABLES):
                cur.execute(f"TRUNCATE TABLE {t} CASCADE")
            pg_conn.commit()
        print("All target tables truncated.\n")

    tables = [args.table] if args.table else TABLES
    grand_total = 0
    overall_start = time.time()

    for t in tables:
        try:
            grand_total += import_table(sqlite_conn, pg_conn, t)
        except Exception as e:
            pg_conn.rollback()
            print(f"\n[FAIL] {t}: {e}")
            sys.exit(1)

    print(f"\nDone. {grand_total:,} rows in {time.time()-overall_start:.1f}s")
    verify_counts(sqlite_conn, pg_conn)
    sqlite_conn.close()
    pg_conn.close()


if __name__ == "__main__":
    main()
