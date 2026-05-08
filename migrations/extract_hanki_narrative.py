#!/usr/bin/env python3
"""Extract narrative + numeric series from EDINET 半期報告書 (hanki_report) XBRL CSVs.

Why this matters: Japan FSA reform abolished Q1/Q3 quarterly_report from 2025;
hanki_report (semi-annual) is the new mandatory EDINET filing. Going forward
this is the deepest narrative source for half-year reporting.

The existing extractor in sync_all.py only matches `jpcrp*asr*` (annual). This
script handles `jpcrp*ssr*` (semi-annual) using the same tag-extraction logic.

Reads XBRL CSVs from data/edinet/documents/{doc_id}/XBRL_TO_CSV/jpcrp*ssr*.csv
Writes to documents.metadata + documents.text_extracted=1.

Idempotent: skips docs that already have metadata.
"""
from __future__ import annotations

import csv as _csv
import html as _html
import json
import os
import re
import time
from pathlib import Path

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")
PG_URL = os.environ["SUPABASE_DB_URL"]


def _parse_xbrl_csv(csv_path: Path) -> dict:
    """Return same shape as sync_all._parse_edinet_csv (extracted summary dict)."""
    summary: dict = {
        "revenue_history": [], "profit_history": [],
        "description": "", "risks": "", "employees": None,
        "total_assets": [], "net_assets": [], "equity_ratio": [], "roe": [],
        "operating_revenue": [], "operating_profit": [], "ordinary_profit": [],
        "pretax_profit": [], "comprehensive_income": [],
        "operating_cf": [], "investing_cf": [], "financing_cf": [], "cash_and_equivalents": [],
        "eps": [], "diluted_eps": [], "bps": [], "dps": [], "interim_dps": [],
        "per": [],
        "dividend_policy": "", "business_overview": "", "management_policy": "",
    }

    def _append_numeric(target_list, period, val, label):
        try:
            target_list.append({"period": period, "value": int(val), "label": label})
        except (ValueError, TypeError):
            try:
                target_list.append({"period": period, "value": float(val), "label": label})
            except (ValueError, TypeError):
                pass

    data: dict = {}
    try:
        with open(csv_path, "r", encoding="utf-16") as f:
            reader = _csv.reader(f, delimiter="\t")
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
        return {}

    for key, item in data.items():
        tag, period, val, label = item["tag"], item["period"], item["value"], item["label"]
        short_tag = tag.split(":")[-1] if ":" in tag else tag

        if ("Revenue" in short_tag or "NetSales" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["revenue_history"], period, val, label)
        elif "OperatingRevenue" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["operating_revenue"], period, val, label)
        elif ("ProfitLossAttributable" in short_tag or "NetIncomeLoss" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["profit_history"], period, val, label)
        elif ("OperatingIncomeLoss" in short_tag or "OperatingProfitLoss" in short_tag) and "Summary" in short_tag:
            _append_numeric(summary["operating_profit"], period, val, label)
        elif "OrdinaryIncome" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["ordinary_profit"], period, val, label)
        elif "ProfitLossBeforeTax" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["pretax_profit"], period, val, label)
        elif "ComprehensiveIncome" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["comprehensive_income"], period, val, label)
        elif "TotalAssets" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["total_assets"], period, val, label)
        elif "NetAssets" in short_tag and "Summary" in short_tag and "PerShare" not in short_tag:
            _append_numeric(summary["net_assets"], period, val, label)
        elif "EquityToAssetRatio" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["equity_ratio"], period, val, label)
        elif "RateOfReturnOnEquity" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["roe"], period, val, label)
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
        elif "PriceEarningsRatio" in short_tag and "Summary" in short_tag:
            _append_numeric(summary["per"], period, val, label)
        elif "NumberOfEmployees" in short_tag:
            try:
                summary["employees"] = int(val)
            except (ValueError, TypeError):
                pass
        elif "DescriptionOfBusiness" in short_tag and len(val) > 50:
            summary["description"] = _html.unescape(val)[:800]
        elif "BusinessRisks" in short_tag and len(val) > 50:
            summary["risks"] = _html.unescape(val)[:1500]
        elif "DividendPolicy" in short_tag and "TextBlock" in short_tag and len(val) > 20:
            summary["dividend_policy"] = _html.unescape(val)[:500]
        elif "ManagementPolicy" in short_tag and len(val) > 50:
            summary["management_policy"] = _html.unescape(val)[:500]

    return {k: v for k, v in summary.items() if v}


def main():
    pg = psycopg2.connect(PG_URL)
    with pg.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("""
            SELECT id, pdf_path FROM documents
            WHERE doc_type = 'hanki_report'
              AND pdf_path IS NOT NULL
              AND metadata IS NULL
            ORDER BY filing_date DESC NULLS LAST
        """)
        jobs = cur.fetchall()

    if not jobs:
        print("No hanki_report docs to extract.")
        pg.close()
        return

    print(f"Extracting narrative from {len(jobs):,} hanki_report XBRL CSVs...")
    start = time.time()
    written = errors = no_csv = 0

    with pg.cursor() as cur:
        for i, row in enumerate(jobs, 1):
            doc_id = row["id"]
            base = Path(row["pdf_path"])
            if not base.is_dir():
                no_csv += 1
                continue
            xbrl_dir = base / "XBRL_TO_CSV"
            csv_files = []
            if xbrl_dir.exists():
                # ssr = semi-annual securities report (post-2024 FSA reform)
                # q2r = legacy Q2 quarterly report (pre-reform)
                # jpsps = special filings (foreign issuers etc.)
                for pat in ("jpcrp*ssr*.csv", "jpcrp*q2r*.csv", "jpsps*ssr*.csv"):
                    csv_files.extend(xbrl_dir.glob(pat))
            if not csv_files:
                no_csv += 1
                continue
            try:
                summary = _parse_xbrl_csv(csv_files[0])
            except Exception as e:
                errors += 1
                continue
            if not summary:
                no_csv += 1
                continue
            cur.execute(
                "UPDATE documents SET metadata = %s::jsonb, text_extracted = 1 WHERE id = %s",
                (json.dumps(summary, ensure_ascii=False), doc_id),
            )
            written += 1
            if written % 50 == 0:
                pg.commit()
                rate = i / (time.time() - start)
                eta = (len(jobs) - i) / rate if rate else 0
                print(f"  [{i:>4}/{len(jobs)}]  written={written}  no_csv={no_csv}  err={errors}  "
                      f"rate={rate:.1f}/s  eta={eta/60:.1f}min", end="\r", flush=True)
        pg.commit()

    print()
    print(f"Done in {(time.time()-start)/60:.1f}min. Written: {written}  no_csv: {no_csv}  errors: {errors}")
    pg.close()


if __name__ == "__main__":
    main()
