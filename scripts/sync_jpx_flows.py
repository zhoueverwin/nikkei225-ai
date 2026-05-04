#!/usr/bin/env python3
"""Sync JPX weekly investor-type flows to data/jpx_flows.json.

Scrapes JPX's listing page + archive pages, downloads weekly stock_val_1_*.xls
files, parses each for 海外投資家 / 個人 / 信託銀行 / 投資信託 / 事業法人 net
positions (billion yen, weekly), and persists them as JSON.

Idempotent — weeks already present in the JSON are skipped, so reruns are cheap.

Usage:
    python scripts/sync_jpx_flows.py              # fetch latest (default 13 weeks = ~3 months)
    python scripts/sync_jpx_flows.py --weeks 26   # back 6 months
    python scripts/sync_jpx_flows.py --force      # re-parse even cached weeks

Schedule automatically on macOS (launchd):
    See scripts/com.n225.jpxflows.plist (generated on first run).
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

LISTING_URL = "https://www.jpx.co.jp/markets/statistics-equities/investor-type/index.html"
ARCHIVE_BASE = "https://www.jpx.co.jp/markets/statistics-equities/investor-type/00-00-archives-{n:02d}.html"
BASE_HOST = "https://www.jpx.co.jp"
USER_AGENT = "Mozilla/5.0 (compatible; N225-AI/1.0)"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = PROJECT_ROOT / "data" / "jpx_flows.json"


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def _discover_file_urls(max_pages: int = 3) -> list[str]:
    """Return file paths in newest-first order by scanning the index + archive pages.

    JPX archive-00 holds the current-calendar-year weeks that aren't on the index
    (e.g. Jan-Mar 2026). archive-01 is calendar year N-1, archive-02 is N-2, etc.
    """
    pattern = re.compile(
        r'href="(/markets/statistics-equities/investor-type/[^"]+/stock_val_1_\d+\.xls)"'
    )
    all_paths: list[str] = []
    seen = set()

    # Current/index page, then archive-00 (current-year overflow), then older archives
    for url in [LISTING_URL] + [ARCHIVE_BASE.format(n=i) for i in range(0, max_pages + 1)]:
        try:
            html = _fetch(url).decode("utf-8", errors="replace")
        except Exception as e:
            print(f"  [WARN] {url} → {e}")
            continue
        for m in pattern.findall(html):
            if m not in seen:
                seen.add(m)
                all_paths.append(m)
    return all_paths


def _parse_weekly(data: bytes) -> dict | None:
    """Parse one stock_val_1_*.xls into {week, flows} or None on failure."""
    try:
        import pandas as pd
    except ImportError:
        print("  [ERR] pandas not available — install via: pip install pandas xlrd")
        return None
    try:
        df = pd.read_excel(io.BytesIO(data), engine="xlrd", header=None)
    except Exception as e:
        print(f"  [ERR] parse failed: {e}")
        return None

    # Week label — first ~10 rows, column 0
    week = ""
    for i in range(min(10, len(df))):
        s = str(df.iloc[i, 0]) if _notna(df.iloc[i, 0]) else ""
        if "年" in s and "週" in s:
            week = s.strip()
            break

    def _to_float(v) -> float | None:
        if v is None or str(v).strip() in ("", "nan"):
            return None
        try:
            return float(str(v).replace(",", ""))
        except (ValueError, TypeError):
            return None

    def _net_for(label_ja: str) -> float | None:
        """Find the row where col 0 contains label_ja and side == '売り',
        return col 10 (差引き, current-week net) converted to 億円."""
        for i in range(len(df)):
            lbl = str(df.iloc[i, 0]).strip() if _notna(df.iloc[i, 0]) else ""
            side = str(df.iloc[i, 1]).strip() if _notna(df.iloc[i, 1]) else ""
            if label_ja in lbl and side == "売り":
                v = _to_float(df.iloc[i, 10])
                if v is not None:
                    return round(v / 1e5, 0)  # 千円 → 億円
        return None

    foreign_net = None
    try:
        # Rows 74-75 = 海外投資家 (法人 + 個人)
        inst_sell = _to_float(df.iloc[74, 3]) or 0
        inst_buy = _to_float(df.iloc[74, 5]) or 0
        indi_sell = _to_float(df.iloc[75, 3]) or 0
        indi_buy = _to_float(df.iloc[75, 5]) or 0
        foreign_net = round(
            (inst_buy - inst_sell + indi_buy - indi_sell) / 1e5, 0
        )
    except (IndexError, KeyError, TypeError):
        pass

    return {
        "week": week,
        "flows": {
            "individual": _net_for("個　人"),
            "corporate": _net_for("事業法人"),
            "trust_bank": _net_for("信託銀行"),
            "investment_trust": _net_for("投資信託"),
            "foreign": foreign_net,
        },
    }


def _notna(v) -> bool:
    """pd.notna check without importing pd at top level."""
    try:
        import pandas as pd
        return pd.notna(v)
    except ImportError:
        return v is not None


def _path_id(path: str) -> str:
    """Extract stable identifier from the file URL, e.g. 'stock_val_1_260402'."""
    m = re.search(r"/(stock_val_1_\d+)\.xls$", path)
    return m.group(1) if m else path


def load_existing() -> dict:
    if OUT_PATH.exists():
        try:
            return json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {"generated_at": "", "by_file": {}}
    return {"generated_at": "", "by_file": {}}


def save(data: dict) -> None:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weeks", type=int, default=13, help="How many weeks to keep (default 13 = ~3 months)")
    parser.add_argument("--force", action="store_true", help="Re-parse even if file is already cached")
    args = parser.parse_args()

    print(f"[JPX flows] target: {args.weeks} weeks → {OUT_PATH}")
    existing = load_existing()
    by_file = dict(existing.get("by_file", {}))
    print(f"[JPX flows] have {len(by_file)} weeks cached")

    paths = _discover_file_urls()
    print(f"[JPX flows] discovered {len(paths)} files on JPX")
    if not paths:
        print("[ERR] No files found — JPX page structure may have changed")
        return 1

    # Take the most recent N weeks
    paths = paths[:args.weeks]

    fetched = 0
    skipped = 0
    failed = 0
    for path in paths:
        fid = _path_id(path)
        if fid in by_file and not args.force:
            skipped += 1
            continue
        url = BASE_HOST + path
        print(f"[JPX flows] fetch {fid}...", end=" ", flush=True)
        try:
            blob = _fetch(url)
            parsed = _parse_weekly(blob)
        except Exception as e:
            print(f"FAIL ({e})")
            failed += 1
            continue
        if not parsed or not parsed.get("week"):
            print("FAIL (unparseable)")
            failed += 1
            continue
        by_file[fid] = {"file_id": fid, "url": url, **parsed}
        print(f"ok ({parsed['week'][:30]})")
        fetched += 1
        time.sleep(0.3)  # polite delay

    # Prune anything beyond target window
    if len(by_file) > args.weeks:
        # Sort by file_id descending (filename encodes YYMMWW so alpha sort = chrono)
        keep = dict(sorted(by_file.items(), key=lambda kv: kv[0], reverse=True)[:args.weeks])
        removed = len(by_file) - len(keep)
        by_file = keep
        print(f"[JPX flows] pruned {removed} old weeks beyond {args.weeks}-week window")

    out = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "by_file": by_file,
    }
    save(out)
    print(f"[JPX flows] done — fetched {fetched}, skipped {skipped}, failed {failed}, total {len(by_file)} weeks")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
