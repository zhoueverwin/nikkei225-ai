#!/usr/bin/env python3
"""Upload TDnet PDFs to Supabase Storage and rewrite documents.pdf_path.

Prereq: SUPABASE_SERVICE_ROLE_KEY in .env.local. Get it from:
    Dashboard → Settings → API → service_role secret

After upload:
  - Each PDF lives at: <SUPABASE_URL>/storage/v1/object/public/disclosures/{company_id}/{filename}
  - documents.pdf_path is rewritten to the public URL

Idempotent: skips PDFs already uploaded (checked via HEAD).

Run:
    python migrations/upload_pdfs_to_storage.py
"""
from __future__ import annotations

import concurrent.futures
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

import psycopg2
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")

PG_URL = os.environ["SUPABASE_DB_URL"]
SUPA_URL = os.environ["SUPABASE_URL"].rstrip("/")
SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
BUCKET = "disclosures"

if not SERVICE_KEY:
    print("ERROR: SUPABASE_SERVICE_ROLE_KEY not set in .env.local")
    print("Get it from: https://supabase.com/dashboard/project/_/settings/api")
    sys.exit(1)


HEADERS = {
    "Authorization": f"Bearer {SERVICE_KEY}",
    "apikey": SERVICE_KEY,
}


def ensure_bucket():
    """Create bucket if it doesn't exist (public read)."""
    r = requests.get(f"{SUPA_URL}/storage/v1/bucket/{BUCKET}", headers=HEADERS, timeout=15)
    if r.status_code == 200:
        return
    r = requests.post(
        f"{SUPA_URL}/storage/v1/bucket",
        headers={**HEADERS, "Content-Type": "application/json"},
        json={"id": BUCKET, "name": BUCKET, "public": True},
        timeout=15,
    )
    r.raise_for_status()
    print(f"Created bucket: {BUCKET}")


def storage_key(company_id: str, doc_id: str, source_filename: str) -> str:
    """Deterministic storage key. Uses doc_id for uniqueness, original name for readability."""
    safe_name = source_filename.replace("/", "_")
    return f"{company_id}/{doc_id}__{safe_name}"


def public_url(key: str) -> str:
    return f"{SUPA_URL}/storage/v1/object/public/{BUCKET}/{quote(key)}"


def upload_one(args: tuple) -> tuple[str, str | None, str | None]:
    """Returns (doc_id, public_url, error)."""
    doc_id, company_id, pdf_path = args
    p = Path(pdf_path)
    if not p.exists() or not p.is_file():
        return doc_id, None, "missing local file"
    key = storage_key(company_id, doc_id, p.name)
    url = f"{SUPA_URL}/storage/v1/object/{BUCKET}/{key}"
    headers = {**HEADERS, "Content-Type": "application/pdf"}
    # Idempotency: HEAD first; if exists, skip.
    head = requests.head(public_url(key), timeout=10)
    if head.status_code == 200:
        return doc_id, public_url(key), None
    try:
        with open(p, "rb") as f:
            r = requests.post(url, headers=headers, data=f.read(), timeout=60)
        if r.status_code in (200, 201):
            return doc_id, public_url(key), None
        if r.status_code == 409:  # already exists (race)
            return doc_id, public_url(key), None
        return doc_id, None, f"HTTP {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return doc_id, None, f"{type(e).__name__}: {str(e)[:200]}"


def main():
    ensure_bucket()
    pg = psycopg2.connect(PG_URL)

    with pg.cursor() as cur:
        cur.execute(
            """SELECT id, company_id, pdf_path
               FROM documents
               WHERE doc_type = 'kessan_tanshin'
                 AND pdf_path IS NOT NULL
                 AND pdf_path NOT LIKE 'http%'
               ORDER BY filing_date DESC NULLS LAST"""
        )
        jobs = cur.fetchall()

    if not jobs:
        print("Nothing to upload.")
        pg.close()
        return

    print(f"Uploading {len(jobs):,} PDFs to bucket '{BUCKET}'...")
    start = time.time()
    ok = errors = 0
    error_log: list[tuple] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex, pg.cursor() as cur:
        for i, (doc_id, url, err) in enumerate(ex.map(upload_one, jobs), 1):
            if err:
                errors += 1
                error_log.append((doc_id, err))
            elif url:
                cur.execute("UPDATE documents SET pdf_path = %s WHERE id = %s", (url, doc_id))
                ok += 1
                if ok % 50 == 0:
                    pg.commit()
            elapsed = time.time() - start
            rate = i / elapsed if elapsed > 0 else 0
            eta = (len(jobs) - i) / rate if rate else 0
            print(f"  [{i:>5,}/{len(jobs):,}]  ok={ok:,}  err={errors}  "
                  f"rate={rate:.1f}/s  eta={eta/60:.1f}min", end="\r", flush=True)
        pg.commit()

    print()
    print(f"Done in {(time.time()-start)/60:.1f}min. Uploaded: {ok:,}  Errors: {errors}")
    for d, e in error_log[:10]:
        print(f"  {d}: {e}")
    pg.close()


if __name__ == "__main__":
    main()
