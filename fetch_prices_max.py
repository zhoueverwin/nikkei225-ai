"""Fetch maximum available price history for all Nikkei 225 companies via yfinance."""
import time
import yfinance as yf
from nikkei225_list import NIKKEI225_STOCKS
from pipeline.db import get_connection, upsert_stock_price

conn = get_connection()
total = len(NIKKEI225_STOCKS)
inserted = 0
errors = 0

for i, (code, name, _) in enumerate(NIKKEI225_STOCKS, 1):
    ticker = f"{code}.T"
    try:
        df = yf.Ticker(ticker).history(period="max")
        if df.empty:
            print(f"  [{i}/{total}] {code} — no data")
            errors += 1
            continue
        n = 0
        for date, row in df.iterrows():
            date_str = date.strftime("%Y-%m-%d")
            upsert_stock_price(conn,
                company_id=code, date=date_str,
                open=float(row["Open"]) if row["Open"] else None,
                high=float(row["High"]) if row["High"] else None,
                low=float(row["Low"]) if row["Low"] else None,
                close=float(row["Close"]) if row["Close"] else None,
                volume=int(row["Volume"]) if row["Volume"] else None,
            )
            n += 1
        conn.commit()
        inserted += n
        print(f"  [{i}/{total}] {code} {name} — {n} bars")
    except Exception as e:
        print(f"  [{i}/{total}] {code} ERROR: {e}")
        errors += 1
    time.sleep(0.3)

conn.close()
total_rows = get_connection().execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0]
print(f"\nDone. inserted={inserted}, errors={errors}, total_in_db={total_rows}")
