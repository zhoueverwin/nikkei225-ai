#!/usr/bin/env python3
"""Sync market caps for all Nikkei 225 companies via yfinance fast_info.

Writes directly to the market_caps table (idempotent UPSERT). Runs weekly
via com.nikkei225.weekly-sync.plist.

Usage:
    python scripts/sync_market_caps.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.db import get_connection


def main():
    import yfinance as yf

    conn = get_connection()
    codes = [r["id"] for r in conn.execute(
        "SELECT id FROM companies WHERE is_nikkei225 = 1"
    ).fetchall()]
    print(f"Fetching market caps for {len(codes)} companies via yfinance...")

    written = errors = 0
    start = time.time()
    for i, code in enumerate(codes, 1):
        try:
            info = yf.Ticker(f"{code}.T").fast_info
            cap = info.market_cap or info.get("marketCap")
            if cap is None or cap <= 0:
                # fallback: shares × price
                shares = getattr(info, "shares", None) or info.get("shares")
                price = getattr(info, "last_price", None) or info.get("last_price")
                if shares and price:
                    cap = int(shares * price)
            if cap and cap > 0:
                conn.execute(
                    """INSERT INTO market_caps (company_id, market_cap_jpy, fetched_at)
                       VALUES (?, ?, datetime('now'))
                       ON CONFLICT (company_id) DO UPDATE SET
                         market_cap_jpy = excluded.market_cap_jpy,
                         fetched_at = excluded.fetched_at""",
                    (code, int(cap)),
                )
                written += 1
            else:
                errors += 1
        except Exception as e:
            errors += 1
            if errors < 5:
                print(f"  {code} failed: {type(e).__name__}: {str(e)[:80]}")
        if i % 25 == 0:
            conn.commit()
            print(f"  [{i}/{len(codes)}]  written={written}  errors={errors}", end="\r", flush=True)
        # gentle pacing — yfinance fast_info is light but still rate-limits
        time.sleep(0.05)
    conn.commit()
    conn.close()
    print()
    print(f"Done in {(time.time()-start):.1f}s. Written: {written}  Errors: {errors}")


if __name__ == "__main__":
    main()
