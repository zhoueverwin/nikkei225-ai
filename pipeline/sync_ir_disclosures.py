"""
Sync all IR disclosures (not just 決算短信) for Nikkei 225 companies.

Captures: 業績修正, 自社株買い, 配当修正, M&A, 増資, 株式分割, 業務提携, IR資料

These are stored in the existing `documents` table with doc_type matching the
classification key (e.g. 'forecast_revision', 'buyback', etc.).
"""

import time
from uuid import uuid4

from tdnet_kessan_scraper import (
    fetch_company_disclosures,
    filter_ir_disclosures,
    DISCLOSURE_TYPES,
)
from pipeline.db import get_connection
from nikkei225_list import NIKKEI225_STOCKS


def sync_ir_for_company(code: str, conn) -> dict:
    """Sync all IR disclosure types for a single company. Returns count by type."""
    try:
        disclosures = fetch_company_disclosures(code)
    except Exception as e:
        print(f"  {code} fetch error: {e}")
        return {}

    # Filter to all IR types except 決算短信 (already handled separately)
    types_to_sync = [k for k in DISCLOSURE_TYPES.keys() if k != "kessan_tanshin"]
    classified = filter_ir_disclosures(disclosures, types=types_to_sync)

    counts = {}
    for disclosure, type_key in classified:
        # Skip if already in DB
        existing = conn.execute(
            """SELECT id FROM documents WHERE company_id = ? AND doc_type = ?
                 AND title = ? AND filing_date = ?""",
            (code, type_key, disclosure.title, disclosure.date),
        ).fetchone()
        if existing:
            continue

        # Insert
        conn.execute(
            """INSERT INTO documents
               (id, company_id, doc_type, title, filing_date, source, source_doc_id,
                pdf_url, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(uuid4()), code, type_key, disclosure.title, disclosure.date,
                "tdnet_ir", disclosure.doc_id or "",
                disclosure.pdf_url or "",
                None,  # metadata can be filled later (e.g., AI analysis)
            ),
        )
        counts[type_key] = counts.get(type_key, 0) + 1

    if counts:
        conn.commit()
    return counts


def sync_all_ir(top_n: int = 50, sleep_between: float = 1.0):
    """Sync IR disclosures for top N Nikkei 225 companies."""
    target_codes = [c for c, _, _ in NIKKEI225_STOCKS[:top_n]]

    conn = get_connection()
    total_by_type = {}
    processed = 0

    for code in target_codes:
        comp = conn.execute("SELECT name FROM companies WHERE id = ?", (code,)).fetchone()
        if not comp:
            continue

        counts = sync_ir_for_company(code, conn)
        if counts:
            summary = ", ".join(f"{DISCLOSURE_TYPES[k]['label']}:{v}" for k, v in counts.items())
            print(f"  {code} {comp['name'][:14]:14s} | {summary}")
            for k, v in counts.items():
                total_by_type[k] = total_by_type.get(k, 0) + v
        processed += 1
        time.sleep(sleep_between)

    conn.close()
    print(f"\nProcessed {processed} companies")
    print("Total new IR disclosures by type:")
    for k, v in sorted(total_by_type.items(), key=lambda x: -x[1]):
        print(f"  {DISCLOSURE_TYPES[k]['icon']} {DISCLOSURE_TYPES[k]['label']:14s}: {v}")
    return total_by_type


if __name__ == "__main__":
    sync_all_ir(top_n=50)
