"""
Sync documents — register existing PDFs and download new ones.

Scans the filesystem for already-downloaded 決算短信 PDFs and registers them
in the documents table. Can also trigger new downloads via tdnet_kessan_scraper.
"""

import re
from pathlib import Path

from config import BASE_DIR
from pipeline.db import (
    get_connection, insert_document, find_document_by_source,
    get_company,
)


def scan_and_register_pdfs(directory: Path = None):
    """
    Scan a directory for 決算短信 PDFs and register them in the DB.

    Expected filename pattern: {code}_{date}_{title}.pdf
    Example: 9984_2025-11-11_2026年３月期 第２四半期（中間期）決算短信〔ＩＦＲＳ〕（連結）.pdf
    """
    if directory is None:
        directory = BASE_DIR

    conn = get_connection()
    count = 0

    for pdf in sorted(directory.glob("*.pdf")):
        # Parse filename
        match = re.match(r"^(\d{4})_(\d{4}-\d{2}-\d{2})_(.+)\.pdf$", pdf.name)
        if not match:
            continue

        code, filing_date, title = match.groups()

        # Check if already registered
        # Use filename as a pseudo source_doc_id
        existing = find_document_by_source(conn, pdf.name)
        if existing:
            continue

        # Detect fiscal period from title
        fiscal_period = "Q2"  # default
        if "第1四半期" in title or "第１四半期" in title:
            fiscal_period = "Q1"
        elif "第3四半期" in title or "第３四半期" in title:
            fiscal_period = "Q3"
        elif "中間" in title or "第2四半期" in title or "第２四半期" in title:
            fiscal_period = "Q2"
        elif "通期" in title or ("決算短信" in title and "四半期" not in title and "中間" not in title):
            fiscal_period = "full_year"

        # Detect fiscal year
        fy_match = re.search(r"(\d{4})年\d{1,2}月期", title)
        fiscal_year = fy_match.group(0) if fy_match else ""

        doc_id = insert_document(
            conn,
            company_id=code,
            doc_type="kessan_tanshin",
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period,
            title=title,
            filing_date=filing_date,
            source="tdnet",
            source_doc_id=pdf.name,
            pdf_path=str(pdf),
        )
        count += 1
        company = get_company(conn, code)
        name = company["name"] if company else code
        print(f"  Registered: {code} {name} — {title[:40]}...")

    conn.commit()
    conn.close()
    print(f"  Total new documents registered: {count}")


def download_kessan(codes: list[str], output_dir: str = None, all_types: bool = False):
    """Download 決算短信 via tdnet_kessan_scraper."""
    import sys
    sys.path.insert(0, str(BASE_DIR))
    from tdnet_kessan_scraper import scan_kessan

    if output_dir is None:
        output_dir = str(BASE_DIR)

    scan_kessan(
        company_codes=codes,
        half_year_only=not all_types,
        output_dir=output_dir,
        download=True,
    )

    # Register newly downloaded PDFs
    scan_and_register_pdfs(Path(output_dir))
