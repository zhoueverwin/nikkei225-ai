#!/usr/bin/env python3
"""Extract text from local TDnet PDFs and write to documents.text_content.

Why: chat agent's `read_filing` tool reads `documents.text_content`. That column
is empty for all 2,916 kessan_tanshin docs because the extraction step was never
run. Without it, the chat can answer numerical questions but not narrative ones.

Run once after migration:
    python migrations/extract_pdf_text.py

Idempotent: skips docs that already have text_content.
"""
from __future__ import annotations

import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

import psycopg2
import pypdf
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")
PG_URL = os.environ["SUPABASE_DB_URL"]


def extract_one(args: tuple) -> tuple[str, str | None, str | None]:
    """Worker: extract text for one doc. Returns (doc_id, text, error)."""
    doc_id, pdf_path = args
    try:
        path = Path(pdf_path)
        if not path.exists() or not path.is_file():
            return doc_id, None, f"not a file: {pdf_path}"
        reader = pypdf.PdfReader(str(path))
        # Concatenate page text. pypdf's extract_text() returns "" for unreadable pages.
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        # Postgres TEXT rejects NUL bytes; PDFs sometimes have stray \x00 in extracted text.
        text = text.replace("\x00", "")
        return doc_id, text, None
    except Exception as e:
        return doc_id, None, f"{type(e).__name__}: {str(e)[:200]}"


def main():
    pg = psycopg2.connect(PG_URL)

    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT id, pdf_path
            FROM documents
            WHERE doc_type = 'kessan_tanshin'
              AND pdf_path IS NOT NULL
              AND (text_content IS NULL OR LENGTH(text_content) = 0)
            ORDER BY filing_date DESC NULLS LAST
            """
        )
        jobs = cur.fetchall()

    if not jobs:
        print("No PDFs need extraction. Done.")
        pg.close()
        return

    print(f"Extracting text from {len(jobs):,} PDFs...")
    start = time.time()

    n_workers = max(2, (mp.cpu_count() or 4) - 1)
    written = errors = 0
    error_log: list[tuple[str, str]] = []

    with mp.Pool(n_workers) as pool, pg.cursor() as cur:
        for i, (doc_id, text, err) in enumerate(pool.imap_unordered(extract_one, jobs, chunksize=8), 1):
            if err:
                errors += 1
                error_log.append((doc_id, err))
            elif text and text.strip():
                cur.execute("UPDATE documents SET text_content = %s WHERE id = %s", (text, doc_id))
                written += 1
                if written % 100 == 0:
                    pg.commit()
                    elapsed = time.time() - start
                    rate = i / elapsed if elapsed > 0 else 0
                    eta = (len(jobs) - i) / rate if rate else 0
                    print(f"  [{i:>5,}/{len(jobs):,}]  written={written:,}  errors={errors}  "
                          f"rate={rate:.1f}/s  eta={eta/60:.1f}min", end="\r", flush=True)
        pg.commit()

    elapsed = time.time() - start
    print()
    print(f"Done in {elapsed/60:.1f}min. Written: {written:,}  Errors: {errors}")
    if error_log[:10]:
        print(f"\nFirst 10 errors:")
        for d, e in error_log[:10]:
            print(f"  {d}: {e}")
    pg.close()


if __name__ == "__main__":
    main()
