"""
Automated earnings calendar generator.

Sources (in order of preference):
  1. TDnet historical announcements (most accurate)
  2. Pattern projection from previous year's filing dates
  3. Sector default (45 days after quarter end for most companies)

For each Nikkei 225 company, we predict the next 4 quarters of earnings dates.
"""

from datetime import datetime, timedelta
from uuid import uuid4

from pipeline.db import get_connection


# Default fiscal year ends by company code (most are March)
# Format: month number (1-12)
def infer_fiscal_year_end(code: str, conn) -> int:
    """Try to infer fiscal year end month from existing 決算短信 documents."""
    rows = conn.execute(
        """SELECT fiscal_year, fiscal_period FROM documents
           WHERE company_id = ? AND doc_type = 'kessan_tanshin'
           ORDER BY filing_date DESC LIMIT 5""",
        (code,),
    ).fetchall()

    for r in rows:
        fy = (r["fiscal_year"] or "").replace("１", "1").replace("２", "2").replace("３", "3").replace("４", "4").replace("５", "5").replace("６", "6").replace("７", "7").replace("８", "8").replace("９", "9").replace("０", "0")
        # Match patterns like "2026年3月期", "2025年12月期", "2026年1月期"
        import re
        m = re.search(r"(\d{1,2})月期", fy)
        if m:
            return int(m.group(1))
    # Default: March (most common Japanese fiscal year)
    return 3


def project_quarter_dates(fiscal_year_end_month: int, base_year: int = None) -> list[dict]:
    """Project 4 quarter end dates + typical reporting dates.

    Japanese reporting pattern:
      - Q1 reports: ~45 days after Q1 end
      - Q2 (中間): ~45 days after Q2 end
      - Q3: ~45 days after Q3 end
      - Full year: ~45-60 days after year end
    """
    if base_year is None:
        base_year = datetime.now().year

    # Year end month + period -> quarter end month
    # If FY ends March (3), then:
    #   Q1 ends June (6), Q2 ends Sept (9), Q3 ends Dec (12), FY ends March (3 next year)
    quarters = []
    for q_offset, period_label in [(3, "Q1"), (6, "Q2"), (9, "Q3"), (12, "Full Year")]:
        end_month = ((fiscal_year_end_month + q_offset - 1) % 12) + 1
        # Year adjustment: if quarter end month is BEFORE fiscal year end, it's next year
        if fiscal_year_end_month == 12:  # December year-end
            year = base_year if end_month <= 12 else base_year + 1
        else:
            # Standard: FY ends March → Q1 in June (same year), FY end = March next year
            if end_month >= fiscal_year_end_month + 1 or end_month < fiscal_year_end_month:
                year = base_year if end_month > fiscal_year_end_month else base_year + 1
            else:
                year = base_year + 1

        # Reporting date: 45 days after quarter end (typical)
        delay = 60 if period_label == "Full Year" else 45

        # Last day of end_month
        if end_month == 12:
            quarter_end_date = datetime(year, 12, 31)
        else:
            next_month_first = datetime(year, end_month + 1, 1) if end_month < 12 else datetime(year + 1, 1, 1)
            quarter_end_date = next_month_first - timedelta(days=1)

        report_date = quarter_end_date + timedelta(days=delay)
        # Adjust to weekday (no weekends)
        while report_date.weekday() >= 5:
            report_date += timedelta(days=1)

        quarters.append({
            "period": period_label,
            "quarter_end": quarter_end_date.strftime("%Y-%m-%d"),
            "report_date": report_date.strftime("%Y-%m-%d"),
        })
    return quarters


def get_historical_filing_pattern(code: str, conn) -> dict:
    """Look at past 2 years of filings to predict this year's report dates more accurately."""
    rows = conn.execute(
        """SELECT fiscal_year, fiscal_period, filing_date FROM documents
           WHERE company_id = ? AND doc_type = 'kessan_tanshin'
             AND filing_date IS NOT NULL
           ORDER BY filing_date DESC LIMIT 8""",
        (code,),
    ).fetchall()

    # Map fiscal_period -> list of (year, month, day)
    pattern = {}
    for r in rows:
        try:
            fp = r["fiscal_period"] or ""
            # Normalize period
            if "1" in fp and "1" in fp.split()[0] if fp.split() else False:
                key = "Q1"
            elif "2" in fp or "中間" in fp:
                key = "Q2"
            elif "3" in fp:
                key = "Q3"
            else:
                key = "Full Year"

            d = datetime.strptime(r["filing_date"], "%Y-%m-%d")
            pattern.setdefault(key, []).append(d)
        except (ValueError, KeyError, AttributeError):
            continue

    return pattern


def regenerate_calendar():
    """Build earnings calendar for all Nikkei 225 companies for next 6 months."""
    conn = get_connection()

    # Clear existing seeded entries (keep only confirmed=1 from manual sources)
    conn.execute("DELETE FROM earnings_calendar WHERE source = 'auto-projected'")
    conn.commit()

    # Get all Nikkei 225 companies
    companies = conn.execute("SELECT id, name, sector FROM companies WHERE is_nikkei225 = 1").fetchall()

    today = datetime.now()
    six_months = today + timedelta(days=180)

    added = 0
    for c in companies:
        code = c["id"]

        # Infer fiscal year end
        fy_end_month = infer_fiscal_year_end(code, conn)

        # Get historical pattern
        pattern = get_historical_filing_pattern(code, conn)

        # Project this year's quarters
        current_year = today.year
        quarters = project_quarter_dates(fy_end_month, base_year=current_year)
        # Also project next year's Q1 + Q2 if we're early in the year
        next_year_quarters = project_quarter_dates(fy_end_month, base_year=current_year + 1)
        all_projections = quarters + next_year_quarters

        # Refine using historical pattern
        for proj in all_projections:
            period = proj["period"]
            report_date_str = proj["report_date"]
            report_dt = datetime.strptime(report_date_str, "%Y-%m-%d")

            # Skip past dates and dates beyond 6 months
            if report_dt < today or report_dt > six_months:
                continue

            # Refine using historical: if we have past dates for this period, use the most recent
            # day-of-year as a hint
            if period in pattern and pattern[period]:
                hist_date = pattern[period][0]  # most recent
                # Project the hist_date forward by 1 year if it's in the past
                projected = hist_date.replace(year=report_dt.year)
                if projected < today:
                    projected = hist_date.replace(year=report_dt.year + 1)
                # Use historical projection if it's within reasonable range
                if abs((projected - report_dt).days) < 30:
                    report_date_str = projected.strftime("%Y-%m-%d")

            try:
                conn.execute(
                    """INSERT OR IGNORE INTO earnings_calendar
                       (id, company_id, expected_date, fiscal_year, fiscal_period, confirmed, source)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(uuid4()),
                        code,
                        report_date_str,
                        f"{report_dt.year}年{fy_end_month}月期",
                        period,
                        0,  # not confirmed (auto-projected)
                        "auto-projected",
                    ),
                )
                added += 1
            except Exception:
                pass

    conn.commit()
    conn.close()
    print(f"Generated {added} earnings calendar entries for {len(companies)} companies")
    return added


if __name__ == "__main__":
    regenerate_calendar()
