"""
Extraction orchestrator — chains regex parser + Claude enrichment.

Usage:
    from pipeline.extract import extract_financial_data
    fd = extract_financial_data("9984", pdf_path="path/to/pdf")
"""

from pathlib import Path

from pipeline.db import (
    get_connection, get_latest_document, get_financial_data,
    upsert_financial_data,
)
from pipeline.kessan_parser import parse_kessan_tanshin
from pipeline.models import FinancialData
from pipeline.pdf_extract import extract_full_text


def extract_financial_data(
    company_code: str,
    pdf_path: str = None,
    document_id: str = None,
    use_claude: bool = True,
    force: bool = False,
) -> FinancialData | None:
    """
    Main extraction pipeline:
    1. Parse PDF with regex (free, deterministic)
    2. Optionally enrich with Claude (segments)
    3. Store in financial_data table

    Args:
        company_code: 4-digit stock code
        pdf_path: Path to 決算短信 PDF. If None, looks up latest document in DB.
        document_id: Specific document ID to extract from
        use_claude: Whether to call Claude for segment extraction
        force: Re-extract even if data already exists in DB
    """
    conn = get_connection()

    # Resolve PDF path
    if pdf_path is None:
        doc = get_latest_document(conn, company_code)
        if doc is None:
            print(f"  No document found for {company_code}")
            conn.close()
            return None
        pdf_path = doc["pdf_path"]
        document_id = doc["id"]

    pdf_path = Path(pdf_path)
    if not pdf_path.is_absolute():
        # Try relative to project root first, then relative to DB location
        from config import BASE_DIR, DB_PATH
        candidates = [
            BASE_DIR / pdf_path,
            DB_PATH.parent / pdf_path,
            pdf_path,
        ]
        resolved = None
        for c in candidates:
            try:
                if c.resolve().exists():
                    resolved = c.resolve()
                    break
            except (OSError, ValueError):
                continue
        if resolved:
            pdf_path = resolved
        else:
            pdf_path = BASE_DIR / pdf_path

    if not pdf_path.exists():
        print(f"  PDF not found: {pdf_path}")
        conn.close()
        return None

    print(f"  Extracting from: {pdf_path.name}")

    # Step 1: Regex extraction (always runs — it's free and fast)
    fd = parse_kessan_tanshin(pdf_path)
    print(f"  Regex extraction: confidence={fd.confidence:.0%}")

    # Step 2: Claude enrichment for segments (if enabled and API key set)
    if use_claude and not fd.segments:
        try:
            from pipeline.claude_extract import extract_segments
            from config import ANTHROPIC_API_KEY

            if ANTHROPIC_API_KEY:
                print("  Extracting segments via Claude Haiku...")
                full_text = extract_full_text(pdf_path, max_pages=5)
                segments = extract_segments(full_text, company_code)
                if segments:
                    fd.segments = segments
                    fd.extraction_method = "hybrid"
                    print(f"  Found {len(segments)} segments")
            else:
                print("  Skipping Claude enrichment (no API key)")
        except Exception as e:
            print(f"  Claude enrichment failed: {e}")

    if fd.extraction_method == "regex":
        fd.extraction_method = "regex"

    # Step 3: Store in DB
    try:
        fd_id = upsert_financial_data(
            conn,
            company_id=company_code,
            document_id=document_id,
            fiscal_year=fd.fiscal_year,
            fiscal_period=fd.fiscal_period,
            accounting_standard=fd.accounting_standard,
            source="tdnet_pdf",
            extraction_method=fd.extraction_method,
            data=fd.model_dump(),
        )
        conn.commit()
        print(f"  Stored financial data: {fd_id[:8]}...")
    except Exception as e:
        print(f"  DB storage failed: {e}")
    finally:
        conn.close()

    return fd
