"""
Fetch full 決算短信 history (all quarters, all years) for all 225 companies
via Yanoshin API + Kabutan PDF CDN.

Processes ALL filings per company (Q1/Q2/Q3/Full Year), not just the latest.
"""
import re
import time
import sys
from pathlib import Path
from nikkei225_list import NIKKEI225_STOCKS
from tdnet_kessan_scraper import fetch_company_disclosures, filter_kessan_tanshin, download_pdf
from pipeline.db import get_connection, insert_document, find_document_by_source
from pipeline.extract import extract_financial_data

KESSAN_DIR = Path(__file__).parent / "tdnet_kessan_downloads"
KESSAN_DIR.mkdir(exist_ok=True)

conn = get_connection()
total = len(NIKKEI225_STOCKS)
new_docs = 0
skipped = 0
errors = 0

def parse_fiscal(title: str):
    title_n = title.replace('３', '3').replace('２', '2').replace('１', '1').replace('４', '4')
    fy_m = re.search(r'\d{4}年[^\s]*期', title_n)
    fy = fy_m.group(0) if fy_m else ""
    if '第1四半期' in title or '第１四半期' in title: fp = "Q1"
    elif '第2四半期' in title or '第２四半期' in title or '中間' in title: fp = "Q2"
    elif '第3四半期' in title or '第３四半期' in title: fp = "Q3"
    else: fp = "Full Year"
    return fy, fp

for i, (code, name, _) in enumerate(NIKKEI225_STOCKS, 1):
    try:
        # Fetch all filings with high limit — Yanoshin returns years of history
        disclosures = fetch_company_disclosures(code, limit=500)
        # All quarters (half_year_only=False)
        all_kessan = filter_kessan_tanshin(disclosures, half_year_only=False)
    except Exception as e:
        print(f"[{i}/{total}] {code} {name} — fetch error: {e}")
        errors += 1
        time.sleep(2)
        continue

    if not all_kessan:
        print(f"[{i}/{total}] {code} {name} — no filings found")
        continue

    company_new = 0
    for disc in all_kessan:
        # Skip if already in DB
        if find_document_by_source(conn, disc.doc_id):
            skipped += 1
            continue

        if not disc.pdf_url:
            continue

        try:
            pdf_path = download_pdf(disc, str(KESSAN_DIR))
        except Exception as e:
            errors += 1
            continue

        if not pdf_path or not Path(pdf_path).exists():
            continue

        fy, fp = parse_fiscal(disc.title)
        doc_id = insert_document(
            conn, company_id=code, doc_type="kessan_tanshin",
            fiscal_year=fy, fiscal_period=fp, title=disc.title,
            filing_date=disc.date, source="tdnet",
            source_doc_id=disc.doc_id,
            pdf_path=pdf_path, pdf_url=disc.pdf_url,
        )

        # Extract financial data
        try:
            extract_financial_data(code, pdf_path, document_id=doc_id, use_claude=False)
        except Exception:
            pass

        conn.commit()
        company_new += 1
        new_docs += 1
        time.sleep(0.3)

    print(f"[{i}/{total}] {code} {name} — {len(all_kessan)} filings, {company_new} new")
    time.sleep(1.0)

conn.close()
total_in_db = get_connection().execute("SELECT COUNT(*) FROM documents WHERE doc_type='kessan_tanshin'").fetchone()[0]
print(f"\nDone. new={new_docs}, skipped={skipped}, errors={errors}")
print(f"Total 決算短信 in DB: {total_in_db}")
