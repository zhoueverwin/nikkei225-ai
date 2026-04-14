"""
Sync stock prices from yfinance into the local SQLite database.
"""

import time
from datetime import datetime, timedelta

import yfinance as yf

from config import REQUEST_INTERVAL
from pipeline.db import get_connection, upsert_stock_price, get_company


def sync_stock(company_code: str, days: int = 90):
    """Fetch and store OHLCV data for a single stock."""
    conn = get_connection()
    company = get_company(conn, company_code)
    if not company:
        print(f"  Company {company_code} not found in DB")
        conn.close()
        return 0

    ticker = f"{company_code}.T"
    end = datetime.now()
    start = end - timedelta(days=days)

    try:
        stock = yf.Ticker(ticker)
        df = stock.history(start=start.strftime("%Y-%m-%d"), end=end.strftime("%Y-%m-%d"))
    except Exception as e:
        print(f"  Error fetching {ticker}: {e}")
        conn.close()
        return 0

    if df.empty:
        print(f"  No data for {ticker}")
        conn.close()
        return 0

    count = 0
    for date, row in df.iterrows():
        upsert_stock_price(
            conn,
            company_id=company_code,
            date=date.strftime("%Y-%m-%d"),
            open=round(row["Open"], 2),
            high=round(row["High"], 2),
            low=round(row["Low"], 2),
            close=round(row["Close"], 2),
            volume=int(row["Volume"]) if row["Volume"] else None,
        )
        count += 1

    conn.commit()
    conn.close()
    print(f"  {company_code} {company['name']}: {count} days synced")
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
