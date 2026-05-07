#!/usr/bin/env python3
"""Re-parse already-downloaded 決算短信 PDFs against the current parser.

Run this after improving pipeline/kessan_parser.py. Walks the documents
table, finds every kessan_tanshin row whose PDF exists locally, and
re-extracts financial_data from it. No network calls, no TDnet hits.

Usage:
    # Re-extract every kessan ever filed (slow — ~1000 PDFs)
    python scripts/reextract_kessan.py

    # Just recent ones (last 90 days)
    python scripts/reextract_kessan.py --days 90

    # One company
    python scripts/reextract_kessan.py --code 8058

    # Only filings of a given fiscal_period (Q1 / Q2 / Q3 / Full Year)
    python scripts/reextract_kessan.py --period "Full Year"
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.db import get_connection
from pipeline.extract import extract_financial_data


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--code", help="Single company code (e.g. 8058)")
    p.add_argument("--days", type=int, help="Only docs filed in the last N days")
    p.add_argument("--period", help="Filter to fiscal_period (Q1 / Q2 / Q3 / Full Year)")
    p.add_argument("--use-claude", action="store_true", help="Also re-run Claude segment extraction")
    args = p.parse_args()

    where = [
        "d.doc_type = 'kessan_tanshin'",
        "d.pdf_path IS NOT NULL",
        # Skip supplementary PDFs (補足資料 / 決算説明資料) — same fiscal_year +
        # fiscal_period as the main filing, but no standard table layout, so
        # they would overwrite good extractions with None on upsert.
        "d.title NOT LIKE '%補足資料%'",
        "d.title NOT LIKE '%説明資料%'",
        "d.title NOT LIKE '%説明会%'",
    ]
    params: list = []
    if args.code:
        where.append("d.company_id = ?"); params.append(args.code)
    if args.days:
        where.append(f"d.filing_date >= date('now', '-{int(args.days)} days')")
    if args.period:
        where.append("d.fiscal_period = ?"); params.append(args.period)

    sql = f"""
        SELECT d.company_id, d.id AS doc_id, d.filing_date, d.title, d.pdf_path
        FROM documents d
        WHERE {' AND '.join(where)}
        ORDER BY d.filing_date DESC
    """

    conn = get_connection()
    rows = conn.execute(sql, params).fetchall()
    conn.close()

    print(f"Re-extracting {len(rows)} kessan filings...")
    ok = fail = missing = 0
    for i, r in enumerate(rows, 1):
        code = r["company_id"]
        pdf_path = r["pdf_path"]
        if not pdf_path or not os.path.exists(pdf_path):
            missing += 1
            continue
        try:
            fd = extract_financial_data(
                code,
                pdf_path=pdf_path,
                document_id=r["doc_id"],
                use_claude=bool(args.use_claude),
                force=True,
            )
            if fd:
                ok += 1
                ps = (fd.per_share.model_dump() if fd.per_share else {})
                if i % 25 == 0 or args.code:
                    print(
                        f"[{i:4d}/{len(rows)}] {code} {r['filing_date']} "
                        f"({r['fiscal_period'] if 'fiscal_period' in r.keys() else ''}) ✓ "
                        f"div={ps.get('dps_annual')}/{ps.get('dps_annual_forecast')}",
                        flush=True,
                    )
        except Exception as e:
            fail += 1
            print(f"[{i:4d}/{len(rows)}] {code} ✗ {type(e).__name__}: {e}", flush=True)

    print()
    print(f"=== Done: {ok} ok / {fail} fail / {missing} missing PDFs (total {len(rows)}) ===")


if __name__ == "__main__":
    main()
