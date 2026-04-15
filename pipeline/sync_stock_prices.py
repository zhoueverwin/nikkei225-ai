"""
Sync stock prices into the local SQLite database.

Source priority:
  1. J-Quants (JPX official, free plan, requires registration) — best
  2. yfinance (Yahoo Finance) — fallback, with outlier detection
"""

import time
from datetime import datetime, timedelta

from config import REQUEST_INTERVAL
from pipeline.db import get_connection, upsert_stock_price, get_company
from pipeline import jquants


def _filter_outliers(quotes: list[dict]) -> list[dict]:
    """Remove obvious data anomalies (price >50% different from neighbors).

    yfinance occasionally returns split-adjustment artifacts or bad ticks.
    """
    if len(quotes) < 5:
        return quotes

    closes = [q["close"] for q in quotes if q.get("close")]
    if not closes:
        return quotes

    sorted_closes = sorted(closes)
    median = sorted_closes[len(sorted_closes) // 2]

    cleaned = []
    for q in quotes:
        c = q.get("close")
        if c and median > 0 and abs(c - median) / median > 0.5:
            # Anomaly: skip
            continue
        cleaned.append(q)
    return cleaned


def _sync_via_jquants(conn, company_code: str, company: dict, days: int) -> int:
    """Sync via J-Quants API."""
    quotes = jquants.get_daily_prices(company_code, days=days)
    if not quotes:
        return 0

    count = 0
    for q in quotes:
        if q["close"] is None:
            continue
        upsert_stock_price(
            conn,
            company_id=company_code,
            date=q["date"],
            open=round(q["open"], 2) if q["open"] else None,
            high=round(q["high"], 2) if q["high"] else None,
            low=round(q["low"], 2) if q["low"] else None,
            close=round(q["close"], 2),
            volume=q["volume"],
        )
        count += 1
    return count


def _sync_via_yfinance(conn, company_code: str, company: dict, days: int) -> int:
    """Sync via Yahoo Finance, with outlier filtering."""
    import yfinance as yf

    ticker = f"{company_code}.T"
    end = datetime.now()
    start = end - timedelta(days=days)

    try:
        stock = yf.Ticker(ticker)
        df = stock.history(start=start.strftime("%Y-%m-%d"), end=end.strftime("%Y-%m-%d"))
    except Exception as e:
        print(f"  Error fetching {ticker} via yfinance: {e}")
        return 0

    if df.empty:
        return 0

    # Build quotes list for outlier filtering
    quotes = []
    for date, row in df.iterrows():
        try:
            quotes.append({
                "date": date.strftime("%Y-%m-%d"),
                "open": round(row["Open"], 2),
                "high": round(row["High"], 2),
                "low": round(row["Low"], 2),
                "close": round(row["Close"], 2),
                "volume": int(row["Volume"]) if row["Volume"] else None,
            })
        except (KeyError, ValueError):
            continue

    # Filter outliers (split adjustments, bad ticks)
    quotes = _filter_outliers(quotes)

    count = 0
    for q in quotes:
        upsert_stock_price(
            conn,
            company_id=company_code,
            date=q["date"],
            open=q["open"], high=q["high"], low=q["low"], close=q["close"],
            volume=q["volume"],
        )
        count += 1
    return count


def sync_stock(company_code: str, days: int = 90, prefer: str = None):
    """Fetch and store OHLCV data for a single stock.

    Tries J-Quants → yfinance, using first one that returns data.

    Args:
        company_code: 4-digit Japanese stock code
        days: number of days to fetch
        prefer: force a specific source ("jquants" or "yfinance")
    """
    conn = get_connection()
    company = get_company(conn, company_code)
    if not company:
        print(f"  Company {company_code} not found in DB")
        conn.close()
        return 0

    count = 0
    source = "none"

    if prefer:
        sources = [prefer]
    else:
        sources = []
        if jquants.is_configured():
            sources.append("jquants")
        sources.append("yfinance")

    for src in sources:
        try:
            if src == "jquants" and jquants.is_configured():
                count = _sync_via_jquants(conn, company_code, company, days)
            elif src == "yfinance":
                count = _sync_via_yfinance(conn, company_code, company, days)
            if count > 0:
                source = src
                break
        except Exception as e:
            print(f"  {company_code} {src} error: {e}")
            continue

    conn.commit()
    conn.close()
    print(f"  {company_code} {company['name']}: {count} days synced ({source})")
    return count


def sync_multiple(codes: list[str], days: int = 90):
    """Sync prices for multiple stocks."""
    total = 0
    for i, code in enumerate(codes, 1):
        print(f"  [{i}/{len(codes)}] Syncing {code}...")
        total += sync_stock(code, days)
        if i < len(codes):
            time.sleep(REQUEST_INTERVAL)
    print(f"  Total: {total} price records synced")
    return total
