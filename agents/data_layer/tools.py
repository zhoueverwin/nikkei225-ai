"""
Typed tool registry — wraps pipeline/ functions into clean interfaces for agents.

Agents call these methods to fetch data. Each method creates its own DB connection
and returns typed objects from agents.shared.types.
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

# Ensure project root is on sys.path for pipeline imports
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from pipeline.db import (
    get_connection,
    get_company as _db_get_company,
    get_financial_data as _db_get_financial_data,
    get_financial_history as _db_get_financial_history,
    get_latest_report as _db_get_latest_report,
    get_stock_prices as _db_get_stock_prices,
)
from pipeline.news import get_company_news as _get_company_news

from agents.shared.types import (
    CompanyGuidance,
    FinancialAnalyzerInput,
    PeriodMetrics,
)


def _safe_decimal(val) -> Decimal:
    """Convert a value to Decimal, returning Decimal(0) for None/missing."""
    if val is None:
        return Decimal(0)
    try:
        return Decimal(str(val))
    except Exception:
        return Decimal(0)


def _extract_period_metrics(fd_row: dict) -> PeriodMetrics:
    """Convert a financial_data row (with parsed ``data`` JSON) into a PeriodMetrics.

    The ``data`` JSON has nested structures like:
      pl.revenue.current, pl.operating_profit.current, pl.net_income.current
      per_share.eps.current, per_share.dps_interim, per_share.dps_annual
    """
    data = fd_row.get("data", {})
    if isinstance(data, str):
        data = json.loads(data)

    pl = data.get("pl", {})
    per_share = data.get("per_share", {})

    # Extract fiscal period label
    fiscal_year = data.get("fiscal_year") or fd_row.get("fiscal_year", "")
    fiscal_period = data.get("fiscal_period") or fd_row.get("fiscal_period", "")
    period_label = f"{fiscal_year} {fiscal_period}".strip()

    # P&L current values
    revenue = pl.get("revenue", {}).get("current")
    operating_profit = pl.get("operating_profit", {}).get("current")
    ordinary_profit = pl.get("ordinary_profit", {}).get("current")
    net_income = pl.get("net_income", {}).get("current")

    # Per-share
    eps = per_share.get("eps", {}).get("current")

    # Dividend — try dps_interim first, then dps_annual
    dps = per_share.get("dps_interim") or per_share.get("dps_annual")

    return PeriodMetrics(
        fiscal_period=period_label,
        revenue=_safe_decimal(revenue),
        operating_profit=_safe_decimal(operating_profit),
        ordinary_profit=_safe_decimal(ordinary_profit),
        net_income=_safe_decimal(net_income),
        eps=_safe_decimal(eps),
        dividend_per_share=Decimal(str(dps)) if dps is not None else None,
        extra={
            "accounting_standard": data.get("accounting_standard", ""),
            "unit": data.get("unit", 1_000_000),
        },
    )


def _extract_guidance(data: dict) -> CompanyGuidance | None:
    """Extract company guidance forecasts from the data JSON, if available."""
    forecasts = data.get("forecasts", {})
    if not forecasts:
        return None

    rev = forecasts.get("revenue")
    op = forecasts.get("operating_profit")
    ni = forecasts.get("net_income")

    # Only return guidance if at least one forecast value exists
    if rev is None and op is None and ni is None:
        return None

    fiscal_year = data.get("fiscal_year", "")
    return CompanyGuidance(
        fiscal_year=fiscal_year,
        revenue_forecast=_safe_decimal(rev),
        operating_profit_forecast=_safe_decimal(op),
        net_income_forecast=_safe_decimal(ni),
    )


class Tools:
    """Stateless tool registry. Creates DB connections per call."""

    def get_company(self, code: str) -> dict | None:
        """Return company info dict for the given ticker code."""
        conn = get_connection()
        try:
            return _db_get_company(conn, code)
        finally:
            conn.close()

    def get_latest_financials(self, code: str) -> FinancialAnalyzerInput:
        """Build a FinancialAnalyzerInput from DB for a company.

        Queries the latest financial_data row plus history to populate
        current_period, previous_quarter, same_quarter_last_year, and guidance.
        """
        conn = get_connection()
        try:
            # Get company name
            company = _db_get_company(conn, code)
            company_name = company["name"] if company else code

            # Latest financial data
            latest = _db_get_financial_data(conn, code)
            if not latest:
                raise ValueError(f"No financial data found for company {code}")

            data = latest["data"]
            if isinstance(data, str):
                data = json.loads(data)

            current_period = _extract_period_metrics(latest)

            # History for comparison periods
            history = _db_get_financial_history(conn, code, limit=10)

            previous_quarter: PeriodMetrics | None = None
            same_quarter_ly: PeriodMetrics | None = None

            current_fy = latest.get("fiscal_year", "")
            current_fp = latest.get("fiscal_period", "")

            for row in history:
                if row["id"] == latest["id"]:
                    continue  # skip the current row

                row_fy = row.get("fiscal_year", "")
                row_fp = row.get("fiscal_period", "")

                # Same quarter last year: same fiscal_period, different fiscal_year
                if row_fp == current_fp and row_fy != current_fy and same_quarter_ly is None:
                    same_quarter_ly = _extract_period_metrics(row)

                # Previous quarter: same fiscal_year, different period (first match)
                if row_fy == current_fy and row_fp != current_fp and previous_quarter is None:
                    previous_quarter = _extract_period_metrics(row)

                # If we haven't found same_quarter_ly yet and this is a different year, take it
                if previous_quarter is not None and same_quarter_ly is not None:
                    break

            # Guidance
            guidance = _extract_guidance(data)

            return FinancialAnalyzerInput(
                company_ticker=code,
                company_name=company_name,
                current_period=current_period,
                previous_quarter=previous_quarter,
                same_quarter_last_year=same_quarter_ly,
                company_guidance=guidance,
            )
        finally:
            conn.close()

    def get_financial_history(self, code: str, limit: int = 8) -> list[PeriodMetrics]:
        """Return historical PeriodMetrics for a company.

        Args:
            code: Company ticker.
            limit: Max periods to return.

        Returns:
            List of PeriodMetrics, most recent first.
        """
        conn = get_connection()
        try:
            rows = _db_get_financial_history(conn, code, limit=limit)
            return [_extract_period_metrics(r) for r in rows]
        finally:
            conn.close()

    def get_prices(self, code: str, days: int = 60) -> list[dict]:
        """Return OHLCV stock price data.

        Args:
            code: Company ticker.
            days: Number of trading days to return.

        Returns:
            List of price dicts (date, open, high, low, close, volume).
        """
        conn = get_connection()
        try:
            return _db_get_stock_prices(conn, code, days)
        finally:
            conn.close()

    def get_disclosures(
        self,
        code: str,
        types: list[str] | None = None,
        limit: int = 20,
    ) -> list[dict]:
        """Query documents table for IR disclosures.

        Args:
            code: Company ticker.
            types: Optional doc_type filter list.
            limit: Max results.

        Returns:
            List of document dicts.
        """
        conn = get_connection()
        try:
            if types:
                placeholders = ",".join("?" for _ in types)
                rows = conn.execute(
                    f"""SELECT id, company_id, doc_type, title, filing_date, source
                        FROM documents
                        WHERE company_id = ? AND doc_type IN ({placeholders})
                        ORDER BY filing_date DESC LIMIT ?""",
                    [code] + list(types) + [limit],
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT id, company_id, doc_type, title, filing_date, source
                       FROM documents
                       WHERE company_id = ?
                       ORDER BY filing_date DESC LIMIT ?""",
                    (code, limit),
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_news(self, code: str, limit: int = 15) -> list[dict]:
        """Fetch recent news for a company.

        Args:
            code: Company ticker.
            limit: Max news items.

        Returns:
            List of news dicts (title, link, source, publishedAt, snippet).
        """
        # get_company_news requires company name for search queries
        company = self.get_company(code)
        company_name = company["name"] if company else code
        return _get_company_news(code, company_name, limit=limit)

    def get_edinet_data(self, code: str) -> dict | None:
        """Query documents table for the latest yuho (有価証券報告書).

        Args:
            code: Company ticker.

        Returns:
            Document dict or None.
        """
        conn = get_connection()
        try:
            row = conn.execute(
                """SELECT * FROM documents
                   WHERE company_id = ? AND doc_type = 'yuho'
                   ORDER BY filing_date DESC LIMIT 1""",
                (code,),
            ).fetchone()
            if row:
                d = dict(row)
                # Parse metadata JSON if present
                if d.get("metadata"):
                    try:
                        d["metadata"] = json.loads(d["metadata"])
                    except (json.JSONDecodeError, TypeError):
                        pass
                return d
            return None
        finally:
            conn.close()

    def get_existing_report(self, code: str) -> dict | None:
        """Return the latest free-tier report for a company.

        Args:
            code: Company ticker.

        Returns:
            Report dict with parsed report_data, or None.
        """
        conn = get_connection()
        try:
            return _db_get_latest_report(conn, code, tier="free")
        finally:
            conn.close()
