"""
Document catalog — wraps pipeline/db.py document queries into typed catalog entries.

Provides compact document listings for injection into agent prompts.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure project root is on sys.path for pipeline imports
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from pipeline.db import get_connection, get_document


# ---------------------------------------------------------------------------
# Catalog queries
# ---------------------------------------------------------------------------

def get_catalog_for_company(
    code: str,
    doc_types: list[str] | None = None,
) -> list[dict]:
    """Query the documents table for all docs matching a company code.

    Args:
        code: Company ticker (e.g. "9984").
        doc_types: Optional filter on doc_type values (e.g. ["kessan_tanshin", "yuho"]).

    Returns:
        List of catalog entry dicts with keys:
        index_number, company_id, doc_type, title, filing_date, summary.
    """
    conn = get_connection()
    try:
        if doc_types:
            placeholders = ",".join("?" for _ in doc_types)
            rows = conn.execute(
                f"""SELECT id, company_id, doc_type, title, filing_date
                    FROM documents
                    WHERE company_id = ? AND doc_type IN ({placeholders})
                    ORDER BY filing_date DESC""",
                [code] + list(doc_types),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id, company_id, doc_type, title, filing_date
                   FROM documents
                   WHERE company_id = ?
                   ORDER BY filing_date DESC""",
                (code,),
            ).fetchall()

        entries = []
        for idx, row in enumerate(rows, start=1):
            d = dict(row)
            title = d.get("title") or ""
            entries.append({
                "index_number": idx,
                "doc_id": d["id"],
                "company_id": d["company_id"],
                "doc_type": d["doc_type"],
                "title": title,
                "filing_date": d.get("filing_date") or "",
                "summary": title[:100],
            })
        return entries
    finally:
        conn.close()


def get_document_content(doc_id: str) -> dict | None:
    """Return full document row from the documents table.

    Args:
        doc_id: Document UUID.

    Returns:
        Full document dict or None.
    """
    conn = get_connection()
    try:
        return get_document(conn, doc_id)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Formatting for prompt injection
# ---------------------------------------------------------------------------

def format_catalog_listing(entries: list[dict]) -> str:
    """Format catalog entries as a compact listing for agent prompts.

    Each line:  #1 | company_id | doc_type | summary

    Args:
        entries: List of catalog entry dicts from get_catalog_for_company.

    Returns:
        Multi-line string, one entry per line.
    """
    if not entries:
        return "(No documents found)"

    lines: list[str] = []
    for e in entries:
        idx = e.get("index_number", "?")
        company_id = e.get("company_id", "")
        doc_type = e.get("doc_type", "")
        summary = e.get("summary", "")
        filing_date = e.get("filing_date", "")
        line = f"#{idx} | {company_id} | {doc_type} | {filing_date} | {summary}"
        lines.append(line)

    return "\n".join(lines)
