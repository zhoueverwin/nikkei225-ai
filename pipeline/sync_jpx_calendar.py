"""
Sync JPX official 決算発表予定日 calendar.

JPX publishes weekly Excel files of upcoming earnings dates for all listed companies.
Source: https://www.jpx.co.jp/listing/event-schedules/financial-announcement/

No auth, no API key. Run this weekly to refresh confirmed earnings dates.
"""

import re
import requests
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import openpyxl

from pipeline.db import get_connection

JPX_LIST_URL = "https://www.jpx.co.jp/listing/event-schedules/financial-announcement/index.html"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# Map JPX 種別 (period type) to our internal codes
PERIOD_MAP = {
    "本決算": "Full Year",
    "第１四半期": "Q1",
    "第1四半期": "Q1",
    "第２四半期": "Q2",
    "第2四半期": "Q2",
    "中間決算": "Q2",
    "第３四半期": "Q3",
    "第3四半期": "Q3",
}


def _find_xlsx_urls() -> list[str]:
    """Scrape JPX page to find current xlsx download URLs."""
    resp = requests.get(JPX_LIST_URL, headers={"User-Agent": USER_AGENT}, timeout=15)
    if resp.status_code != 200:
        print(f"  JPX page fetch failed: {resp.status_code}")
        return []

    # Find all xlsx links (typically kessan02_XXXX.xlsx, kessan03_XXXX.xlsx)
    matches = re.findall(r'href="([^"]*kessan\d*_\d+\.xlsx)"', resp.text)
    urls = []
    for m in matches:
        if m.startswith("/"):
            urls.append(f"https://www.jpx.co.jp{m}")
        else:
            urls.append(m)
    return urls


def _download_xlsx(url: str) -> Path | None:
    """Download xlsx to /tmp."""
    fname = url.rstrip("/").rsplit("/", 1)[-1]
    out_path = Path("/tmp") / f"jpx_{fname}"
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        if resp.status_code == 200:
            out_path.write_bytes(resp.content)
            return out_path
    except Exception as e:
        print(f"  Download error: {e}")
    return None


def _parse_xlsx(xlsx_path: Path) -> list[dict]:
    """Parse JPX earnings xlsx into list of dicts."""
    wb = openpyxl.load_workbook(str(xlsx_path), data_only=True)
    ws = wb.active

    entries = []
    # Header is on row 5, data starts at row 6
    for row in ws.iter_rows(min_row=6, values_only=True):
        if not row or not row[1]:  # need at least a code
            continue

        try:
            date_val = row[0]
            code = str(row[1]).strip()
            name = str(row[2]).strip() if row[2] else ""
            fy_end = row[4]
            period_jp = str(row[7]).strip() if row[7] else ""

            # Convert datetime to date string
            if isinstance(date_val, datetime):
                date_str = date_val.strftime("%Y-%m-%d")
            elif isinstance(date_val, str) and date_val:
                date_str = date_val.split()[0]
            else:
                continue

            # Map period
            period = PERIOD_MAP.get(period_jp, period_jp)

            # Compute fiscal_year (e.g. "2026年3月期" from fy_end)
            if isinstance(fy_end, datetime):
                fy_str = f"{fy_end.year}年{fy_end.month}月期"
            else:
                fy_str = ""

            entries.append({
                "date": date_str,
                "code": code,
                "name": name,
                "fiscal_year": fy_str,
                "fiscal_period": period,
            })
        except (ValueError, IndexError, AttributeError):
            continue

    return entries


def sync_jpx_calendar(nikkei_only: bool = True) -> int:
    """Fetch JPX earnings calendar and store in DB.

    Args:
        nikkei_only: if True, only store Nikkei 225 companies (default)

    Returns:
        Number of entries inserted/updated
    """
    print("Fetching JPX earnings calendar...")
    urls = _find_xlsx_urls()
    if not urls:
        print("  No xlsx URLs found on JPX page")
        return 0

    print(f"  Found {len(urls)} xlsx file(s)")

    all_entries = []
    for url in urls:
        print(f"  Downloading: {url.rsplit('/', 1)[-1]}")
        xlsx_path = _download_xlsx(url)
        if not xlsx_path:
            continue
        entries = _parse_xlsx(xlsx_path)
        print(f"    Parsed {len(entries)} entries")
        all_entries.extend(entries)

    if not all_entries:
        print("  No entries parsed")
        return 0

    # Filter to Nikkei 225 if requested
    conn = get_connection()
    if nikkei_only:
        nikkei_codes = {r["id"] for r in conn.execute("SELECT id FROM companies WHERE is_nikkei225 = 1").fetchall()}
        all_entries = [e for e in all_entries if e["code"] in nikkei_codes]
        print(f"  Filtered to Nikkei 225: {len(all_entries)} entries")

    # Replace all confirmed JPX entries
    conn.execute("DELETE FROM earnings_calendar WHERE source = 'jpx'")
    conn.commit()

    inserted = 0
    for e in all_entries:
        try:
            conn.execute(
                """INSERT OR REPLACE INTO earnings_calendar
                   (id, company_id, expected_date, fiscal_year, fiscal_period, confirmed, source)
                   VALUES (?, ?, ?, ?, ?, 1, 'jpx')""",
                (str(uuid4()), e["code"], e["date"], e["fiscal_year"], e["fiscal_period"]),
            )
            inserted += 1
        except Exception as err:
            print(f"  Insert error for {e['code']}: {err}")

    # Remove auto-projected entries that conflict with JPX (within 7 days for same company+period)
    conn.execute("""
        DELETE FROM earnings_calendar
        WHERE source = 'auto-projected'
          AND EXISTS (
            SELECT 1 FROM earnings_calendar jpx
            WHERE jpx.source = 'jpx'
              AND jpx.company_id = earnings_calendar.company_id
              AND jpx.fiscal_period = earnings_calendar.fiscal_period
              AND ABS(julianday(jpx.expected_date) - julianday(earnings_calendar.expected_date)) < 30
          )
    """)
    conn.commit()
    conn.close()

    print(f"Inserted {inserted} JPX confirmed entries (replaced overlapping projections)")
    return inserted


if __name__ == "__main__":
    sync_jpx_calendar(nikkei_only=True)
