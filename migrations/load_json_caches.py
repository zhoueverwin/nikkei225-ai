#!/usr/bin/env python3
"""Load data/{jpx_flows,market_caps,gpif_portfolio}.json into Postgres tables.

Idempotent: uses ON CONFLICT DO UPDATE so re-runs refresh values.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")
PG_URL = os.environ["SUPABASE_DB_URL"]


# week_label e.g. "2026年4月第2週 2026/4 week2  ( 4/6 - 4/10 )"
_RANGE_RE = re.compile(r"\(\s*(\d{1,2})/(\d{1,2})\s*-\s*(\d{1,2})/(\d{1,2})\s*\)")
_YEAR_RE = re.compile(r"(\d{4})")


def parse_week_dates(label: str) -> tuple[str | None, str | None]:
    yr_m = _YEAR_RE.search(label)
    rg_m = _RANGE_RE.search(label)
    if not yr_m or not rg_m:
        return None, None
    yr = yr_m.group(1)
    sm, sd, em, ed = rg_m.groups()
    return f"{yr}-{int(sm):02d}-{int(sd):02d}", f"{yr}-{int(em):02d}-{int(ed):02d}"


def load_jpx_flows(cur):
    p = ROOT / "data" / "jpx_flows.json"
    if not p.exists():
        print(f"  jpx_flows.json missing — skip")
        return
    blob = json.loads(p.read_text())
    by_file = blob.get("by_file", {})
    fetched = blob.get("generated_at")
    n = 0
    for file_id, entry in by_file.items():
        flows = entry.get("flows", {})
        ws, we = parse_week_dates(entry.get("week", ""))
        cur.execute(
            """INSERT INTO jpx_weekly_flows
               (file_id, week_label, week_start, week_end, individual_oku, corporate_oku,
                trust_bank_oku, investment_trust_oku, foreign_oku, source_url, fetched_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, NOW()))
               ON CONFLICT (file_id) DO UPDATE SET
                 week_label = EXCLUDED.week_label,
                 week_start = EXCLUDED.week_start,
                 week_end = EXCLUDED.week_end,
                 individual_oku = EXCLUDED.individual_oku,
                 corporate_oku = EXCLUDED.corporate_oku,
                 trust_bank_oku = EXCLUDED.trust_bank_oku,
                 investment_trust_oku = EXCLUDED.investment_trust_oku,
                 foreign_oku = EXCLUDED.foreign_oku,
                 source_url = EXCLUDED.source_url,
                 fetched_at = EXCLUDED.fetched_at""",
            (
                file_id, entry.get("week", ""), ws, we,
                flows.get("individual"), flows.get("corporate"),
                flows.get("trust_bank"), flows.get("investment_trust"),
                flows.get("foreign"),
                entry.get("url"), fetched,
            ),
        )
        n += 1
    print(f"  jpx_weekly_flows: upserted {n} rows")


def load_market_caps(cur):
    p = ROOT / "data" / "market_caps.json"
    if not p.exists():
        print(f"  market_caps.json missing — skip")
        return
    blob = json.loads(p.read_text())
    caps = blob.get("caps", {})
    fetched = blob.get("updated_at")
    # Filter to companies that exist (FK)
    cur.execute("SELECT id FROM companies")
    valid = {r[0] for r in cur.fetchall()}
    n = skipped = 0
    for code, cap in caps.items():
        if code not in valid:
            skipped += 1
            continue
        cur.execute(
            """INSERT INTO market_caps (company_id, market_cap_jpy, fetched_at)
               VALUES (%s, %s, COALESCE(%s, NOW()))
               ON CONFLICT (company_id) DO UPDATE SET
                 market_cap_jpy = EXCLUDED.market_cap_jpy,
                 fetched_at = EXCLUDED.fetched_at""",
            (code, int(cap), fetched),
        )
        n += 1
    print(f"  market_caps: upserted {n} rows  (skipped {skipped} non-companies)")


def load_gpif(cur):
    p = ROOT / "data" / "gpif_portfolio.json"
    if not p.exists():
        print(f"  gpif_portfolio.json missing — skip")
        return
    blob = json.loads(p.read_text())
    # Load every quarter from history + latest (deduped by as_of).
    quarters = blob.get("history", []) or []
    latest = blob.get("latest")
    if latest and not any(q.get("as_of") == latest.get("as_of") for q in quarters):
        quarters = [latest] + quarters
    n = 0
    for q in quarters:
        as_of = q.get("as_of")
        fetched = q.get("fetched_at")
        total_aum = q.get("total_aum_trillion")
        quarterly_return = q.get("quarterly_return_pct")
        source = q.get("source")
        for asset_class, vals in (q.get("assets") or {}).items():
            cur.execute(
                """INSERT INTO gpif_allocations
                   (as_of, asset_class, aum_oku, aum_trillion, actual_pct, target_pct,
                    deviation_pct, total_aum_trillion, quarterly_return_pct, source, fetched_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, NOW()))
                   ON CONFLICT (as_of, asset_class) DO UPDATE SET
                     aum_oku = EXCLUDED.aum_oku,
                     aum_trillion = EXCLUDED.aum_trillion,
                     actual_pct = EXCLUDED.actual_pct,
                     target_pct = EXCLUDED.target_pct,
                     deviation_pct = EXCLUDED.deviation_pct,
                     total_aum_trillion = EXCLUDED.total_aum_trillion,
                     quarterly_return_pct = EXCLUDED.quarterly_return_pct,
                     source = EXCLUDED.source,
                     fetched_at = EXCLUDED.fetched_at""",
                (
                    as_of, asset_class,
                    vals.get("aum_oku"), vals.get("aum_trillion"),
                    vals.get("actual_pct"), vals.get("target_pct"),
                    vals.get("deviation_pct"),
                    total_aum, quarterly_return, source,
                    fetched,
                ),
            )
            n += 1
    print(f"  gpif_allocations: upserted {n} rows ({len(quarters)} quarters)")


def main():
    pg = psycopg2.connect(PG_URL)
    with pg.cursor() as cur:
        load_jpx_flows(cur)
        load_market_caps(cur)
        load_gpif(cur)
        pg.commit()
    pg.close()
    print("Done.")


if __name__ == "__main__":
    main()
