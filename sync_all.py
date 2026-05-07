#!/usr/bin/env python3
"""
Nikkei225 AI — Full Data Sync Script

Fetches ALL available data for ALL 225 Nikkei companies.
Handles rate limits with automatic backoff. Resumes from where it left off.

Usage:
    python sync_all.py                    # Run everything
    python sync_all.py --step prices      # Run only stock prices
    python sync_all.py --step kessan      # Run only 決算短信
    python sync_all.py --step ir          # Run only IR disclosures
    python sync_all.py --step edinet      # Run only EDINET 有価証券報告書
    python sync_all.py --step calendar    # Run only earnings calendar
    python sync_all.py --step news        # Pre-cache news for all companies
    python sync_all.py --resume           # Skip completed steps (check DB)

Each step is idempotent — running it twice won't create duplicates.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

# Ensure project root is in path
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

from config import EDINET_API_KEY, BASE_DIR
from nikkei225_list import NIKKEI225_STOCKS
from pipeline.db import (
    get_connection, init_db, seed_companies, get_company,
    get_financial_data, get_stock_prices, insert_document, insert_report,
    upsert_financial_data,
)

# ============================================================================
# Config
# ============================================================================
KESSAN_OUTPUT_DIR = PROJECT_ROOT / "tdnet_kessan_downloads"
KESSAN_OUTPUT_DIR.mkdir(exist_ok=True)

ALL_CODES = [code for code, _, _ in NIKKEI225_STOCKS]
TOTAL = len(ALL_CODES)

# Rate limit settings
TDNET_DELAY = 0.8       # seconds between TDnet/Yanoshin API calls
YFINANCE_DELAY = 0.5    # seconds between yfinance calls
EDINET_DELAY = 0.8      # seconds between EDINET API calls
NEWS_DELAY = 1.0         # seconds between Google News RSS fetches


def log(step, msg, level="INFO"):
    ts = datetime.now().strftime("%H:%M:%S")
    icon = {"INFO": "  ", "OK": "✓ ", "SKIP": "→ ", "ERR": "✗ ", "WAIT": "⏳"}
    print(f"[{ts}] [{step:8s}] {icon.get(level, '  ')}{msg}")
    sys.stdout.flush()


def log_progress(step, i, total, msg=""):
    pct = int(i / total * 100) if total > 0 else 0
    bar = "█" * (pct // 5) + "░" * (20 - pct // 5)
    log(step, f"[{bar}] {i}/{total} ({pct}%) {msg}")


# ============================================================================
# Step 1: Initialize DB + Seed companies
# ============================================================================
def step_init():
    log("INIT", "Initializing database and seeding companies...")
    init_db()
    conn = get_connection()
    seed_companies(conn)
    conn.close()
    log("INIT", f"Database ready. {TOTAL} companies seeded.", "OK")


# ============================================================================
# Step 2: Fetch 決算短信 from TDnet (via Yanoshin/Kabutan CDN)
# ============================================================================
def step_kessan(resume=False):
    from tdnet_kessan_scraper import fetch_company_disclosures, filter_kessan_tanshin, download_pdf
    from pipeline.extract import extract_financial_data
    from pipeline.ratios import build_metrics, build_pl_table, build_balance_sheet

    log("KESSAN", f"Fetching 決算短信 for {TOTAL} companies...")
    conn = get_connection()
    extracted = 0
    skipped = 0
    errors = 0

    for i, code in enumerate(ALL_CODES, 1):
        comp = get_company(conn, code)
        if not comp:
            continue

        # Resume: skip if already have recent 決算短信
        if resume:
            existing = conn.execute(
                """SELECT id FROM documents WHERE company_id = ? AND doc_type = 'kessan_tanshin'
                   AND source = 'tdnet' AND filing_date > date('now', '-180 days')""",
                (code,),
            ).fetchone()
            if existing:
                skipped += 1
                continue

        try:
            disclosures = fetch_company_disclosures(code)
            kessan = filter_kessan_tanshin(disclosures)
        except Exception as e:
            errors += 1
            time.sleep(TDNET_DELAY)
            continue

        if not kessan or not kessan[0].pdf_url:
            time.sleep(TDNET_DELAY * 0.5)
            continue

        latest = kessan[0]

        # Parse fiscal info from title
        fy_match = re.search(r'(\d{4})年[^\s]*期', latest.title.replace('３', '3').replace('２', '2').replace('１', '1'))
        fy = fy_match.group(0) if fy_match else ""
        if '第1四半期' in latest.title or '第１四半期' in latest.title:
            fp = "Q1"
        elif '第2四半期' in latest.title or '第２四半期' in latest.title or '中間' in latest.title:
            fp = "Q2"
        elif '第3四半期' in latest.title or '第３四半期' in latest.title:
            fp = "Q3"
        else:
            fp = "Full Year"

        try:
            pdf_path = download_pdf(latest, str(KESSAN_OUTPUT_DIR))
        except Exception:
            errors += 1
            time.sleep(TDNET_DELAY)
            continue

        if not pdf_path or not os.path.exists(pdf_path):
            time.sleep(TDNET_DELAY * 0.5)
            continue

        doc_id = insert_document(
            conn, company_id=code, doc_type="kessan_tanshin",
            fiscal_year=fy, fiscal_period=fp, title=latest.title,
            filing_date=latest.date, source="tdnet",
            pdf_path=pdf_path, pdf_url=latest.pdf_url,
        )
        conn.commit()

        try:
            fd = extract_financial_data(code, pdf_path, document_id=doc_id, use_claude=False)
            if fd and fd.pl and fd.pl.revenue and fd.pl.revenue.current:
                extracted += 1
                ni = fd.pl.net_income
                ni_yoy = ni.yoy_pct if ni else None
                signal = "neutral"
                if ni_yoy is not None:
                    if ni_yoy >= 40: signal = "very_positive"
                    elif ni_yoy >= 10: signal = "positive"
                    elif ni_yoy <= -40: signal = "very_negative"
                    elif ni_yoy <= -10: signal = "negative"

                report_data = {
                    "title": latest.title, "signal": signal, "summary": "",
                    "metrics": build_metrics(fd),
                    "plTable": build_pl_table(fd),
                    "balanceSheet": build_balance_sheet(fd),
                    "riskFlags": [],
                }
                insert_report(
                    conn, company_id=code, document_id=doc_id, tier="free",
                    report_data=report_data, ai_model="regex", signal=signal,
                )
                conn.commit()
        except Exception:
            errors += 1

        if i % 25 == 0:
            log_progress("KESSAN", i, TOTAL, f"{extracted} new, {skipped} skip, {errors} err")

        time.sleep(TDNET_DELAY)

    conn.close()
    log("KESSAN", f"Done: {extracted} extracted, {skipped} skipped, {errors} errors", "OK")


# ============================================================================
# Step 3: Fetch IR disclosures (業績修正, 自社株買い, M&A, etc.)
# ============================================================================
def step_ir(resume=False):
    from pipeline.sync_ir_disclosures import sync_ir_for_company
    from tdnet_kessan_scraper import DISCLOSURE_TYPES

    log("IR", f"Fetching IR disclosures for {TOTAL} companies...")
    conn = get_connection()
    total_new = 0

    for i, code in enumerate(ALL_CODES, 1):
        comp = get_company(conn, code)
        if not comp:
            continue

        try:
            counts = sync_ir_for_company(code, conn)
            n = sum(counts.values()) if counts else 0
            total_new += n
            if n > 0 and i % 50 == 0:
                summary = ", ".join(f"{DISCLOSURE_TYPES[k]['label']}:{v}" for k, v in counts.items())
                log("IR", f"{code} {comp['name'][:12]}: {summary}")
        except Exception:
            pass

        if i % 50 == 0:
            log_progress("IR", i, TOTAL, f"{total_new} new disclosures")

        time.sleep(TDNET_DELAY)

    conn.close()
    log("IR", f"Done: {total_new} new IR disclosures", "OK")


# ============================================================================
# Step 4: Fetch stock prices from yfinance (5 years)
# ============================================================================
def step_prices(resume=False):
    from pipeline.sync_stock_prices import sync_stock

    log("PRICES", f"Fetching 5-year stock prices for {TOTAL} companies...")
    conn = get_connection()

    # Find which companies need prices
    if resume:
        have_prices = {
            r['company_id'] for r in
            conn.execute("SELECT DISTINCT company_id FROM stock_prices WHERE date > date('now', '-7 days')").fetchall()
        }
        codes_to_sync = [c for c in ALL_CODES if c not in have_prices]
        log("PRICES", f"Resume: {len(have_prices)} already fresh, {len(codes_to_sync)} to sync")
    else:
        codes_to_sync = ALL_CODES

    conn.close()
    total_synced = 0
    errors = 0

    for i, code in enumerate(codes_to_sync, 1):
        try:
            n = sync_stock(code, days=1825)  # 5 years
            total_synced += n
        except Exception as e:
            errors += 1
            if "429" in str(e) or "rate" in str(e).lower():
                log("PRICES", f"Rate limited. Waiting 60s...", "WAIT")
                time.sleep(60)

        if i % 25 == 0:
            log_progress("PRICES", i, len(codes_to_sync), f"{total_synced} records, {errors} err")

        time.sleep(YFINANCE_DELAY)

    log("PRICES", f"Done: {total_synced} price records, {errors} errors", "OK")


# ============================================================================
# Step 5: Fetch EDINET 有価証券報告書 (180 days)
# ============================================================================
def step_edinet(resume=False):
    if not EDINET_API_KEY:
        log("EDINET", "No EDINET_API_KEY set. Skipping.", "SKIP")
        return

    from fetch_edinet import get_document_list, filter_nikkei225_documents, filter_by_doc_type, download_document
    from config import EDINET_DATA_DIR
    import json as _json
    import csv
    from xml.etree import ElementTree

    log("EDINET", "Scanning EDINET for 有価証券報告書 + 四半期報告書 + 半期報告書 (5 years)...")
    conn = get_connection()
    all_docs = []
    today = datetime.now()

    # Scan 5 years (1825 days) — EDINET API is date-by-date, ~250 business days/year
    for day_offset in range(1825):
        d = today - timedelta(days=day_offset)
        if d.weekday() >= 5:
            continue
        date_str = d.strftime("%Y-%m-%d")
        try:
            df = get_document_list(date_str)
            if df.empty:
                continue
            nikkei = filter_nikkei225_documents(df)
            if nikkei.empty:
                continue
            reports = filter_by_doc_type(nikkei, ["120", "130", "140", "160"])
            if not reports.empty:
                for _, row in reports.iterrows():
                    sec_code = str(row.get("secCode", "")).strip()[:4]
                    doc_id_e = row.get("docID")
                    # Skip already-downloaded
                    if resume:
                        existing = conn.execute(
                            "SELECT id FROM documents WHERE source_doc_id = ?", (doc_id_e,)
                        ).fetchone()
                        if existing:
                            continue
                    all_docs.append({
                        "code": sec_code, "doc_id": doc_id_e,
                        "filer": row.get("filerName", ""), "desc": row.get("docDescription", ""),
                        "type": str(row.get("docTypeCode")), "date": date_str,
                    })
            if day_offset % 30 == 0:
                log("EDINET", f"Scanned {day_offset}/180 days, {len(all_docs)} candidates found")
            time.sleep(EDINET_DELAY)
        except Exception as e:
            time.sleep(EDINET_DELAY)

    log("EDINET", f"Found {len(all_docs)} EDINET filings to download")

    # Deduplicate per (company, fiscal year) — keep one per year, not one per company
    # This way 3 years of scanning gives up to 3 有報 per company
    seen = set()
    unique_docs = []
    for doc in all_docs:
        # Extract fiscal year from description (e.g. "有価証券報告書－第110期(2024/04/01－2025/03/31)")
        desc = doc.get("desc", "")
        year_key = doc["date"][:4]  # fallback: filing year
        import re as _re
        year_match = _re.search(r'(\d{4})/\d{2}/\d{2}－(\d{4})/\d{2}/\d{2}', desc)
        if year_match:
            year_key = year_match.group(2)  # end of fiscal year

        dedup_key = (doc["code"], year_key, doc["type"])
        if dedup_key not in seen:
            seen.add(dedup_key)
            unique_docs.append(doc)

    log("EDINET", f"Unique filings: {len(unique_docs)} (after dedup by company + fiscal year)")

    doc_dir = EDINET_DATA_DIR / "documents"
    doc_dir.mkdir(exist_ok=True)
    downloaded = 0

    for i, doc in enumerate(unique_docs, 1):
        code = doc["code"]
        comp = get_company(conn, code)
        if not comp:
            continue

        try:
            result_path = download_document(doc["doc_id"], doc_dir, doc_format="5")
            if result_path and os.path.exists(result_path):
                doc_type = "yuho" if doc["type"] == "120" else ("hanki_report" if doc["type"] == "160" else "quarterly_report")
                insert_document(
                    conn, company_id=code, doc_type=doc_type,
                    fiscal_year="", fiscal_period="",
                    title=doc["desc"], filing_date=doc["date"],
                    source="edinet", source_doc_id=doc["doc_id"],
                    pdf_path=str(result_path),
                )
                conn.commit()
                downloaded += 1

                # Parse XBRL CSV if available
                _parse_edinet_csv(result_path, doc["doc_id"], conn)

        except Exception:
            pass

        if i % 10 == 0:
            log_progress("EDINET", i, len(unique_docs), f"{downloaded} downloaded")

        time.sleep(EDINET_DELAY)

    conn.close()
    log("EDINET", f"Done: {downloaded} EDINET documents downloaded and parsed", "OK")


def _html_unescape(s: str) -> str:
    """Decode HTML entities in text extracted from EDINET XBRL.

    EDINET's XBRL-to-CSV export preserves HTML encoding in text fields, so raw
    values contain things like "M&amp;A" where we want "M&A". Uses stdlib
    html.unescape() which handles named entities (&amp; &lt; &gt; &quot; &nbsp;)
    and numeric references (&#39; &#8211; etc.)."""
    if not isinstance(s, str):
        return s
    import html as _html
    return _html.unescape(s)


def _parse_edinet_csv(doc_path, source_doc_id, conn):
    """Parse EDINET XBRL-to-CSV and store metadata."""
    import csv as _csv

    csv_files = list(Path(doc_path).glob("XBRL_TO_CSV/jpcrp*asr*")) if Path(doc_path).is_dir() else []
    if not csv_files:
        return

    csv_path = csv_files[0]
    data = {}
    try:
        with open(csv_path, 'r', encoding='utf-16') as f:
            reader = _csv.reader(f, delimiter='\t')
            for row in reader:
                if len(row) < 9:
                    continue
                xbrl_tag = row[0].strip().strip('"')
                label_jp = row[1].strip().strip('"')
                period = row[2].strip().strip('"')
                value = row[8].strip().strip('"') if len(row) > 8 else ""
                if not value or not xbrl_tag:
                    continue
                key = f"{xbrl_tag}|{period}"
                data[key] = {"tag": xbrl_tag, "label": label_jp, "period": period, "value": value}
    except Exception:
        return

    # ================================================================
    # Extract ALL financial data from XBRL tags (expanded from 5 to 96)
    # ================================================================
    summary = {
        # --- Previously extracted (5 fields) ---
        "revenue_history": [],
        "profit_history": [],
        "description": "",
        "risks": "",
        "employees": None,
        # --- NEW: Balance Sheet ---
        "total_assets": [],        # 総資産額
        "net_assets": [],          # 純資産額
        "equity_ratio": [],        # 自己資本比率
        "roe": [],                 # 自己資本利益率
        # --- NEW: P&L detail ---
        "operating_revenue": [],   # 営業収益
        "operating_profit": [],    # 営業利益
        "ordinary_profit": [],     # 経常利益 (JP-GAAP)
        "pretax_profit": [],       # 税引前利益 (IFRS)
        "comprehensive_income": [],# 包括利益
        # --- NEW: Cash Flow (annual aggregates from Summary) ---
        "operating_cf": [],        # 営業活動によるCF
        "investing_cf": [],        # 投資活動によるCF
        "financing_cf": [],        # 財務活動によるCF
        "cash_and_equivalents": [],# 現金及び現金同等物
        # --- NEW: Per Share ---
        "eps": [],                 # 1株当たり当期純利益
        "diluted_eps": [],         # 潜在株式調整後1株当たり当期純利益
        "bps": [],                 # 1株当たり純資産額
        "dps": [],                 # 1株当たり配当額
        "interim_dps": [],         # 1株当たり中間配当額
        # --- NEW: Ratios ---
        "per": [],                 # 株価収益率
        # --- NEW: Text blocks ---
        "dividend_policy": "",     # 配当方針
        "business_overview": "",   # 事業の概要
        "management_policy": "",   # 経営方針
    }

    def _append_numeric(target_list, period, val, label):
        try:
            target_list.append({"period": period, "value": int(val), "label": label})
        except (ValueError, TypeError):
            try:
                target_list.append({"period": period, "value": float(val), "label": label})
            except (ValueError, TypeError):
                pass

    for key, item in data.items():
        tag, period, val, label = item["tag"], item["period"], item["value"], item["label"]
        short_tag = tag.split(":")[-1] if ":" in tag else tag

        # --- Revenue / Sales ---
        if ("Revenue" in short_tag or "NetSales" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["revenue_history"], period, val, label)
        elif "OperatingRevenue" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["operating_revenue"], period, val, label)

        # --- Profits ---
        elif ("ProfitLossAttributable" in short_tag or "NetIncomeLoss" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["profit_history"], period, val, label)
        elif ("OperatingIncomeLoss" in short_tag or "OperatingProfitLoss" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["operating_profit"], period, val, label)
        elif ("OrdinaryIncome" in short_tag) and "Summary" in short_tag:
            # Matches OrdinaryIncomeSummary* and OrdinaryIncomeLossSummary* (JP-GAAP 経常利益)
            _append_numeric(summary["ordinary_profit"], period, val, label)
        elif "ProfitLossBeforeTax" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["pretax_profit"], period, val, label)
        elif "ComprehensiveIncome" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["comprehensive_income"], period, val, label)

        # --- Balance Sheet ---
        elif "TotalAssets" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["total_assets"], period, val, label)
        elif "NetAssets" in short_tag and "Summary" in short_tag and "PerShare" not in short_tag:
            _append_numeric(summary["net_assets"], period, val, label)
        elif "EquityToAssetRatio" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["equity_ratio"], period, val, label)
        elif "RateOfReturnOnEquity" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["roe"], period, val, label)

        # --- Cash Flow aggregates (3 statements + ending cash) ---
        elif ("NetCashProvidedByUsedInOperatingActivities" in short_tag
              or "CashFlowsFromUsedInOperatingActivitiesIFRS" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["operating_cf"], period, val, label)
        elif ("NetCashProvidedByUsedInInvestingActivities" in short_tag
              or "CashFlowsFromUsedInInvestingActivitiesIFRS" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["investing_cf"], period, val, label)
        elif ("NetCashProvidedByUsedInFinancingActivities" in short_tag
              or "CashFlowsFromUsedInFinancingActivitiesIFRS" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["financing_cf"], period, val, label)
        elif "CashAndCashEquivalents" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["cash_and_equivalents"], period, val, label)

        # --- Per Share ---
        elif "BasicEarnings" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["eps"], period, val, label)
        elif "DilutedEarnings" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["diluted_eps"], period, val, label)
        elif "NetAssetsPerShare" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["bps"], period, val, label)
        elif "DividendPaidPerShare" in short_tag and "Summary" in short_tag and "Interim" not in short_tag:
            _append_numeric(summary["dps"], period, val, label)
        elif "InterimDividendPaidPerShare" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["interim_dps"], period, val, label)

        # --- Ratios ---
        elif "PriceEarningsRatio" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["per"], period, val, label)

        # --- Employees ---
        elif "NumberOfEmployees" in short_tag:
            try:
                summary["employees"] = int(val)
            except (ValueError, TypeError):
                pass

        # --- Text blocks ---
        # Decode HTML entities — EDINET XBRL text often contains &amp;, &lt;, &gt; etc.
        # We decode at ingest so downstream consumers (server, frontend, agents) see clean text.
        elif "DescriptionOfBusiness" in short_tag and len(val) > 50:
            summary["description"] = _html_unescape(val)[:800]
        elif "BusinessRisks" in short_tag and len(val) > 50:
            summary["risks"] = _html_unescape(val)[:1500]
        elif "DividendPolicy" in short_tag and "TextBlock" in short_tag and len(val) > 20:
            summary["dividend_policy"] = _html_unescape(val)[:500]
        elif "ManagementPolicy" in short_tag and len(val) > 50:
            summary["management_policy"] = _html_unescape(val)[:500]

    # Clean up: remove empty lists to save space
    summary = {k: v for k, v in summary.items() if v}

    if summary:
        conn.execute(
            "UPDATE documents SET metadata = ?, text_extracted = 1 WHERE source_doc_id = ?",
            (json.dumps(summary, ensure_ascii=False), source_doc_id),
        )
        conn.commit()


# ============================================================================
# Step 6: JPX Earnings Calendar
# ============================================================================
def step_calendar():
    log("CALENDAR", "Syncing JPX earnings calendar + auto-projections...")

    try:
        from pipeline.sync_jpx_calendar import sync_jpx_calendar
        n = sync_jpx_calendar(nikkei_only=True)
        log("CALENDAR", f"JPX official calendar: {n} entries", "OK")
    except Exception as e:
        log("CALENDAR", f"JPX sync failed: {e}", "ERR")

    try:
        from pipeline.sync_calendar import regenerate_calendar
        n = regenerate_calendar()
        log("CALENDAR", f"Auto-projected calendar: {n} entries", "OK")
    except Exception as e:
        log("CALENDAR", f"Calendar projection failed: {e}", "ERR")


# ============================================================================
# Step 7: Pre-cache news for all companies
# ============================================================================
def step_news():
    from pipeline.news import get_company_news

    log("NEWS", f"Pre-caching news for {TOTAL} companies...")
    conn = get_connection()
    cached = 0

    for i, code in enumerate(ALL_CODES, 1):
        comp = get_company(conn, code)
        if not comp:
            continue

        try:
            news = get_company_news(code, comp["name"], limit=10)
            if news:
                cached += 1
        except Exception:
            pass

        if i % 50 == 0:
            log_progress("NEWS", i, TOTAL, f"{cached} companies cached")

        time.sleep(NEWS_DELAY)

    conn.close()
    log("NEWS", f"Done: {cached} companies with news cached", "OK")


# ============================================================================
# Summary: print final DB stats
# ============================================================================
def print_summary():
    conn = get_connection()
    stats = {}
    for table in ["companies", "documents", "reports", "financial_data", "stock_prices", "earnings_calendar"]:
        try:
            stats[table] = conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]
        except Exception:
            stats[table] = 0

    unique_prices = conn.execute("SELECT COUNT(DISTINCT company_id) c FROM stock_prices").fetchone()["c"]

    # IR disclosure breakdown
    ir_counts = conn.execute(
        """SELECT doc_type, COUNT(*) c FROM documents
           WHERE doc_type IN ('forecast_revision','buyback','dividend_change','ma','equity_issuance','stock_split','partnership','ir_event')
           GROUP BY doc_type ORDER BY c DESC"""
    ).fetchall()

    conn.close()

    print("\n" + "=" * 60)
    print("  NIKKEI225 AI — DATA SYNC SUMMARY")
    print("=" * 60)
    print(f"  Companies:          {stats['companies']:>10,}")
    print(f"  Documents:          {stats['documents']:>10,}")
    print(f"  Reports:            {stats['reports']:>10,}")
    print(f"  Financial data:     {stats['financial_data']:>10,}")
    print(f"  Stock prices:       {stats['stock_prices']:>10,}  ({unique_prices} companies)")
    print(f"  Earnings calendar:  {stats['earnings_calendar']:>10,}")
    print()
    if ir_counts:
        print("  IR Disclosures:")
        for r in ir_counts:
            print(f"    {r['doc_type']:25s} {r['c']:>6,}")
    print()

    # Disk usage
    db_path = BASE_DIR / "nikkei225-ai" / "data" / "nikkei225ai.db"
    db_size = db_path.stat().st_size / (1024 * 1024) if db_path.exists() else 0
    pdf_size = sum(f.stat().st_size for f in KESSAN_OUTPUT_DIR.rglob("*.pdf")) / (1024 * 1024)
    edinet_dir = BASE_DIR / "data" / "edinet"
    edinet_size = sum(f.stat().st_size for f in edinet_dir.rglob("*") if f.is_file()) / (1024 * 1024) if edinet_dir.exists() else 0

    print(f"  Disk usage:")
    print(f"    SQLite DB:        {db_size:>8.1f} MB")
    print(f"    決算短信 PDFs:     {pdf_size:>8.1f} MB")
    print(f"    EDINET data:      {edinet_size:>8.1f} MB")
    print(f"    Total:            {db_size + pdf_size + edinet_size:>8.1f} MB")
    print("=" * 60)


# ============================================================================
# Main
# ============================================================================
STEPS = {
    "init": step_init,
    "kessan": step_kessan,
    "ir": step_ir,
    "prices": step_prices,
    "edinet": step_edinet,
    "calendar": step_calendar,
    "news": step_news,
}

ALL_STEPS = ["init", "kessan", "ir", "prices", "edinet", "calendar", "news"]


def main():
    parser = argparse.ArgumentParser(description="Nikkei225 AI — Full Data Sync")
    parser.add_argument("--step", choices=list(STEPS.keys()), help="Run only this step")
    parser.add_argument("--resume", action="store_true", help="Skip already-fetched data")
    parser.add_argument("--summary", action="store_true", help="Just print DB summary")
    args = parser.parse_args()

    if args.summary:
        print_summary()
        return

    start = time.time()
    print()
    print("=" * 60)
    print("  NIKKEI225 AI — FULL DATA SYNC")
    print(f"  Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Companies: {TOTAL}")
    print(f"  Resume mode: {'ON' if args.resume else 'OFF'}")
    print("=" * 60)
    print()

    if args.step:
        steps = [args.step]
    else:
        steps = ALL_STEPS

    for step_name in steps:
        step_start = time.time()
        log("MAIN", f"{'='*40}")
        log("MAIN", f"Starting step: {step_name.upper()}")
        log("MAIN", f"{'='*40}")

        func = STEPS[step_name]
        try:
            if step_name in ("kessan", "ir", "prices", "edinet"):
                func(resume=args.resume)
            else:
                func()
        except KeyboardInterrupt:
            log("MAIN", f"Step {step_name} interrupted by user. Continuing to next step...", "WAIT")
        except Exception as e:
            log("MAIN", f"Step {step_name} failed: {e}", "ERR")

        elapsed = time.time() - step_start
        log("MAIN", f"Step {step_name} completed in {elapsed:.0f}s")
        print()

    total_elapsed = time.time() - start
    log("MAIN", f"All steps completed in {total_elapsed:.0f}s ({total_elapsed/60:.1f} min)")
    print()
    print_summary()


if __name__ == "__main__":
    main()
