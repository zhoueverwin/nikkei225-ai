#!/usr/bin/env python3
"""Backfill segment-level revenue + op profit into financial_data.data.segments.

For each Nikkei 225 company, find the latest yuho submission in ``documents``,
run ``parse_xbrl_segments.parse_segments_from_submission`` on its folder, and
merge the result into the corresponding ``financial_data`` row's JSON blob
under the ``segments`` key.

Idempotent — rerun safely. Skips companies already populated unless ``--force``.

Usage:
    python scripts/backfill_segments.py              # fill empty rows only
    python scripts/backfill_segments.py --force      # re-parse everything
    python scripts/backfill_segments.py --code 7453  # one company (debugging)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

# Allow running as a script from repo root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config import DB_PATH  # noqa: E402
from scripts.parse_xbrl_segments import parse_segments_from_submission  # noqa: E402


def _get_latest_yuho_folder(conn: sqlite3.Connection, code: str) -> Path | None:
    """Return the submission folder (pdf_path) of the most recent yuho."""
    row = conn.execute(
        """SELECT pdf_path FROM documents
           WHERE company_id = ? AND doc_type = 'yuho' AND pdf_path IS NOT NULL
           ORDER BY filing_date DESC LIMIT 1""",
        (code,),
    ).fetchone()
    if not row or not row[0]:
        return None
    p = Path(row[0])
    return p if p.is_dir() else None


def _update_financial_data(
    conn: sqlite3.Connection,
    code: str,
    segments: list[dict],
) -> bool:
    """Merge segments into the latest financial_data row for a company.

    Returns True if any row was updated.
    """
    row = conn.execute(
        """SELECT id, data FROM financial_data
           WHERE company_id = ?
           ORDER BY fiscal_year DESC, fiscal_period DESC LIMIT 1""",
        (code,),
    ).fetchone()
    if not row:
        return False

    row_id, raw = row
    try:
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except (json.JSONDecodeError, TypeError):
        data = {}

    data["segments"] = segments
    conn.execute(
        "UPDATE financial_data SET data = ? WHERE id = ?",
        (json.dumps(data, ensure_ascii=False), row_id),
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", help="Process only this company code")
    parser.add_argument("--force", action="store_true", help="Re-parse even if segments already present")
    parser.add_argument("--limit", type=int, help="Stop after N companies (testing)")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # Pick companies to process
    if args.code:
        companies = [(args.code,)]
    else:
        companies = [(r[0],) for r in conn.execute(
            "SELECT id FROM companies ORDER BY id"
        ).fetchall()]

    if args.limit:
        companies = companies[: args.limit]

    n_total = len(companies)
    n_parsed = 0
    n_populated = 0
    n_skipped = 0
    n_no_yuho = 0
    n_no_segments = 0

    for (code,) in companies:
        # Skip if already populated and not forcing
        if not args.force:
            r = conn.execute(
                """SELECT json_array_length(json_extract(data,'$.segments'))
                   FROM financial_data WHERE company_id = ?
                   ORDER BY fiscal_year DESC, fiscal_period DESC LIMIT 1""",
                (code,),
            ).fetchone()
            if r and r[0] and r[0] > 0:
                n_skipped += 1
                continue

        folder = _get_latest_yuho_folder(conn, code)
        if not folder:
            print(f"  {code}: no yuho folder")
            n_no_yuho += 1
            continue

        try:
            segments = parse_segments_from_submission(folder)
        except Exception as e:
            print(f"  {code}: parse error — {e}")
            n_no_segments += 1
            continue

        n_parsed += 1
        if not segments:
            n_no_segments += 1
            continue

        if _update_financial_data(conn, code, segments):
            n_populated += 1
            print(f"  {code}: {len(segments)} segments ({', '.join(s['name'][:14] for s in segments[:3])}…)")

    conn.commit()
    conn.close()

    print()
    print("=== Backfill summary ===")
    print(f"Companies total:      {n_total}")
    print(f"  already populated:  {n_skipped} (skipped)")
    print(f"  parsed attempts:    {n_parsed}")
    print(f"    → populated:      {n_populated}")
    print(f"    → no segments:    {n_no_segments}")
    print(f"  no yuho folder:     {n_no_yuho}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
