#!/usr/bin/env python3
"""Re-extract EDINET XBRL narrative for yuho + hanki + quarterly_report.

Fixes two gaps:
  1. The original extractor truncated 4 fields (description=800, risks=1500, etc.).
     This pass keeps the FULL text — typical risks section is 12-50K chars.
  2. The original extractor pulled only 4 narrative fields. This pass adds the
     ~20 narrative TextBlocks discovered in the XBRL survey (MD&A, governance,
     segments narrative, R&D, key contracts, board, sustainability, etc.).

Idempotent: writes to documents.metadata (preserves existing numeric history
fields). Safe to re-run.
"""
from __future__ import annotations

import csv as _csv
import html as _html
import json
import os
import time
from pathlib import Path

import psycopg2
import psycopg2.extras
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")
PG_URL = os.environ["SUPABASE_DB_URL"]


# Map XBRL short_tag substring → metadata key. Order matters (first match wins).
NARRATIVE_TAGS: list[tuple[str, str]] = [
    # MD&A — the biggest, most-asked-about section
    ("ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlows", "mdna"),
    # Risk factors
    ("BusinessRisksTextBlock", "risks"),
    # Business overview
    ("DescriptionOfBusinessTextBlock", "description"),
    # Strategy / management policy
    ("BusinessPolicyBusinessEnvironmentIssuesToAddressEtc", "management_policy"),
    # Sustainability disclosure
    ("DisclosureOfSustainabilityRelatedFinancialInformation", "sustainability"),
    # Governance
    ("OverviewOfCorporateGovernance", "governance"),
    ("CorporateGovernanceCompanyWithNominatingAndOtherCommittees", "governance_committees"),
    ("CorporateGovernanceCompanyWithCorporateAuditors", "governance_auditors"),
    # Officers / board
    ("InformationAboutOfficersTextBlock", "officers"),
    ("OutsideDirectorsAndOutsideCorporateAuditors", "outside_directors"),
    ("RemunerationForDirectorsAndOtherOfficers", "officer_remuneration"),
    # Audits
    ("AuditsTextBlock", "audits"),
    # Capital structure
    ("ShareholdingsTextBlock", "shareholdings"),
    ("MajorShareholdersTextBlock", "major_shareholders"),
    # Segments narrative (numbers are elsewhere; this is the prose)
    ("NotesSegmentInformationEtcConsolidatedFinancialStatementsTextBlock", "segments_narrative"),
    ("NotesSegmentInformationConsolidatedFinancialStatementsIFRS", "segments_narrative_ifrs"),
    # Operations
    ("ResearchAndDevelopmentActivitiesTextBlock", "rd_activities"),
    ("CriticalContractsForOperationTextBlock", "key_contracts"),
    ("MajorFacilitiesTextBlock", "facilities"),
    ("OverviewOfAffiliatedEntitiesTextBlock", "affiliated_entities"),
    # Employees / HR
    ("InformationAboutEmployeesTextBlock", "employees_info"),
    ("StrategyHumanResources", "hr_strategy"),
    ("PolicyOnHumanResourceDevelopment", "hr_policy"),
    # Other
    ("DividendPolicyTextBlock", "dividend_policy"),
    ("CompanyHistoryTextBlock", "company_history"),
    # Subsequent events (post-period)
    ("NotesSignificantEventsAfterReportingPeriod", "subsequent_events"),
]

# Numeric series — same as sync_all.py extractor (kept so this pass is a superset)
NUMERIC_SERIES_DEFINITIONS = [
    ("revenue_history",      ["Revenue", "NetSales"], lambda t: "Summary" in t),
    ("operating_revenue",    ["OperatingRevenue"],    lambda t: "Summary" in t),
    ("profit_history",       ["ProfitLossAttributable", "NetIncomeLoss"], lambda t: "Summary" in t),
    ("operating_profit",     ["OperatingIncomeLoss", "OperatingProfitLoss"], lambda t: "Summary" in t),
    ("ordinary_profit",      ["OrdinaryIncome"],      lambda t: "Summary" in t),
    ("pretax_profit",        ["ProfitLossBeforeTax"], lambda t: "Summary" in t),
    ("comprehensive_income", ["ComprehensiveIncome"], lambda t: "Summary" in t),
    ("total_assets",         ["TotalAssets"],         lambda t: "Summary" in t),
    ("net_assets",           ["NetAssets"],           lambda t: "Summary" in t and "PerShare" not in t),
    ("equity_ratio",         ["EquityToAssetRatio"],  lambda t: "Summary" in t),
    ("roe",                  ["RateOfReturnOnEquity"], lambda t: "Summary" in t),
    ("operating_cf",         ["NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivitiesIFRS"], lambda t: "Summary" in t),
    ("investing_cf",         ["NetCashProvidedByUsedInInvestingActivities", "CashFlowsFromUsedInInvestingActivitiesIFRS"], lambda t: "Summary" in t),
    ("financing_cf",         ["NetCashProvidedByUsedInFinancingActivities", "CashFlowsFromUsedInFinancingActivitiesIFRS"], lambda t: "Summary" in t),
    ("cash_and_equivalents", ["CashAndCashEquivalents"], lambda t: "Summary" in t),
    ("eps",                  ["BasicEarnings"],       lambda t: "Summary" in t),
    ("diluted_eps",          ["DilutedEarnings"],     lambda t: "Summary" in t),
    ("bps",                  ["NetAssetsPerShare"],   lambda t: "Summary" in t),
    ("dps",                  ["DividendPaidPerShare"], lambda t: "Summary" in t and "Interim" not in t),
    ("interim_dps",          ["InterimDividendPaidPerShare"], lambda t: "Summary" in t),
    ("per",                  ["PriceEarningsRatio"],  lambda t: "Summary" in t),
]

XBRL_GLOBS_BY_DOC_TYPE = {
    "yuho":             ["jpcrp*asr*.csv"],
    "hanki_report":     ["jpcrp*ssr*.csv", "jpcrp*q2r*.csv", "jpsps*ssr*.csv"],
    "quarterly_report": ["jpcrp*q1r*.csv", "jpcrp*q3r*.csv", "jpcrp*qsr*.csv"],
}


def _parse_xbrl(csv_path: Path) -> dict:
    summary: dict = {f"{key}": [] for key, _, _ in NUMERIC_SERIES_DEFINITIONS}
    summary["employees"] = None

    def _append_numeric(target_list, period, val, label):
        try:
            target_list.append({"period": period, "value": int(val), "label": label})
        except (ValueError, TypeError):
            try:
                target_list.append({"period": period, "value": float(val), "label": label})
            except (ValueError, TypeError):
                pass

    try:
        with open(csv_path, "r", encoding="utf-16") as f:
            reader = _csv.reader(f, delimiter="\t")
            rows = list(reader)
    except Exception:
        return {}

    for row in rows:
        if len(row) < 9:
            continue
        tag = row[0].strip().strip('"')
        label = row[1].strip().strip('"')
        period = row[2].strip().strip('"')
        val = row[8].strip().strip('"')
        if not val or not tag:
            continue
        short = tag.split(":")[-1] if ":" in tag else tag

        # Numeric series
        for key, substrs, period_filter in NUMERIC_SERIES_DEFINITIONS:
            if any(s in short for s in substrs) and period_filter(short):
                _append_numeric(summary[key], period, val, label)
                break

        # Employees scalar
        if "NumberOfEmployees" in short and not "TextBlock" in short:
            try:
                summary["employees"] = int(val)
            except (ValueError, TypeError):
                pass

        # Narrative TextBlocks (no truncation; first non-empty wins per key)
        if len(val) > 100:
            for substr, key in NARRATIVE_TAGS:
                if substr in short:
                    if key not in summary or not summary.get(key):
                        summary[key] = _html.unescape(val)
                    break

    return {k: v for k, v in summary.items() if v}


def _process(doc_type: str, jobs: list, pg) -> tuple[int, int, int]:
    if not jobs:
        return 0, 0, 0
    print(f"  {doc_type}: {len(jobs):,} docs to process")
    globs = XBRL_GLOBS_BY_DOC_TYPE.get(doc_type, [])
    written = no_csv = errors = 0
    start = time.time()
    with pg.cursor() as cur:
        for i, row in enumerate(jobs, 1):
            base = Path(row["pdf_path"])
            if not base.is_dir():
                no_csv += 1
                continue
            xbrl_dir = base / "XBRL_TO_CSV"
            csv_files = []
            for pat in globs:
                csv_files.extend(xbrl_dir.glob(pat))
            if not csv_files:
                no_csv += 1
                continue
            try:
                summary = _parse_xbrl(csv_files[0])
            except Exception:
                errors += 1
                continue
            if not summary:
                no_csv += 1
                continue
            cur.execute(
                "UPDATE documents SET metadata = %s::jsonb, text_extracted = 1 WHERE id = %s",
                (json.dumps(summary, ensure_ascii=False), row["id"]),
            )
            written += 1
            if written % 50 == 0:
                pg.commit()
                rate = i / (time.time() - start)
                eta = (len(jobs) - i) / rate if rate else 0
                print(f"    [{i:>4}/{len(jobs)}]  written={written}  no_csv={no_csv}  err={errors}  "
                      f"rate={rate:.1f}/s  eta={eta:.0f}s", end="\r", flush=True)
        pg.commit()
    print()
    print(f"  → {doc_type}: written {written}, no_csv {no_csv}, errors {errors}, took {time.time()-start:.1f}s")
    return written, no_csv, errors


def main():
    pg = psycopg2.connect(PG_URL)
    total_written = 0
    for doc_type in ["yuho", "hanki_report", "quarterly_report"]:
        with pg.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT id, pdf_path FROM documents
                WHERE doc_type = %s AND pdf_path IS NOT NULL
                ORDER BY filing_date DESC NULLS LAST
            """, (doc_type,))
            jobs = cur.fetchall()
        w, _, _ = _process(doc_type, jobs, pg)
        total_written += w
    pg.close()
    print(f"\nTotal: {total_written:,} documents updated.")


if __name__ == "__main__":
    main()
