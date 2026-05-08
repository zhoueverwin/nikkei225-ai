"""
Nikkei225 AI — FastAPI Backend

Wraps the existing Python pipeline and exposes it as a web API.
Serves the React frontend from /web/dist in production.

Run: uvicorn server:app --reload --port 8000
"""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import anthropic
from anthropic import Anthropic
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from starlette.responses import JSONResponse

from config import ANTHROPIC_API_KEY, BASE_DIR
from pipeline.db import (
    get_connection, init_db, get_company, get_latest_document,
    get_financial_data, get_financial_history, get_stock_prices, seed_companies,
)
from pipeline.models import FinancialData
from pipeline.ratios import build_metrics, build_pl_table, build_balance_sheet, format_yen, format_change

# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------
limiter = Limiter(key_func=get_remote_address)


# ---------------------------------------------------------------------------
# Lifespan — init DB on startup
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    conn = get_connection()
    seed_companies(conn)
    conn.close()
    yield


app = FastAPI(title="Nikkei225 AI", lifespan=lifespan)
app.state.limiter = limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={
        "error": "本日の利用上限に達しました。しばらくお待ちください。",
        "code": "rate_limited",
        "retry_after_seconds": 60,
    })


import os as _os


# ---------------------------------------------------------------------------
# Unit normalization — every financial_data row stores monetary values in its
# own declared unit (almost always 百万円 / 1,000,000 yen). The frontend expects
# raw yen, so we scale at read time. Applied in both fin_history builders.
# ---------------------------------------------------------------------------
def _unit_multiplier(unit) -> int:
    """Multiplier to convert stored value × multiplier = raw yen.

    Observed values across the DB:
        1000000 (int)  → 百万円 (millions of yen) ← 243 rows
        "百万円" (str)  → same ← 48 rows
        None / 1 / "円" → raw yen
        "千円"         → × 1,000
    """
    if unit is None:
        return 1
    if isinstance(unit, (int, float)):
        u = int(unit)
        return u if u > 0 else 1
    if isinstance(unit, str):
        s = unit.strip()
        if s in ("百万円", "million", "millions", "百万"):
            return 1_000_000
        if s in ("千円", "thousand"):
            return 1_000
        if s in ("円", "yen", ""):
            return 1
    return 1


def _scale(val, mul: int):
    """Apply a unit multiplier to a numeric value (pass through None / non-numeric)."""
    if val is None or mul == 1:
        return val
    try:
        return float(val) * mul
    except (TypeError, ValueError):
        return val


_cors_origins = _os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,  # required for session cookies
)

# Auth + billing routers
from auth.routes import router as auth_router  # noqa: E402
from auth.billing import router as billing_router  # noqa: E402
from auth.deps import (  # noqa: E402
    require_admin, require_user, get_current_user, require_tier, enforce_quota, record_usage,
)
from auth.audit import log_delivery  # noqa: E402
from auth.tiers import TIER_LIMITS, CHAT_TOOL_ITERATIONS  # noqa: E402
from chat.threads import (  # noqa: E402
    archive_thread as _chat_archive_thread,
    assert_thread_owner,
    bump_thread,
    create_thread,
    ensure_anon_session,
    get_thread,
    insert_message,
    list_messages,
    list_threads,
    read_anon_session,
    recent_messages_for_prompt,
    rename_thread,
)
from chat.stream import run_chat_stream, MODEL as CHAT_MODEL  # noqa: E402
from config import (  # noqa: E402
    CHAT_BACKEND, DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL,
)
app.include_router(auth_router)
app.include_router(billing_router)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []


class CreateThreadBody(BaseModel):
    code: str
    title: str | None = None


class RenameThreadBody(BaseModel):
    title: str


class SendMessageBody(BaseModel):
    message: str


# ---------------------------------------------------------------------------
# /api/search — fuzzy stock search
# ---------------------------------------------------------------------------
@app.get("/api/search")
async def search_stocks(q: str = ""):
    if not q or len(q) < 1:
        return []
    conn = get_connection()
    q_like = f"%{q}%"
    rows = conn.execute(
        "SELECT id, name, sector FROM companies WHERE id LIKE ? OR name LIKE ? LIMIT 20",
        (q_like, q_like),
    ).fetchall()
    conn.close()
    return [{"code": r["id"], "name": r["name"], "sector": r["sector"]} for r in rows]


# ---------------------------------------------------------------------------
# /api/market — index prices
# ---------------------------------------------------------------------------
_INDEX_CACHE: dict[str, tuple[float, dict]] = {}  # symbol -> (expires_at, payload)
_INDEX_CACHE_TTL = 120  # seconds — balance freshness vs yfinance rate limiting

# Display-facing index configuration
_INDEX_CONFIG = [
    {"symbol": "^N225",   "name": "日経平均株価", "label": "N225",   "fmt": "int",  "kind": "index"},
    {"symbol": "^TOPX",   "name": "TOPIX",      "label": "TOPIX",  "fmt": "dec",  "kind": "index"},
    {"symbol": "2516.T",  "name": "グロース250",  "label": "G250",   "fmt": "dec",  "kind": "index"},
    {"symbol": "JPY=X",      "name": "米ドル/円",   "label": "USD/JPY", "fmt": "dec", "kind": "fx"},
    {"symbol": "EURJPY=X",   "name": "ユーロ/円",   "label": "EUR/JPY", "fmt": "dec", "kind": "fx"},
]


def _fetch_index_cached(symbol: str, period: str = "3mo") -> dict | None:
    """Fetch yfinance data for an index symbol with in-memory caching.

    Negative results (delisted symbols, network errors) are cached too so we
    don't retry yfinance every page load — that was a 1-2s tax on /api/market.
    """
    import time as _time
    key = f"{symbol}:{period}"
    now = _time.time()
    cached = _INDEX_CACHE.get(key)
    if cached and cached[0] > now:
        return cached[1]

    try:
        import yfinance as yf
        t = yf.Ticker(symbol)
        df = t.history(period=period)
        if len(df) < 2:
            _INDEX_CACHE[key] = (now + _INDEX_CACHE_TTL, None)
            return None
        bars = []
        for dt, row in df.iterrows():
            bars.append({
                "date": dt.strftime("%Y-%m-%d"),
                "open": round(float(row["Open"]), 2),
                "high": round(float(row["High"]), 2),
                "low": round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
                "volume": int(row["Volume"]) if row["Volume"] else 0,
            })
        latest = bars[-1]
        prev = bars[-2]
        change = latest["close"] - prev["close"]
        change_pct = change / prev["close"] * 100 if prev["close"] else 0.0
        payload = {
            "symbol": symbol,
            "bars": bars,
            "latest": latest,
            "prev_close": prev["close"],
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "positive": change >= 0,
        }
        _INDEX_CACHE[key] = (now + _INDEX_CACHE_TTL, payload)
        return payload
    except Exception as e:
        print(f"[index fetch] {symbol} failed: {e}")
        _INDEX_CACHE[key] = (now + _INDEX_CACHE_TTL, None)
        return None


def _fmt_idx_value(v: float, fmt: str) -> str:
    if fmt == "int":
        return f"{int(round(v)):,}"
    return f"{v:,.2f}"


@app.get("/api/market")
async def market_overview():
    """Return current snapshot for the market overview row on the home page.

    Ships OHLC bars (~30 days) so the frontend can render candlestick banners
    with MA lines, Shikiho-style. FX entries carry kind="fx" for grouping.
    """
    indices = []
    for cfg in _INDEX_CONFIG:
        data = _fetch_index_cached(cfg["symbol"], period="2mo")
        if not data:
            continue
        bars = data["bars"][-30:]
        indices.append({
            "symbol": cfg["symbol"],
            "name": cfg["name"],
            "label": cfg["label"],
            "kind": cfg.get("kind", "index"),
            "value": _fmt_idx_value(data["latest"]["close"], cfg["fmt"]),
            "change": f"{'+' if data['change'] >= 0 else ''}{data['change']:,.2f}",
            "change_pct": f"{'+' if data['change_pct'] >= 0 else ''}{data['change_pct']:.2f}%",
            "positive": data["positive"],
            "as_of": data["latest"]["date"],
            "bars": [
                {"d": b["date"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"]}
                for b in bars
            ],
            "sparkline": [b["close"] for b in bars],
        })
    return {
        "indices": indices,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M JST"),
        "stale": False,
    }


@app.get("/api/index/{symbol}")
async def index_detail(symbol: str, period: str = "3mo"):
    """Full OHLCV history + statistics for an index detail page.

    Allowed periods: 5d | 1mo | 3mo | 6mo | 1y | 5y (mapped to yfinance)."""
    allowed = {"5d", "1mo", "3mo", "6mo", "1y", "5y", "10y", "max"}
    if period not in allowed:
        period = "3mo"

    # Look up display config for this symbol
    cfg = next((c for c in _INDEX_CONFIG if c["symbol"] == symbol), None)
    if not cfg:
        raise HTTPException(404, f"Unknown index: {symbol}")

    data = _fetch_index_cached(symbol, period=period)
    if not data:
        raise HTTPException(503, "指数データの取得に失敗しました")

    # Compute statistics from full series
    bars = data["bars"]
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    volumes = [b["volume"] for b in bars]
    latest = bars[-1]

    # 52-week high/low (or period-high/low for shorter ranges)
    period_high = max(highs)
    period_low = min(lows)

    # 200-day MA deviation (best-effort; falls back when we have less data)
    ma200 = None
    if len(closes) >= 200:
        ma200 = sum(closes[-200:]) / 200
    elif len(closes) >= 20:
        ma200 = sum(closes[-len(closes):]) / len(closes)
    ma_deviation_pct = None
    if ma200:
        ma_deviation_pct = (latest["close"] - ma200) / ma200 * 100

    # YTD change (from Jan 1 of current year)
    current_year = datetime.now().year
    ytd_bars = [b for b in bars if b["date"].startswith(str(current_year))]
    ytd_first = ytd_bars[0]["close"] if ytd_bars else None
    ytd_pct = None
    if ytd_first and ytd_first != 0:
        ytd_pct = (latest["close"] - ytd_first) / ytd_first * 100

    return {
        "symbol": symbol,
        "name": cfg["name"],
        "label": cfg["label"],
        "period": period,
        "latest": latest,
        "prev_close": data["prev_close"],
        "change": data["change"],
        "change_pct": data["change_pct"],
        "positive": data["positive"],
        "stats": {
            "period_high": period_high,
            "period_low": period_low,
            "volume_total": sum(volumes),
            "ma200": round(ma200, 2) if ma200 else None,
            "ma_deviation_pct": round(ma_deviation_pct, 2) if ma_deviation_pct is not None else None,
            "ytd_pct": round(ytd_pct, 2) if ytd_pct is not None else None,
            "bar_count": len(bars),
        },
        "bars": bars,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M JST"),
    }


_MARKET_CAPS_CACHE: dict[str, int] | None = None


def _load_market_caps() -> dict[str, int]:
    """Load pre-fetched market caps from the market_caps table.

    Populated by a sync script that calls yfinance fast_info nightly.
    Falls back to {} on error — treemap then uses turnover as the size proxy."""
    global _MARKET_CAPS_CACHE
    if _MARKET_CAPS_CACHE is not None:
        return _MARKET_CAPS_CACHE
    try:
        conn = get_connection()
        rows = conn.execute("SELECT company_id, market_cap_jpy FROM market_caps").fetchall()
        conn.close()
        _MARKET_CAPS_CACHE = {r["company_id"]: int(r["market_cap_jpy"]) for r in rows}
    except Exception:
        _MARKET_CAPS_CACHE = {}
    return _MARKET_CAPS_CACHE


# ---------------------------------------------------------------------------
# /api/stock/{code}/live — live ticker price for a single stock
# ---------------------------------------------------------------------------
# Per-request fetch of yfinance.fast_info, cached 60s in memory. Frontend polls
# every 30-60s while the stock detail tab is visible.
#
# Rate-bound by user activity, not stock count: 50 active users browsing
# different stocks ≈ 200 calls/hour, well under yfinance's ~2k/hr unofficial cap.
# Falls back to last DB close on yfinance failure.

_LIVE_PRICE_CACHE: dict[str, tuple[float, dict]] = {}  # code -> (expires_at, data)
_LIVE_PRICE_CACHE_TTL = 60  # seconds


@app.get("/api/stock/{code}/live")
async def stock_live_price(code: str):
    import time as _time

    now = _time.time()
    cached = _LIVE_PRICE_CACHE.get(code)
    if cached and cached[0] > now:
        return cached[1]

    try:
        import yfinance as yf
        info = yf.Ticker(f"{code}.T").fast_info
        last = float(info.last_price) if info.last_price is not None else None
        prev = float(info.previous_close) if info.previous_close is not None else None
        if last is None or prev is None or prev == 0:
            raise ValueError("missing price fields")
        change = last - prev
        change_pct = (last / prev - 1) * 100
        data = {
            "code": code,
            "price": round(last, 2),
            "previous_close": round(prev, 2),
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "positive": change >= 0,
            "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "stale": False,
        }
        _LIVE_PRICE_CACHE[code] = (now + _LIVE_PRICE_CACHE_TTL, data)
        return data
    except Exception:
        # Fall back to most recent DB close — better than 500.
        conn = get_connection()
        try:
            row = conn.execute(
                "SELECT date, close FROM stock_prices WHERE company_id = ? ORDER BY date DESC LIMIT 1",
                (code,),
            ).fetchone()
        finally:
            conn.close()
        if row:
            return {
                "code": code,
                "price": row["close"],
                "previous_close": None,
                "change": None,
                "change_pct": None,
                "positive": None,
                "as_of": str(row["date"]),
                "stale": True,
            }
        raise HTTPException(404, f"No price data for {code}")


@app.get("/api/market/treemap")
async def market_treemap():
    """Returns data for the sector-weighted treemap view.

    Size = real market cap from data/market_caps.json (yfinance fast_info,
    refreshed daily). Falls back to turnover (price × 20-day avg volume)
    when the market cap is missing for a company."""
    market_caps = _load_market_caps()
    conn = get_connection()
    try:
        # Pull all Nikkei 225 companies with latest price + 20-day avg volume
        base = conn.execute(
            """SELECT c.id AS code, c.name, c.sector,
                      (SELECT signal FROM reports
                       WHERE company_id = c.id AND tier = 'free'
                       ORDER BY generated_at DESC LIMIT 1) AS signal
               FROM companies c
               WHERE c.is_nikkei225 = 1""",
        ).fetchall()

        # For each company get recent prices (last 25 trading days is enough)
        companies = []
        week_cutoff = (datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d")
        week_end = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")

        # Pre-fetch upcoming-earnings set for speed
        upcoming = set(
            r["company_id"] for r in conn.execute(
                """SELECT DISTINCT company_id FROM earnings_calendar
                   WHERE expected_date BETWEEN ? AND ?
                     AND expected_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'""",
                ((datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"), week_end),
            ).fetchall()
        )

        # Surprise companies (YoY net-income change > ±20% in latest report)
        surprise_map = {}
        for r in conn.execute(
            """SELECT company_id, report_data FROM reports WHERE tier='free'""",
        ).fetchall():
            try:
                rd = json.loads(r["report_data"]) if r["report_data"] else {}
                for m in rd.get("metrics", []) or []:
                    name = m.get("name", "") or ""
                    if "最終利益" in name or ("利益" in name and "税" not in name):
                        chg = m.get("change", "") or ""
                        try:
                            v = float(chg.replace("%", "").replace("+", "").replace(",", "").strip())
                            if abs(v) >= 20:
                                surprise_map[r["company_id"]] = round(v, 1)
                            break
                        except (ValueError, AttributeError):
                            pass
            except Exception:
                pass

        # ONE batched query for all 225 companies' last 25 trading days each.
        # Pre-filter on date to use the (company_id, date) index efficiently —
        # window function over 1.37M unfiltered rows was 3s on Postgres.
        prices_rows = conn.execute(
            """WITH ranked AS (
                  SELECT company_id, date, close, volume,
                         ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY date DESC) AS rn
                  FROM stock_prices
                  WHERE company_id IN (SELECT id FROM companies WHERE is_nikkei225 = 1)
                    AND date >= date('now', '-60 days')
               )
               SELECT company_id, date, close, volume
               FROM ranked WHERE rn <= 25
               ORDER BY company_id, date DESC"""
        ).fetchall()
        prices_by_code: dict[str, list] = {}
        for r in prices_rows:
            prices_by_code.setdefault(r["company_id"], []).append(r)

        for row in base:
            code = row["code"]
            prices = prices_by_code.get(code, [])
            if len(prices) < 2:
                continue

            latest = prices[0]
            prev = prices[1]
            p1w_idx = min(5, len(prices) - 1)
            p1m_idx = min(20, len(prices) - 1)
            prev_week = prices[p1w_idx]
            prev_month = prices[p1m_idx]

            def pct(a, b):
                if not a or not b or b == 0:
                    return None
                return round((a - b) / b * 100, 2)

            # Size — prefer real market cap; fallback to turnover (close × 20d avg vol)
            real_mc = market_caps.get(code)
            if real_mc and real_mc > 0:
                size = real_mc
            else:
                vols = [p["volume"] or 0 for p in prices]
                avg_vol = sum(vols) / len(vols) if vols else 0
                size = latest["close"] * avg_vol if avg_vol > 0 else latest["close"] * 1000

            companies.append({
                "code": code,
                "name": row["name"],
                "sector": row["sector"] or "その他",
                "signal": row["signal"] or "not_reported",
                "size": round(size),
                "latest_close": round(latest["close"], 2),
                "pct_1d": pct(latest["close"], prev["close"]),
                "pct_1w": pct(latest["close"], prev_week["close"]),
                "pct_1m": pct(latest["close"], prev_month["close"]),
                "has_upcoming_earnings": code in upcoming,
                "surprise_pct": surprise_map.get(code),
                "sparkline": [round(p["close"], 2) for p in list(reversed(prices))[-15:]],
            })
        return {"companies": companies, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M JST")}
    finally:
        conn.close()


@app.get("/api/index/{symbol}/breadth")
async def index_breadth(symbol: str):
    """Market breadth indicators for Nikkei 225 — 騰落レシオ, A/D, new highs/lows,
    top-10 contribution. All computed from our stock_prices + companies tables."""
    if symbol != "^N225":
        raise HTTPException(404, "Breadth is only computed for ^N225")

    conn = get_connection()
    try:
        # ONE batched query: last 270 trading days for all 225 Nikkei companies.
        # Pre-filter on date so the (company_id, date) index can range-scan instead
        # of sorting all 1.37M rows.
        rows = conn.execute(
            """WITH ranked AS (
                  SELECT company_id, date, close,
                         ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY date DESC) AS rn
                  FROM stock_prices
                  WHERE company_id IN (SELECT id FROM companies WHERE is_nikkei225 = 1)
                    AND date >= date('now', '-400 days')
               )
               SELECT company_id, date, close
               FROM ranked WHERE rn <= 270
               ORDER BY company_id, date DESC"""
        ).fetchall()
        prices_by_code: dict[str, list] = {}
        for r in rows:
            prices_by_code.setdefault(r["company_id"], []).append(r)
        codes = list(prices_by_code.keys())

        # Today's A/D
        advances = 0; declines = 0; unchanged = 0
        for code, rows in prices_by_code.items():
            if len(rows) < 2:
                continue
            if rows[0]["close"] > rows[1]["close"]: advances += 1
            elif rows[0]["close"] < rows[1]["close"]: declines += 1
            else: unchanged += 1

        # 25-day 騰落レシオ: sum(advances over 25 days) / sum(declines) × 100
        adv_sum = 0; dec_sum = 0
        for code, rows in prices_by_code.items():
            if len(rows) < 26: continue
            for i in range(25):
                if rows[i]["close"] > rows[i+1]["close"]: adv_sum += 1
                elif rows[i]["close"] < rows[i+1]["close"]: dec_sum += 1
        ad_ratio = round(adv_sum / dec_sum * 100, 1) if dec_sum else None

        # 52-week new highs / lows
        new_highs = 0; new_lows = 0
        for code, rows in prices_by_code.items():
            if len(rows) < 60: continue
            window = rows[:252]  # last ~52 weeks
            latest_close = window[0]["close"]
            highs = [r["close"] for r in window[1:]]
            lows = highs
            if latest_close > max(highs): new_highs += 1
            if latest_close < min(lows): new_lows += 1

        # Top-10 market-cap contribution to today's index move
        market_caps = _load_market_caps()
        total_weighted_move = 0.0
        total_mc = 0.0
        top10_weighted_move = 0.0
        top10_mc = 0.0
        sorted_codes = sorted(prices_by_code.keys(), key=lambda c: market_caps.get(c, 0), reverse=True)
        for idx, code in enumerate(sorted_codes):
            rows = prices_by_code[code]
            if len(rows) < 2: continue
            cap = market_caps.get(code, 0)
            if cap <= 0: continue
            pct = (rows[0]["close"] - rows[1]["close"]) / rows[1]["close"]
            weighted = pct * cap
            total_weighted_move += weighted
            total_mc += cap
            if idx < 10:
                top10_weighted_move += weighted
                top10_mc += cap
        top10_share_of_move = None
        if abs(total_weighted_move) > 0:
            top10_share_of_move = round(top10_weighted_move / total_weighted_move * 100, 1)
        top10_cap_share = round(top10_mc / total_mc * 100, 1) if total_mc else None

        def _ad_ratio_signal(v):
            if v is None: return None
            if v >= 130: return "過熱"
            if v >= 120: return "買われ気味"
            if v <= 70: return "売られすぎ"
            if v <= 80: return "やや売られ"
            return "中立"

        return {
            "symbol": symbol,
            "advance_decline": {
                "advances": advances,
                "declines": declines,
                "unchanged": unchanged,
                "ratio_25d": ad_ratio,
                "ratio_25d_signal": _ad_ratio_signal(ad_ratio),
            },
            "new_highs_lows": {"new_highs_52w": new_highs, "new_lows_52w": new_lows},
            "top10_contribution": {
                "top10_cap_share_pct": top10_cap_share,
                "top10_share_of_move_pct": top10_share_of_move,
            },
            "universe_size": len(codes),
        }
    finally:
        conn.close()


@app.get("/api/index/{symbol}/correlations")
async def index_correlations(symbol: str):
    """30-day rolling correlation with US indices (S&P 500, NASDAQ).

    Daily returns correlation on the last ~60 trading days of overlap."""
    if symbol != "^N225":
        raise HTTPException(404, "Correlations only computed for ^N225")

    nikkei = _fetch_index_cached("^N225", period="3mo")
    if not nikkei:
        raise HTTPException(503, "Nikkei data unavailable")

    # Fetch S&P + NASDAQ through the same cache helper
    sp500 = _fetch_index_cached("^GSPC", period="3mo")
    nasdaq = _fetch_index_cached("^IXIC", period="3mo")

    def _align_returns(a: list, b: list) -> tuple[list, list]:
        """Align two bar series by date and compute daily returns."""
        by_date_a = {x["date"]: x["close"] for x in a}
        by_date_b = {x["date"]: x["close"] for x in b}
        common = sorted(set(by_date_a) & set(by_date_b))
        if len(common) < 2:
            return [], []
        a_closes = [by_date_a[d] for d in common]
        b_closes = [by_date_b[d] for d in common]
        a_ret = [(a_closes[i] - a_closes[i-1]) / a_closes[i-1] for i in range(1, len(a_closes))]
        b_ret = [(b_closes[i] - b_closes[i-1]) / b_closes[i-1] for i in range(1, len(b_closes))]
        return a_ret, b_ret

    def _corr(a: list[float], b: list[float]) -> float | None:
        if len(a) != len(b) or len(a) < 5: return None
        n = len(a)
        ma = sum(a) / n
        mb = sum(b) / n
        num = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
        da = (sum((a[i] - ma) ** 2 for i in range(n))) ** 0.5
        db = (sum((b[i] - mb) ** 2 for i in range(n))) ** 0.5
        if da == 0 or db == 0: return None
        return round(num / (da * db), 3)

    def _build_correlation(other_name: str, other_data: dict | None):
        if not other_data:
            return {"name": other_name, "correlation_30d": None, "correlation_recent": None, "bars_available": 0}
        nk_ret, ot_ret = _align_returns(nikkei["bars"], other_data["bars"])
        if len(nk_ret) < 10:
            return {"name": other_name, "correlation_30d": None, "correlation_recent": None, "bars_available": len(nk_ret)}
        corr_30 = _corr(nk_ret[-30:], ot_ret[-30:]) if len(nk_ret) >= 30 else _corr(nk_ret, ot_ret)
        corr_recent = _corr(nk_ret[-10:], ot_ret[-10:])
        return {
            "name": other_name,
            "correlation_30d": corr_30,
            "correlation_recent": corr_recent,  # last 10 days
            "bars_available": len(nk_ret),
        }

    return {
        "symbol": symbol,
        "correlations": [
            _build_correlation("S&P 500", sp500),
            _build_correlation("NASDAQ", nasdaq),
        ],
    }


# ── Foreign investor flows from JPX weekly report ────────────────────────────
_JPX_FLOWS_CACHE: dict | None = None
_JPX_FLOWS_CACHE_EXPIRES = 0.0


def _parse_jpx_weekly(url: str) -> dict | None:
    """Download + parse one weekly JPX 投資部門別 XLS file.

    Returns a dict with:
        week: "YYYY/M weekN" label
        flows: {foreign: net_oku, individual: net_oku, ...} in 億円
    """
    import urllib.request, io
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=20).read()
        import pandas as pd
        df = pd.read_excel(io.BytesIO(data), engine="xlrd", header=None)
    except Exception as e:
        print(f"[JPX] parse failed for {url}: {e}")
        return None

    # Find week label — row 3 column 0 has "2026年4月第2週 ... ( 4/6 - 4/10 )"
    week_label = ""
    try:
        for i in range(10):
            s = str(df.iloc[i, 0]) if pd.notna(df.iloc[i, 0]) else ""
            if "年" in s and "週" in s:
                week_label = s.strip()
                break
    except Exception:
        pass

    # Extract net-curr from columns — column 10 has "差引き Balance" for current week,
    # but only the "売り" row has the net value. Convert 千円 → 億円.
    def net_for(label_ja: str) -> float | None:
        for i in range(len(df)):
            lbl = str(df.iloc[i, 0]).strip() if pd.notna(df.iloc[i, 0]) else ""
            side = str(df.iloc[i, 1]).strip() if pd.notna(df.iloc[i, 1]) else ""
            if label_ja in lbl and side == "売り":
                val = df.iloc[i, 10]
                if pd.notna(val):
                    try:
                        return round(float(str(val).replace(",", "")) / 1e5, 0)  # 千円 → 億円
                    except (ValueError, TypeError):
                        return None
        return None

    # 海外投資家 — stored as "法人/個人" split under 海外投資家. Aggregate.
    # Row 74 = 法人 Institutions, Row 75 = 個人 Individuals (under 海外投資家売買における)
    foreign_net = None
    try:
        # Column 3 = 売り value, column 5 = 買い value (from the simpler section)
        foreign_institutions_sell = float(str(df.iloc[74, 3]).replace(",", "")) if pd.notna(df.iloc[74, 3]) else 0
        foreign_institutions_buy = float(str(df.iloc[74, 5]).replace(",", "")) if pd.notna(df.iloc[74, 5]) else 0
        foreign_individuals_sell = float(str(df.iloc[75, 3]).replace(",", "")) if pd.notna(df.iloc[75, 3]) else 0
        foreign_individuals_buy = float(str(df.iloc[75, 5]).replace(",", "")) if pd.notna(df.iloc[75, 5]) else 0
        foreign_net = round(
            (foreign_institutions_buy - foreign_institutions_sell +
             foreign_individuals_buy - foreign_individuals_sell) / 1e5, 0
        )
    except (ValueError, TypeError, IndexError, KeyError):
        pass

    return {
        "week": week_label,
        "flows": {
            "individual": net_for("個　人"),
            "corporate": net_for("事業法人"),
            "trust_bank": net_for("信託銀行"),
            "investment_trust": net_for("投資信託"),
            "foreign": foreign_net,  # 海外投資家 aggregate
        },
    }


def _fetch_jpx_flows() -> dict:
    """Read JPX weekly flows from data/jpx_flows.json (pre-populated by
    scripts/sync_jpx_flows.py — run manually or via cron/launchd).

    Falls back to live scraping if the file is missing (first-time setup).
    In-memory cached for 10 minutes so repeated requests are instant."""
    global _JPX_FLOWS_CACHE, _JPX_FLOWS_CACHE_EXPIRES
    import time as _time
    now = _time.time()
    if _JPX_FLOWS_CACHE and now < _JPX_FLOWS_CACHE_EXPIRES:
        return _JPX_FLOWS_CACHE

    # Preferred path: read from the jpx_weekly_flows table.
    try:
        conn = get_connection()
        rows = conn.execute(
            """SELECT file_id, week_label, individual_oku, corporate_oku,
                      trust_bank_oku, investment_trust_oku, foreign_oku, fetched_at
               FROM jpx_weekly_flows
               ORDER BY file_id DESC"""
        ).fetchall()
        conn.close()
        if rows:
            weeks = [
                {
                    "week": r["week_label"],
                    "flows": {
                        "individual": r["individual_oku"],
                        "corporate": r["corporate_oku"],
                        "trust_bank": r["trust_bank_oku"],
                        "investment_trust": r["investment_trust_oku"],
                        "foreign": r["foreign_oku"],
                    },
                }
                for r in rows
            ]
            result = {
                "weeks": weeks,
                "latest": weeks[0] if weeks else None,
                "generated_at": str(rows[0]["fetched_at"]) if rows else "",
                "source": "jpx_weekly_flows table",
            }
            _JPX_FLOWS_CACHE = result
            _JPX_FLOWS_CACHE_EXPIRES = now + 600
            return result
    except Exception as e:
        print(f"[JPX] reading jpx_weekly_flows failed: {e}")

    # Fallback: live scrape (first-time bootstrap, slow)
    print("[JPX] data/jpx_flows.json not found — live-scraping up to 8 weeks")
    import urllib.request
    try:
        req = urllib.request.Request(
            "https://www.jpx.co.jp/markets/statistics-equities/investor-type/index.html",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
    except Exception as e:
        return {"weeks": [], "error": str(e)}
    file_paths = re.findall(
        r'href="(/markets/statistics-equities/investor-type/[^"]+/stock_val_1_\d+\.xls)"',
        html,
    )
    seen = set(); ordered = []
    for p in file_paths:
        if p not in seen: seen.add(p); ordered.append(p)
    weeks = []
    for path in ordered[:8]:
        w = _parse_jpx_weekly("https://www.jpx.co.jp" + path)
        if w: weeks.append(w)
    result = {"weeks": weeks, "latest": weeks[0] if weeks else None, "source": "live"}
    _JPX_FLOWS_CACHE = result
    _JPX_FLOWS_CACHE_EXPIRES = now + 3600
    return result


@app.get("/api/index/{symbol}/flows")
async def index_flows(symbol: str):
    """Foreign investor flows (weekly) from JPX 投資部門別売買状況."""
    if symbol != "^N225":
        raise HTTPException(404, "Flows only available for ^N225")
    return _fetch_jpx_flows()


@app.get("/api/market/gpif")
async def market_gpif():
    """GPIF quarterly portfolio allocation — latest + multi-quarter history.

    Frontend expects: { latest: {...}, history: [{...}, ...] }.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT as_of, asset_class, aum_oku, aum_trillion,
                      actual_pct, target_pct, deviation_pct,
                      total_aum_trillion, quarterly_return_pct, source, fetched_at
               FROM gpif_allocations
               ORDER BY as_of DESC, asset_class"""
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        raise HTTPException(503, "GPIF data not available — run fetch_gpif.py")

    # Group by quarter
    quarters: dict[str, dict] = {}
    for r in rows:
        q = quarters.setdefault(r["as_of"], {
            "as_of": r["as_of"],
            "fetched_at": str(r["fetched_at"]) if r["fetched_at"] else None,
            "total_aum_trillion": r["total_aum_trillion"],
            "quarterly_return_pct": r["quarterly_return_pct"],
            "source": r["source"],
            "assets": {},
        })
        q["assets"][r["asset_class"]] = {
            "aum_oku": r["aum_oku"],
            "aum_trillion": r["aum_trillion"],
            "actual_pct": r["actual_pct"],
            "target_pct": r["target_pct"],
            "deviation_pct": r["deviation_pct"],
        }

    sorted_quarters = sorted(quarters.values(), key=lambda q: q["as_of"], reverse=True)
    latest = sorted_quarters[0] if sorted_quarters else None
    return {"latest": latest, "history": sorted_quarters}


@app.get("/api/index/{symbol}/insights")
async def index_insights(symbol: str):
    """AI-backed insights for an index — aggregates data we already have.

    For the Nikkei 225 this means:
    - Top gainers/losers today among the 225 constituents
    - Sector sentiment distribution (from the heatmap)
    - This-week earnings count (from the calendar)

    No LLM call — aggregation only, fast."""
    cfg = next((c for c in _INDEX_CONFIG if c["symbol"] == symbol), None)
    if not cfg:
        raise HTTPException(404, f"Unknown index: {symbol}")

    insights: dict = {"symbol": symbol, "movers": {"gainers": [], "losers": []},
                      "sector_sentiment": [], "upcoming_earnings": 0}

    # Only makes sense for the Nikkei 225 (our universe)
    if symbol != "^N225":
        return insights

    conn = get_connection()
    try:
        # 1. Daily movers — compute from the two most recent stock_prices per company
        movers = conn.execute(
            """WITH latest AS (
                   SELECT company_id, date, close,
                          ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY date DESC) rn
                   FROM stock_prices
                   WHERE date >= date('now', '-10 days')
               )
               SELECT l1.company_id AS code, c.name, c.sector,
                      l1.close AS latest_close, l2.close AS prev_close,
                      (l1.close - l2.close) / l2.close * 100.0 AS pct_change
               FROM latest l1
               JOIN latest l2 ON l1.company_id = l2.company_id AND l1.rn = 1 AND l2.rn = 2
               JOIN companies c ON c.id = l1.company_id
               WHERE c.is_nikkei225 = 1 AND l2.close > 0
               ORDER BY pct_change DESC""",
        ).fetchall()

        gainers = [
            {"code": r["code"], "name": r["name"], "sector": r["sector"],
             "close": round(r["latest_close"], 2), "pct_change": round(r["pct_change"], 2)}
            for r in movers[:5]
        ]
        losers = [
            {"code": r["code"], "name": r["name"], "sector": r["sector"],
             "close": round(r["latest_close"], 2), "pct_change": round(r["pct_change"], 2)}
            for r in list(reversed(movers))[:5]
        ]
        insights["movers"] = {"gainers": gainers, "losers": losers}

        # 2. Sector sentiment — roll up from reports.signal
        sector_rows = conn.execute(
            """SELECT c.sector, r.signal, COUNT(*) AS n
               FROM companies c
               LEFT JOIN reports r ON r.company_id = c.id AND r.tier = 'free'
               WHERE c.is_nikkei225 = 1
               GROUP BY c.sector, r.signal""",
        ).fetchall()
        sector_map: dict[str, dict] = {}
        for r in sector_rows:
            sec = r["sector"] or "その他"
            entry = sector_map.setdefault(sec, {"sector": sec, "bullish": 0, "neutral": 0, "bearish": 0, "unreported": 0})
            sig = r["signal"] or "not_reported"
            if sig in ("very_positive", "positive"):
                entry["bullish"] += r["n"]
            elif sig in ("very_negative", "negative"):
                entry["bearish"] += r["n"]
            elif sig == "neutral":
                entry["neutral"] += r["n"]
            else:
                entry["unreported"] += r["n"]
        insights["sector_sentiment"] = sorted(
            sector_map.values(),
            key=lambda s: s["bullish"] - s["bearish"],
            reverse=True,
        )

        # 3. Upcoming earnings this week
        cutoff = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        week_end = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
        week_count = conn.execute(
            """SELECT COUNT(*) FROM earnings_calendar ec
               JOIN companies c ON c.id = ec.company_id
               WHERE c.is_nikkei225 = 1
                 AND ec.expected_date >= ? AND ec.expected_date <= ?
                 AND ec.expected_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'""",
            (cutoff, week_end),
        ).fetchone()[0]
        insights["upcoming_earnings"] = week_count
    finally:
        conn.close()

    return insights


# ---------------------------------------------------------------------------
# /api/earnings — today's filings
# ---------------------------------------------------------------------------
@app.get("/api/earnings")
async def earnings_feed(date: str = None):
    conn = get_connection()
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    # Latest kessan doc per company; latest free-tier report per company.
    # ROW_NUMBER() window so we make one pass for each (portable SQLite + Postgres).
    rows = conn.execute(
        """WITH latest_doc AS (
              SELECT d.*,
                     ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY filing_date DESC) rn
              FROM documents d
              WHERE d.doc_type = 'kessan_tanshin' AND d.source != 'seed-hist'
           ), latest_report AS (
              SELECT company_id, signal, report_data,
                     ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY generated_at DESC) rn
              FROM reports WHERE tier = 'free'
           )
           SELECT d.*, c.name as company_name, c.sector,
                  lr.signal, lr.report_data
           FROM latest_doc d
           JOIN companies c ON d.company_id = c.id
           LEFT JOIN latest_report lr ON lr.company_id = d.company_id AND lr.rn = 1
           WHERE d.rn = 1
           ORDER BY d.filing_date DESC
           LIMIT 50""",
    ).fetchall()
    conn.close()

    codes = [r["company_id"] for r in rows]
    sparklines: dict[str, list[float]] = {}
    if codes:
        conn2 = get_connection()
        placeholders = ",".join("?" * len(codes))
        price_rows = conn2.execute(
            f"""SELECT company_id, date, close FROM stock_prices
                WHERE company_id IN ({placeholders})
                  AND date >= date('now', '-60 days')
                ORDER BY company_id, date""",
            codes,
        ).fetchall()
        conn2.close()
        for pr in price_rows:
            sparklines.setdefault(pr["company_id"], []).append(float(pr["close"]))
        for code in sparklines:
            sparklines[code] = sparklines[code][-30:]

    results = []
    for r in rows:
        report_data = json.loads(r["report_data"]) if r["report_data"] else {}
        metrics = report_data.get("metrics", [])

        # Extract net income change from metrics
        net_income_change = ""
        for m in metrics:
            if "利益" in m.get("name", "") and "税" not in m.get("name", ""):
                net_income_change = m.get("change", "")
                break

        signal_score = _compute_signal_score(report_data)
        results.append({
            "code": r["company_id"],
            "name": r["company_name"],
            "sector": r["sector"],
            "title": r["title"],
            "filingDate": r["filing_date"],
            "fiscalYear": r["fiscal_year"],
            "fiscalPeriod": r["fiscal_period"],
            "signal": _signal_from_score(signal_score) if signal_score is not None else (r["signal"] or "neutral"),
            "signalScore": signal_score,
            "netIncomeChange": net_income_change,
            "metrics": metrics,
            "summary": report_data.get("summary", ""),
            "sparkline": sparklines.get(r["company_id"], []),
        })

    return results


# ---------------------------------------------------------------------------
# /api/report/{code} — get or generate report
# ---------------------------------------------------------------------------
@app.get("/api/report/{code}")
@limiter.limit("100/hour")
async def get_report(code: str, request: Request):
    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        raise HTTPException(404, f"Company {code} not found")

    # Get financial data
    fd_row = get_financial_data(conn, code)

    # Get latest report
    report_row = conn.execute(
        """SELECT * FROM reports WHERE company_id = ?
           ORDER BY generated_at DESC LIMIT 1""",
        (code,),
    ).fetchone()

    # Get stock prices (5 years for MAX timeframe support)
    prices = get_stock_prices(conn, code, days=2000)
    conn.close()

    report_data = {}
    if report_row:
        report_data = json.loads(report_row["report_data"]) if report_row["report_data"] else {}

    # Build from extracted financial data if no report exists
    if fd_row and not report_data:
        fd = FinancialData(**fd_row["data"])
        report_data = {
            "title": f"{fd.fiscal_year} {fd.fiscal_period} 決算短信",
            "signal": "neutral",
            "metrics": build_metrics(fd),
            "plTable": build_pl_table(fd),
            "balanceSheet": build_balance_sheet(fd),
        }

    # Compute stock reaction from price data
    stock_reaction = None
    if prices and len(prices) >= 2:
        latest = prices[-1]
        prev = prices[-2]
        day_change = ((latest["close"] - prev["close"]) / prev["close"] * 100) if prev["close"] else 0
        month_ago = prices[0] if len(prices) >= 20 else prices[0]
        month_change = ((latest["close"] - month_ago["close"]) / month_ago["close"] * 100) if month_ago["close"] else 0
        stock_reaction = {
            "latestClose": f"{latest['close']:,.0f}",
            "latestDate": latest["date"],
            "dayChange": f"{day_change:+.1f}%",
            "dayPositive": day_change >= 0,
            "monthChange": f"{month_change:+.1f}%",
            "monthPositive": month_change >= 0,
        }

    # Build financial history for charts
    conn2 = get_connection()
    history_rows = get_financial_history(conn2, code, limit=8)
    conn2.close()
    fin_history = []
    for hr in reversed(history_rows):  # oldest first
        d = hr["data"]
        pl = d.get("pl", {})
        bs = d.get("bs", {})
        ps = d.get("per_share", {})
        cf = d.get("cf", {})
        fc = d.get("forecasts", {})

        def safe_get(obj, *keys):
            for k in keys:
                if not obj or not isinstance(obj, dict):
                    return None
                obj = obj.get(k)
            return obj

        # Normalize PL/BS/CF values from the row's declared unit to raw yen.
        # Per-share values (eps/bps/dps) and ratios (equity_ratio, margins)
        # are NOT scaled — they are already in final units (¥ per share, %).
        mul = _unit_multiplier(d.get("unit"))

        rev = _scale(safe_get(pl, "revenue", "current"), mul)
        op = _scale(safe_get(pl, "operating_profit", "current"), mul)
        ni = _scale(safe_get(pl, "net_income", "current"), mul)
        op_margin = round(op / rev * 100, 1) if (rev and op and rev > 0) else None
        ni_margin = round(ni / rev * 100, 1) if (rev and ni and rev > 0) else None

        op_cf = _scale(cf.get("operating") if isinstance(cf, dict) else None, mul)
        inv_cf = _scale(cf.get("investing") if isinstance(cf, dict) else None, mul)
        fin_cf = _scale(cf.get("financing") if isinstance(cf, dict) else None, mul)
        fcf = (op_cf + inv_cf) if (op_cf is not None and inv_cf is not None) else None

        fin_history.append({
            "period": f"{d.get('fiscal_year', '')} {d.get('fiscal_period', '')}".strip(),
            "revenue": rev,
            "operatingProfit": op,
            "ordinaryProfit": _scale(safe_get(pl, "ordinary_profit", "current"), mul),
            "pretaxProfit": _scale(safe_get(pl, "pretax_profit", "current"), mul),
            "netIncome": ni,
            "opMargin": op_margin,
            "niMargin": ni_margin,
            "eps": safe_get(ps, "eps", "current"),           # yen per share — not scaled
            "bps": safe_get(ps, "bps", "current"),           # yen per share — not scaled
            "dps": safe_get(ps, "dps_forecast_annual", "current") or safe_get(ps, "dps_annual", "current"),
            "totalAssets": _scale(safe_get(bs, "total_assets", "current"), mul),
            "equity": _scale(safe_get(bs, "equity", "current"), mul),
            "equityRatio": safe_get(bs, "equity_ratio", "current"),  # ratio — not scaled
            "operatingCF": op_cf,
            "investingCF": inv_cf,
            "financingCF": fin_cf,
            "fcf": fcf,
        })

    # Supplement finHistory with EDINET multi-year data if 決算短信 history is sparse
    # (EDINET has up to 10 periods of revenue/profit/EPS/BPS — much richer than 決算短信)
    if len(fin_history) < 4:
        conn_ed = get_connection()
        edinet_rows = conn_ed.execute(
            """SELECT metadata, title, filing_date FROM documents
               WHERE company_id = ? AND doc_type IN ('yuho', 'quarterly_report')
                 AND metadata IS NOT NULL
               ORDER BY filing_date DESC LIMIT 1""",
            (code,),
        ).fetchone()
        conn_ed.close()

        if edinet_rows and edinet_rows["metadata"]:
            try:
                em = json.loads(edinet_rows["metadata"])
                rev_hist = em.get("revenue_history", [])
                profit_hist = em.get("profit_history", [])
                eps_hist = em.get("eps", [])
                bps_hist = em.get("bps", [])
                dps_hist = em.get("dps", [])
                assets_hist = em.get("total_assets", [])
                eq_ratio_hist = em.get("equity_ratio", [])
                roe_hist = em.get("roe", [])
                op_hist = em.get("operating_profit", [])
                ord_hist = em.get("ordinary_profit", [])
                pretax_hist = em.get("pretax_profit", [])
                op_cf_hist = em.get("operating_cf", [])
                inv_cf_hist = em.get("investing_cf", [])
                fin_cf_hist = em.get("financing_cf", [])

                # Build period-indexed lookup from EDINET
                # EDINET periods look like: "Prior4YearDuration", "Prior3YearDuration", "CurrentYearDuration"
                # Map to ordinal: Prior4=0, Prior3=1, Prior2=2, Prior1=3, Current=4
                def period_order(p):
                    if "Prior4" in p: return 0
                    if "Prior3" in p: return 1
                    if "Prior2" in p: return 2
                    if "Prior1" in p: return 3
                    if "Current" in p: return 4
                    return 5

                def build_lookup(items):
                    """Prefer consolidated data; fall back to non-consolidated when consolidated is missing.
                    Some IFRS companies tag their JP-GAAP summary items as NonConsolidated — for those we
                    still want to surface the numbers rather than drop them."""
                    consolidated = {}
                    non_consolidated = {}
                    for item in items:
                        p = item.get("period", "")
                        order = period_order(p)
                        if order > 4:
                            continue
                        is_non = "NonConsolidated" in p
                        target = non_consolidated if is_non else consolidated
                        if order not in target:
                            target[order] = item.get("value")
                    merged = dict(non_consolidated)
                    merged.update(consolidated)
                    return merged

                rev_lk = build_lookup(rev_hist)
                ni_lk = build_lookup(profit_hist)
                eps_lk = build_lookup(eps_hist)
                bps_lk = build_lookup(bps_hist)
                dps_lk = build_lookup(dps_hist)
                assets_lk = build_lookup(assets_hist)
                eq_lk = build_lookup(eq_ratio_hist)
                op_lk = build_lookup(op_hist)
                ord_lk = build_lookup(ord_hist)
                pretax_lk = build_lookup(pretax_hist)
                op_cf_lk = build_lookup(op_cf_hist)
                inv_cf_lk = build_lookup(inv_cf_hist)
                fin_cf_lk = build_lookup(fin_cf_hist)

                # For IFRS firms that lack JP-GAAP ordinary profit, fall back to pretax as "経常相当"
                # (shown as 税引前利益 column in UI — same conceptual tier)

                # Derive fiscal year labels from the 有報 title (e.g. "(2024/04/01－2025/03/31)")
                # so we show "22/3", "23/3", ... instead of "4年前", "3年前"
                period_labels = {0: "4年前", 1: "3年前", 2: "2年前", 3: "前年", 4: "当期"}
                title = edinet_rows["title"] or ""
                m = re.search(r"[－\-~〜](\d{4})/(\d{2})/\d{2}", title)
                if m:
                    cur_y = int(m.group(1))
                    cur_m = int(m.group(2))
                    # Label format: "YY/M" — e.g. "25/3", "24/12" (2-digit year, 1-2 digit month)
                    for i in range(5):
                        yr = cur_y - (4 - i)
                        period_labels[i] = f"{yr % 100:02d}/{cur_m}"

                edinet_history = []
                for i in range(5):
                    rev = rev_lk.get(i)
                    ni = ni_lk.get(i)
                    if not rev and not ni:
                        continue
                    op = op_lk.get(i)
                    op_margin = round(op / rev * 100, 1) if (rev and op and rev > 0) else None
                    ni_margin = round(ni / rev * 100, 1) if (rev and ni and rev > 0) else None
                    eq_val = eq_lk.get(i)
                    op_cf = op_cf_lk.get(i)
                    inv_cf = inv_cf_lk.get(i)
                    fcf = (op_cf + inv_cf) if (op_cf is not None and inv_cf is not None) else None

                    edinet_history.append({
                        "period": period_labels.get(i, f"Period {i}"),
                        "revenue": rev,
                        "operatingProfit": op,
                        "ordinaryProfit": ord_lk.get(i),
                        "pretaxProfit": pretax_lk.get(i),
                        "netIncome": ni,
                        "opMargin": op_margin,
                        "niMargin": ni_margin,
                        "eps": eps_lk.get(i),
                        "bps": bps_lk.get(i),
                        "dps": dps_lk.get(i),
                        "totalAssets": assets_lk.get(i),
                        "equity": None,
                        "equityRatio": eq_val * 100 if eq_val and eq_val < 1 else eq_val,
                        "operatingCF": op_cf,
                        "investingCF": inv_cf,
                        "financingCF": fin_cf_lk.get(i),
                        "fcf": fcf,
                    })

                # Use EDINET history if it's richer than what we have
                if len(edinet_history) > len(fin_history):
                    fin_history = edinet_history
            except (json.JSONDecodeError, TypeError, KeyError):
                pass

    # Get EDINET 有価証券報告書 data if available
    conn3 = get_connection()
    edinet_row = conn3.execute(
        """SELECT metadata, title, filing_date FROM documents
           WHERE company_id = ? AND doc_type IN ('yuho', 'quarterly_report')
             AND metadata IS NOT NULL
           ORDER BY filing_date DESC LIMIT 1""",
        (code,),
    ).fetchone()
    conn3.close()

    edinet_data = None
    edinet_meta = None
    if edinet_row and edinet_row["metadata"]:
        try:
            edinet_meta = json.loads(edinet_row["metadata"])
            # Derive 5-period fiscal-year labels from the 有報 title
            periods_labels = ["4年前", "3年前", "2年前", "前年", "当期"]
            _t = edinet_row["title"] or ""
            _m = re.search(r"[－\-~〜](\d{4})/(\d{2})/\d{2}", _t)
            if _m:
                _cy = int(_m.group(1))
                _cm = int(_m.group(2))
                periods_labels = [f"{(_cy - (4 - i)) % 100:02d}/{_cm}" for i in range(5)]

            edinet_data = {
                "title": edinet_row["title"],
                "filingDate": edinet_row["filing_date"],
                "description": edinet_meta.get("description", ""),
                "risks": edinet_meta.get("risks", ""),
                "revenueHistory": sorted(edinet_meta.get("revenue_history", []), key=lambda x: x.get("period", "")),
                "profitHistory": sorted(edinet_meta.get("profit_history", []), key=lambda x: x.get("period", "")),
                "employees": edinet_meta.get("employees"),
                "periods": periods_labels,  # e.g. ["21/3","22/3","23/3","24/3","25/3"] — for Prior4…Current
                # NEW: pass through all the expanded financial fields
                "totalAssets": sorted(edinet_meta.get("total_assets", []), key=lambda x: x.get("period", "")),
                "netAssets": sorted(edinet_meta.get("net_assets", []), key=lambda x: x.get("period", "")),
                "equityRatio": sorted(edinet_meta.get("equity_ratio", []), key=lambda x: x.get("period", "")),
                "roe": sorted(edinet_meta.get("roe", []), key=lambda x: x.get("period", "")),
                "eps": sorted(edinet_meta.get("eps", []), key=lambda x: x.get("period", "")),
                "bps": sorted(edinet_meta.get("bps", []), key=lambda x: x.get("period", "")),
                "dps": sorted(edinet_meta.get("dps", []), key=lambda x: x.get("period", "")),
                "per": sorted(edinet_meta.get("per", []), key=lambda x: x.get("period", "")),
                "cashAndEquivalents": sorted(edinet_meta.get("cash_and_equivalents", []), key=lambda x: x.get("period", "")),
                "dividendPolicy": edinet_meta.get("dividend_policy", ""),
            }
        except (json.JSONDecodeError, TypeError):
            pass

    # Fill blank financials from EDINET data (決算短信 extraction sometimes misses BS/per-share)
    if fd_row and edinet_meta:
        fd_data = fd_row["data"]
        bs = fd_data.get("bs", {})
        ps = fd_data.get("per_share", {})

        def _latest_edinet_val(field_name):
            """Get latest value from EDINET multi-period data."""
            vals = edinet_meta.get(field_name, [])
            # Prefer consolidated, skip non-consolidated
            consolidated = [v for v in vals if "NonConsolidated" not in v.get("period", "")]
            source = consolidated if consolidated else vals
            return source[-1]["value"] if source else None

        # Fill blanks in financial_data from EDINET
        def _fill(target_dict, key, edinet_field, transform=None):
            """Set target_dict[key]["current"] from EDINET if missing."""
            existing = target_dict.get(key)
            # Some legacy financial_data rows store values as raw floats instead of
            # {current, prior, yoy_pct} dicts. Normalize before .get() access.
            if not isinstance(existing, dict):
                if existing is None:
                    existing = {}
                else:
                    existing = {"current": existing}
                target_dict[key] = existing
            if not existing.get("current"):
                val = _latest_edinet_val(edinet_field)
                if val is not None:
                    existing["current"] = transform(val) if transform else val

        _fill(bs, "equity", "net_assets")
        _fill(bs, "equity_ratio", "equity_ratio",
              lambda v: v * 100 if v < 1 else v)  # 0.502 → 50.2
        _fill(bs, "total_assets", "total_assets")
        _fill(ps, "bps", "bps")
        _fill(ps, "dps_annual", "dps")

        fd_data["bs"] = bs
        fd_data["per_share"] = ps

    return {
        "code": code,
        "name": company["name"],
        "sector": company["sector"],
        "report": report_data,
        "financials": fd_row["data"] if fd_row else None,
        "prices": prices,
        "stockReaction": stock_reaction,
        "finHistory": fin_history,
        "edinet": edinet_data,
    }


# ---------------------------------------------------------------------------
# /api/company/{code}/business-overview — what the company does + multi-year
# trend + segment breakdown (when backfilled by scripts/backfill_segments.py).
#
# Segment names from XBRL-CSV are English CamelCase; we translate to Japanese
# here so the UI reads naturally without a second API round-trip.
# ---------------------------------------------------------------------------

# Word-level JP translation. Applied after splitting CamelCase, matched longest-first.
# Multi-word phrases (e.g. "East Asia") need to appear before their parts to win.
_SEGMENT_PHRASES = [
    # Geographic — multi-word first
    ("East South Asia And Oceania", "東南アジア・オセアニア"),
    ("East Asia", "東アジア"),
    ("South East Asia", "東南アジア"),
    ("South Asia", "南アジア"),
    ("North America", "北米"),
    ("Central America", "中南米"),
    ("Latin America", "中南米"),
    ("Europe And US", "欧米"),
    ("Europe Middle East Africa", "欧州・中東・アフリカ"),
    ("Asia Pacific", "アジアパシフィック"),
    # Function / industry — multi-word
    ("Architectural Design And Engineering And Real Estate Services", "建築設計・エンジニアリング・不動産サービス"),
    ("Property Management And Operation", "不動産管理・運営"),
    ("Commercial Property", "商業用不動産"),
    ("Marunouchi Property", "丸の内不動産"),
    ("Property Management", "不動産管理"),
    ("Urban Development", "都市開発"),
    ("Real Estate Agents", "不動産仲介"),
    ("Real Estate Services", "不動産サービス"),
    ("Real Estate", "不動産"),
    ("Strategic Investment", "戦略投資"),
    ("Investment Management", "投資運用"),
    ("Financial Services", "金融サービス"),
    ("Digital Systems And Services", "デジタルシステム・サービス"),
    ("Green Energy And Mobility", "グリーンエネルギー・モビリティ"),
    ("Connective Industries", "コネクティブインダストリーズ"),
    ("Media EC", "メディア・EC"),
    ("Life Service", "生活サービス"),
    ("Hotel And Resort", "ホテル・リゾート"),
    ("Holding Company Investment", "持株会社投資"),
    ("Soft Bank Vision Funds Business", "ソフトバンク・ビジョン・ファンド事業"),
    ("Soft Bank", "ソフトバンク"),
    # Geographic — single word
    ("Domestic", "国内"),
    ("International", "海外"),
    ("Overseas", "海外"),
    ("Europe", "欧州"),
    ("Americas", "米州"),
    ("Asia", "アジア"),
    ("Oceania", "オセアニア"),
    ("Japan", "日本"),
    ("China", "中国"),
    # Industry — single word
    ("Automotive", "自動車"),
    ("Property", "不動産"),
    ("Management", "マネジメント"),
    ("Financial", "金融"),
    ("Insurance", "保険"),
    ("Banking", "銀行"),
    ("Retail", "小売"),
    ("Wholesale", "卸売"),
    ("Manufacturing", "製造"),
    ("Chemical", "化学"),
    ("Energy", "エネルギー"),
    ("Power", "電力"),
    ("Telecommunications", "通信"),
    ("Media", "メディア"),
    ("Entertainment", "エンタテインメント"),
    ("Healthcare", "ヘルスケア"),
    ("Pharmaceutical", "医薬品"),
    ("Logistics", "物流"),
    ("Transportation", "運輸"),
    ("Construction", "建設"),
    ("Digital", "デジタル"),
    ("Systems", "システム"),
    ("Mobility", "モビリティ"),
    ("Consumer", "コンシューマ"),
    ("Enterprise", "法人"),
    ("Distribution", "流通"),
    ("Strategic", "戦略"),
    ("Investment", "投資"),
    ("Commercial", "商業"),
    ("Residential", "住宅"),
    ("Marunouchi", "丸の内"),
    ("Cinema", "映画"),
    ("Architectural Design And Engineering", "建築設計・エンジニアリング"),
    # Suffixes & connectors
    ("Business", "事業"),
    ("Services", "サービス"),
    ("Service", "サービス"),
    ("Segment", ""),
    ("Others", "その他"),
    ("Other", "その他"),
    (" And ", "・"),   # connector: "X And Y" → "X・Y"
    (" and ", "・"),
    ("Arm", "Arm"),  # keep proper noun
]


def _translate_segment_name(raw: str) -> str:
    """Translate an English CamelCase segment name to Japanese.

    Applied longest-phrase-first so multi-word phrases win over their components.
    Unmatched fragments stay in English (CamelCase preserved with spaces) —
    intelligible fallback for company-specific terms we don't cover.
    """
    s = raw.strip()
    if not s:
        return s
    # Apply each translation in order (longest first)
    for en, ja in _SEGMENT_PHRASES:
        if en in s:
            s = s.replace(en, ja)
    # Clean up: collapse multiple spaces, trim
    import re as _re
    s = _re.sub(r"\s+", "", s).strip()  # Japanese prefers no spaces between tokens
    # Append 事業 if the name has no natural suffix (looks like a bare noun)
    if s and not any(s.endswith(suffix) for suffix in ("事業", "サービス", "ビジネス", "業", "Arm", "その他")):
        if any(ch for ch in s if "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff"):
            s = s + "事業"
    return s


@app.get("/api/company/{code}/business-overview")
@limiter.limit("120/hour")
async def get_business_overview(code: str, request: Request):
    conn = get_connection()
    try:
        company = get_company(conn, code)
        if not company:
            raise HTTPException(404, f"Company {code} not found")

        # Latest 有報 (yuho) — our richest single source of business description
        # and 5-year metric history. Quarterly reports also carry metadata, but
        # only yuho reliably has a 5-year series.
        row = conn.execute(
            """SELECT metadata, filing_date, title
               FROM documents
               WHERE company_id = ? AND doc_type = 'yuho'
                     AND metadata IS NOT NULL
               ORDER BY filing_date DESC LIMIT 1""",
            (code,),
        ).fetchone()

        if not row:
            return {
                "code": code,
                "name": company["name"],
                "description": "",
                "revenue_history": [],
                "profit_history": [],
                "has_segment_financials": False,
                "source": None,
                "note": "有価証券報告書が未取得のため、事業概要データが利用できません。",
            }

        try:
            meta = json.loads(row["metadata"]) if isinstance(row["metadata"], str) else (row["metadata"] or {})
        except Exception:
            meta = {}

        # EDINET period labels look like "Prior4YearDuration", "Prior1YearDuration",
        # "CurrentYearDuration". We only want the Duration (flow) series, not the
        # _NonConsolidatedMember variants (parent-only figures). Prefer consolidated.
        def _consolidated_series(series: list, instant: bool = False) -> list[dict]:
            """Filter an EDINET history series to the 5 consolidated Duration points.

            Returns newest-last, with a `years_ago` label (4→0).
            """
            if not isinstance(series, list):
                return []
            kind = "Instant" if instant else "Duration"
            order = {
                f"Prior4Year{kind}": 4,
                f"Prior3Year{kind}": 3,
                f"Prior2Year{kind}": 2,
                f"Prior1Year{kind}": 1,
                f"CurrentYear{kind}": 0,
            }
            out = []
            for entry in series:
                p = entry.get("period", "")
                if p in order:
                    try:
                        v = float(entry.get("value"))
                    except (TypeError, ValueError):
                        continue
                    out.append({"years_ago": order[p], "value": v})
            out.sort(key=lambda e: -e["years_ago"])  # newest-last (years_ago 4→0)
            return out

        rev_hist = _consolidated_series(meta.get("revenue_history", []))
        prof_hist = _consolidated_series(meta.get("profit_history", []))

        # Description — first 1200 chars is plenty for the card; frontend can expand
        desc = (meta.get("description") or "").strip()
        # EDINET text often starts with boilerplate headers like "３ 【事業の内容】"
        # or "3 【事業の内容】"; strip those so the card leads with content.
        import re as _re
        desc = _re.sub(r"^[\s0-9０-９]+[【\[]事業の内容[】\]]\s*", "", desc)

        # --- Segment data (if backfilled) ---------------------------------------
        # financial_data.data.segments is a list of {name, revenue, op_profit}
        # populated by scripts/backfill_segments.py. We enrich each row with
        # revenue_share / profit_share percentages so the frontend doesn't need
        # to re-sum. Only segments with non-null revenue contribute to the share.
        #
        # Segment names in XBRL-CSV are English CamelCase (e.g. "DomesticBusiness");
        # we translate to Japanese via a word dictionary + common-phrase overrides
        # so the UI reads naturally. Uncovered company-specific terms fall back to
        # the original CamelCase (intelligible, just less polished).
        fd_row = conn.execute(
            """SELECT data FROM financial_data WHERE company_id = ?
               ORDER BY fiscal_year DESC, fiscal_period DESC LIMIT 1""",
            (code,),
        ).fetchone()
        segments: list[dict] = []
        if fd_row:
            try:
                fd_data = json.loads(fd_row[0]) if isinstance(fd_row[0], str) else (fd_row[0] or {})
                segments = list(fd_data.get("segments") or [])
            except Exception:
                segments = []

        total_rev = sum(s.get("revenue") or 0 for s in segments)
        total_op = sum(s.get("op_profit") or 0 for s in segments if (s.get("op_profit") or 0) > 0)

        enriched: list[dict] = []
        for s in segments:
            rev = s.get("revenue") or 0
            op = s.get("op_profit")
            # Positive-sum denominators keep losses from distorting the share bars.
            # A segment with a loss still reports op_profit; profit_share may be None.
            rev_share = (rev / total_rev * 100) if total_rev > 0 else None
            prof_share = (op / total_op * 100) if (op is not None and op > 0 and total_op > 0) else None
            margin = (op / rev * 100) if (op is not None and rev > 0) else None
            raw_name = s.get("name") or ""
            enriched.append({
                "name": _translate_segment_name(raw_name),
                "name_en": raw_name,  # keep original in case the frontend wants a tooltip
                "revenue": rev,
                "op_profit": op,
                "margin_pct": margin,
                "revenue_share": rev_share,
                "profit_share": prof_share,
            })

        return {
            "code": code,
            "name": company["name"],
            "sector": company.get("sector", ""),
            "description": desc,
            # 5-year company-level trend (in raw yen; frontend converts to 億円)
            "revenue_history": rev_hist,
            "profit_history": prof_hist,
            "segments": enriched,
            "has_segment_financials": len(enriched) >= 2,
            "source": {
                "title": row["title"],
                "filing_date": row["filing_date"],
            },
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# /api/watchlist — user watchlist (IP-based for v1)
# ---------------------------------------------------------------------------
class WatchlistAdd(BaseModel):
    code: str

@app.get("/api/watchlist")
async def get_watchlist(request: Request):
    user = get_current_user(request)
    if user is None:
        return []  # anon: empty watchlist (frontend prompts login)
    conn = get_connection()
    rows = conn.execute(
        """SELECT w.company_id, c.name, c.sector,
                  r.signal, r.report_data
           FROM watchlist w
           JOIN companies c ON w.company_id = c.id
           LEFT JOIN reports r ON r.company_id = c.id AND r.tier = 'free'
           WHERE w.user_id = ?
           ORDER BY w.created_at DESC""",
        (user["id"],),
    ).fetchall()
    conn.close()
    results = []
    for r in rows:
        rd = json.loads(r["report_data"]) if r["report_data"] else {}
        results.append({
            "code": r["company_id"], "name": r["name"], "sector": r["sector"],
            "signal": r["signal"] or "neutral",
            "metrics": rd.get("metrics", []),
        })
    return results

@app.post("/api/watchlist")
async def add_to_watchlist(req: WatchlistAdd, user: dict = Depends(require_user)):
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) as c FROM watchlist WHERE user_id = ?",
                         (user["id"],)).fetchone()["c"]
    if count >= 5:
        conn.close()
        return JSONResponse(status_code=400, content={"error": "ウォッチリストは最大5銘柄です（無料プラン）", "code": "watchlist_limit"})
    try:
        conn.execute("INSERT INTO watchlist (id, user_id, company_id) VALUES (?, ?, ?)",
                     (str(__import__('uuid').uuid4()), user["id"], req.code))
        conn.commit()
    except Exception:
        pass  # duplicate, ignore
    conn.close()
    return {"ok": True}

@app.delete("/api/watchlist/{code}")
async def remove_from_watchlist(code: str, user: dict = Depends(require_user)):
    conn = get_connection()
    conn.execute("DELETE FROM watchlist WHERE user_id = ? AND company_id = ?",
                 (user["id"], code))
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------------------------------------------------------------------------
# /api/calendar — earnings calendar
# ---------------------------------------------------------------------------
@app.get("/api/calendar")
async def earnings_calendar(month: str = None):
    """Return earnings-calendar entries.
    - If `month=YYYY-MM` is given, return only that month.
    - Otherwise, return a rolling window from 7 days ago onward (includes recent + upcoming).
    """
    conn = get_connection()
    if month:
        rows = conn.execute(
            """SELECT ec.*, c.name, c.sector
               FROM earnings_calendar ec
               JOIN companies c ON ec.company_id = c.id
               WHERE ec.expected_date LIKE ?
                 AND ec.expected_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                 AND c.is_nikkei225 = 1
               ORDER BY ec.expected_date ASC""",
            (f"{month}%",),
        ).fetchall()
    else:
        cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        rows = conn.execute(
            """SELECT ec.*, c.name, c.sector
               FROM earnings_calendar ec
               JOIN companies c ON ec.company_id = c.id
               WHERE ec.expected_date >= ?
                 AND ec.expected_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
                 AND c.is_nikkei225 = 1
               ORDER BY ec.expected_date ASC""",
            (cutoff,),
        ).fetchall()
    conn.close()
    return [{"code": r["company_id"], "name": r["name"], "sector": r["sector"],
             "date": r["expected_date"], "fiscalYear": r["fiscal_year"],
             "fiscalPeriod": r["fiscal_period"], "confirmed": bool(r["confirmed"])}
            for r in rows]


# ---------------------------------------------------------------------------
# /api/heatmap — sector earnings heatmap
# ---------------------------------------------------------------------------
@app.get("/api/heatmap")
async def sector_heatmap(filter: str = "all"):
    conn = get_connection()
    # Latest free-tier report + latest kessan_tanshin doc per company,
    # via ROW_NUMBER() — one pass, portable SQLite + Postgres.
    rows = conn.execute(
        """WITH latest_report AS (
              SELECT company_id, signal, report_data,
                     ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY generated_at DESC) rn
              FROM reports WHERE tier = 'free'
           ), latest_doc AS (
              SELECT company_id, filing_date,
                     ROW_NUMBER() OVER (PARTITION BY company_id ORDER BY filing_date DESC) rn
              FROM documents WHERE doc_type = 'kessan_tanshin'
           )
           SELECT c.id, c.name, c.sector,
                  lr.signal, lr.report_data, ld.filing_date
           FROM companies c
           LEFT JOIN latest_report lr ON lr.company_id = c.id AND lr.rn = 1
           LEFT JOIN latest_doc    ld ON ld.company_id = c.id AND ld.rn = 1
           WHERE c.is_nikkei225 = 1
           ORDER BY c.sector, c.id""",
    ).fetchall()
    conn.close()

    sectors: dict[str, list] = {}
    for r in rows:
        rd = json.loads(r["report_data"]) if r["report_data"] else {}
        signal = r["signal"] or "not_reported"
        # Compute 5-level signal score
        signal_score = _compute_signal_score(rd)

        entry = {
            "code": r["id"], "name": r["name"],
            "signal": signal, "signalScore": signal_score,
            "filingDate": r["filing_date"],
            "metrics": rd.get("metrics", []),
        }

        if filter == "surprise" and signal_score is not None and abs(signal_score) < 30:
            continue
        if filter == "recent" and not r["filing_date"]:
            continue

        sector = r["sector"] or "その他"
        sectors.setdefault(sector, []).append(entry)

    return {"sectors": sectors}


def _compute_signal_score(report_data: dict) -> int | None:
    """Compute 5-level signal score (-100 to +100) from report metrics.
    -100..-40 = very_negative, -40..-10 = negative, -10..+10 = neutral,
    +10..+40 = positive, +40..+100 = very_positive
    """
    metrics = report_data.get("metrics", [])
    if not metrics:
        return None
    # Use net income change as primary signal
    for m in metrics:
        if "利益" in m.get("name", "") and "税" not in m.get("name", ""):
            change_str = m.get("change", "")
            try:
                val = float(change_str.replace("%", "").replace("+", "").replace(",", ""))
                return max(-100, min(100, int(val)))
            except (ValueError, AttributeError):
                pass
    return None


def _signal_from_score(score: int | None) -> str:
    """Convert numeric score to 5-level signal label."""
    if score is None:
        return "not_reported"
    if score >= 40:
        return "very_positive"
    if score >= 10:
        return "positive"
    if score >= -10:
        return "neutral"
    if score >= -40:
        return "negative"
    return "very_negative"


# ---------------------------------------------------------------------------
# /api/news/{code} — Multi-source aggregated news
# ---------------------------------------------------------------------------
@app.get("/api/news/{code}")
async def company_news(code: str, lang: str = "ja", limit: int = 15):
    """Fetch recent news for a company from multiple sources:
    Google News + Yahoo Finance JP + JP business RSS feeds.

    Cached 30 minutes per company.
    """
    conn = get_connection()
    company = get_company(conn, code)
    conn.close()
    if not company:
        raise HTTPException(404, "Company not found")

    from pipeline.news import get_company_news
    return get_company_news(code, company["name"], limit=limit, lang=lang)


# ---------------------------------------------------------------------------
# /api/disclosures — IR disclosures feed (業績修正, 自社株買い, M&A, etc.)
# ---------------------------------------------------------------------------

DISCLOSURE_TYPE_LABELS = {
    "forecast_revision": ("業績修正", "📈"),
    "buyback": ("自社株買い", "💰"),
    "dividend_change": ("配当修正", "💵"),
    "ma": ("M&A", "🤝"),
    "equity_issuance": ("増資・新株発行", "📉"),
    "stock_split": ("株式分割", "✂️"),
    "partnership": ("業務提携", "🤝"),
    "ir_event": ("IR資料・説明会", "🎤"),
}


def _classify_disclosure_subtype(title: str, type_key: str) -> dict:
    """Extract sub-type and direction from disclosure title.
    Returns: {"subtype": str, "direction": "positive"|"negative"|"neutral", "label": str}
    """
    t = title

    if type_key == "forecast_revision":
        if "上方修正" in t:
            return {"subtype": "上方修正", "direction": "positive", "label": "上方修正"}
        if "下方修正" in t:
            return {"subtype": "下方修正", "direction": "negative", "label": "下方修正"}
        if "業績予想" in t and "修正" in t:
            return {"subtype": "業績修正", "direction": "neutral", "label": "業績予想修正"}
        return {"subtype": "予想開示", "direction": "neutral", "label": "業績予想"}

    if type_key == "buyback":
        if "終了" in t:
            return {"subtype": "終了", "direction": "neutral", "label": "取得終了"}
        if "状況" in t:
            return {"subtype": "状況報告", "direction": "neutral", "label": "取得状況"}
        if "決定" in t or "に関するお知らせ" in t:
            return {"subtype": "決定", "direction": "positive", "label": "取得決定"}
        return {"subtype": "buyback", "direction": "positive", "label": "自社株買い"}

    if type_key == "dividend_change":
        if "増配" in t:
            return {"subtype": "増配", "direction": "positive", "label": "増配"}
        if "減配" in t:
            return {"subtype": "減配", "direction": "negative", "label": "減配"}
        if "復配" in t:
            return {"subtype": "復配", "direction": "positive", "label": "復配"}
        if "無配" in t or "見送り" in t:
            return {"subtype": "無配", "direction": "negative", "label": "無配転落"}
        return {"subtype": "修正", "direction": "neutral", "label": "配当修正"}

    if type_key == "ma":
        if "完全子会社化" in t:
            return {"subtype": "完全子会社化", "direction": "neutral", "label": "完全子会社化"}
        if "TOB" in t or "公開買付" in t:
            return {"subtype": "TOB", "direction": "neutral", "label": "TOB"}
        if "事業譲渡" in t:
            return {"subtype": "事業譲渡", "direction": "neutral", "label": "事業譲渡"}
        if "合併" in t:
            return {"subtype": "合併", "direction": "neutral", "label": "合併"}
        if "資本業務提携" in t:
            return {"subtype": "資本業務提携", "direction": "neutral", "label": "資本業務提携"}
        return {"subtype": "M&A", "direction": "neutral", "label": "M&A"}

    if type_key == "equity_issuance":
        if "MSCB" in t or "転換社債" in t:
            return {"subtype": "MSCB", "direction": "negative", "label": "MSCB発行"}
        if "第三者割当" in t:
            return {"subtype": "第三者割当", "direction": "negative", "label": "第三者割当"}
        if "公募" in t:
            return {"subtype": "公募増資", "direction": "negative", "label": "公募増資"}
        return {"subtype": "新株発行", "direction": "negative", "label": "新株発行"}

    if type_key == "stock_split":
        if "併合" in t:
            return {"subtype": "株式併合", "direction": "neutral", "label": "株式併合"}
        return {"subtype": "株式分割", "direction": "positive", "label": "株式分割"}

    return {"subtype": type_key, "direction": "neutral", "label": ""}


@app.get("/api/disclosures")
async def list_disclosures(type: str = None, code: str = None, limit: int = 100):
    """List recent IR disclosures (non-earnings).

    Args:
        type: filter by disclosure type (e.g. 'forecast_revision', 'buyback')
        code: filter by company code
        limit: max results (default 100, max 500)
    """
    limit = min(max(limit, 1), 500)

    where = ["d.doc_type IN ('forecast_revision','buyback','dividend_change','ma','equity_issuance','stock_split','partnership','ir_event')"]
    params = []
    if type:
        where = ["d.doc_type = ?"]
        params.append(type)
    if code:
        where.append("d.company_id = ?")
        params.append(code)

    where_sql = " AND ".join(where)

    conn = get_connection()
    rows = conn.execute(
        f"""SELECT d.id, d.company_id, d.doc_type, d.title, d.filing_date,
                   d.pdf_url, c.name, c.sector
           FROM documents d
           JOIN companies c ON d.company_id = c.id
           WHERE {where_sql}
           ORDER BY d.filing_date DESC
           LIMIT ?""",
        (*params, limit),
    ).fetchall()
    conn.close()

    results = []
    for r in rows:
        type_key = r["doc_type"]
        label, icon = DISCLOSURE_TYPE_LABELS.get(type_key, (type_key, "📄"))
        sub = _classify_disclosure_subtype(r["title"], type_key)
        results.append({
            "id": r["id"],
            "code": r["company_id"],
            "name": r["name"],
            "sector": r["sector"],
            "type": type_key,
            "typeLabel": label,
            "icon": icon,
            "title": r["title"],
            "date": r["filing_date"],
            "pdfUrl": r["pdf_url"],
            "subtype": sub["subtype"],
            "subtypeLabel": sub["label"],
            "direction": sub["direction"],  # positive/negative/neutral for color coding
        })
    return results


# In-memory cache for AI-generated disclosure summaries
_disclosure_summary_cache: dict[str, dict] = {}

FREE_AI_SUMMARIES_PER_DAY = 3


def _check_summary_quota(ip: str) -> dict:
    """Returns {used: int, limit: int, remaining: int, allowed: bool}.

    Uses the usage_events table (alembic schema). For anon users, IP is stored
    in metadata.ip so we can window-count without a user row.
    """
    conn = get_connection()
    used = conn.execute(
        """SELECT COUNT(*) as c FROM usage_events
           WHERE kind = 'ai_summary'
             AND created_at > datetime('now', '-1 day')
             AND user_id IS NULL
             AND metadata->>'ip' = ?""",
        (ip,),
    ).fetchone()["c"]
    conn.close()
    return {
        "used": used,
        "limit": FREE_AI_SUMMARIES_PER_DAY,
        "remaining": max(0, FREE_AI_SUMMARIES_PER_DAY - used),
        "allowed": used < FREE_AI_SUMMARIES_PER_DAY,
    }


@app.post("/api/disclosures/{disclosure_id}/summarize")
async def summarize_disclosure(disclosure_id: str, request: Request):
    """Use Claude to generate a rich 3-sentence analysis of a disclosure.
    Free tier: 3 summaries/day per IP. Paid tier: unlimited (TODO).
    Cached per disclosure ID."""
    import shutil, subprocess

    ip = get_remote_address(request)

    # Cached results are free (don't count against quota)
    if disclosure_id in _disclosure_summary_cache:
        cached = _disclosure_summary_cache[disclosure_id]
        return {**cached, "cached": True, "quota": _check_summary_quota(ip)}

    # Check quota
    quota = _check_summary_quota(ip)
    if not quota["allowed"]:
        return JSONResponse(status_code=402, content={
            "error": "本日のAI要約は無料枠（3回）を使い切りました。プレミアムプランで無制限に。",
            "code": "summary_quota_exceeded",
            "quota": quota,
            "upgrade_price_jpy": 980,
        })

    conn = get_connection()
    row = conn.execute(
        """SELECT d.id, d.title, d.doc_type, d.filing_date, d.pdf_path, d.pdf_url,
                  c.id as code, c.name, c.sector
           FROM documents d JOIN companies c ON d.company_id = c.id
           WHERE d.id = ?""",
        (disclosure_id,),
    ).fetchone()

    if not row:
        conn.close()
        raise HTTPException(404, "Disclosure not found")

    code = row["code"]
    type_label = DISCLOSURE_TYPE_LABELS.get(row["doc_type"], (row["doc_type"], "📄"))[0]

    # Gather richer context
    context_parts = [
        f"会社: {row['name']} ({code})",
        f"セクター: {row['sector']}",
        f"開示種別: {type_label}",
        f"開示日: {row['filing_date']}",
        f"タイトル: {row['title']}",
    ]

    # Include latest financial snapshot
    fd_row = get_financial_data(conn, code)
    if fd_row:
        fd = fd_row["data"]
        pl = fd.get("pl", {})
        bs = fd.get("bs", {})
        if pl.get("revenue", {}).get("current"):
            context_parts.append(f"\n直近決算 ({fd.get('fiscal_year','')} {fd.get('fiscal_period','')}):")
            context_parts.append(f"  売上高: {pl['revenue']['current']:,.0f}百万円 (YoY {pl['revenue'].get('yoy_pct', 'N/A')}%)")
            if pl.get("net_income", {}).get("current"):
                context_parts.append(f"  最終利益: {pl['net_income']['current']:,.0f}百万円 (YoY {pl['net_income'].get('yoy_pct', 'N/A')}%)")
            if bs.get("equity_ratio", {}).get("current"):
                context_parts.append(f"  自己資本比率: {bs['equity_ratio']['current']}%")

    # Include recent stock price for context
    prices = get_stock_prices(conn, code, days=30)
    if prices:
        latest = prices[-1]
        first = prices[0]
        change_pct = round((latest["close"] - first["close"]) / first["close"] * 100, 1)
        context_parts.append(f"\n直近30日株価: {latest['close']:,.0f}円 ({change_pct:+.1f}%)")

    # Try to extract PDF text if available
    pdf_text = ""
    if row["pdf_path"] and _os.path.exists(row["pdf_path"]):
        try:
            from pipeline.pdf_extract import extract_full_text
            full_text = extract_full_text(row["pdf_path"])
            if full_text:
                pdf_text = full_text[:3000]  # First 3000 chars
        except Exception:
            pass

    conn.close()

    if not shutil.which("claude"):
        fallback = f"{row['name']}が{type_label}を発表しました。詳細は本文をご確認ください。"
        return {"summary": fallback, "keyPoints": [], "impact": "neutral", "cached": False, "quota": quota}

    prompt = f"""あなたは日本株の専門アナリストです。以下のIR開示について、投資家向けに簡潔で実用的な分析を提供してください。

【企業データ】
{chr(10).join(context_parts)}

{f"【開示文書（抜粋）】{chr(10)}{pdf_text}" if pdf_text else ""}

以下のJSON形式で出力してください:

{{
  "summary": "1〜2文の簡潔な要約（80字以内）。具体的な数字を含める",
  "keyPoints": ["重要ポイント1", "重要ポイント2", "重要ポイント3"],
  "impact": "positive | negative | neutral",
  "context": "1文。直近決算や株価の文脈での解釈（50字以内）"
}}

ルール:
- summaryは「お知らせ」「に関する」等を省き、ポイントを直接書く
- keyPointsは各30字以内、最大3つ
- impactは事実ベース（推測は避ける）
- contextは直近の業績トレンドと開示の整合性を述べる
- 投資判断（買い時/売り時/有望/推奨）は使わない
- 数字は必ずデータに基づく

JSON出力:"""

    try:
        result = subprocess.run(
            ["claude", "-p", "--output-format", "text"],
            input=prompt, capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            raise Exception(f"claude exit {result.returncode}")

        output = result.stdout.strip()
        # Extract JSON
        import re as _re
        json_match = _re.search(r"\{[\s\S]*\}", output)
        if not json_match:
            raise Exception("no JSON in output")

        parsed = json.loads(json_match.group(0))
        analysis = {
            "summary": parsed.get("summary", "")[:200],
            "keyPoints": parsed.get("keyPoints", [])[:3],
            "impact": parsed.get("impact", "neutral"),
            "context": parsed.get("context", "")[:150],
        }

        # Cache the result
        _disclosure_summary_cache[disclosure_id] = analysis

        # Record usage in unified usage_events (alembic schema).
        conn = get_connection()
        conn.execute(
            "INSERT INTO usage_events (id, user_id, kind, resource_id, metadata) "
            "VALUES (?, NULL, 'ai_summary', ?, ?)",
            (str(_uuid.uuid4()), disclosure_id, json.dumps({"ip": ip})),
        )
        conn.commit()
        conn.close()

        return {**analysis, "cached": False, "quota": _check_summary_quota(ip)}
    except Exception as e:
        # Fallback to title-based summary
        fallback = {
            "summary": f"{type_label}: {row['title'][:80]}",
            "keyPoints": [],
            "impact": "neutral",
            "context": "",
        }
        return {**fallback, "cached": False, "quota": quota, "error": str(e)}


# ---------------------------------------------------------------------------
# /api/premium — premium reports catalog
# ---------------------------------------------------------------------------
import uuid as _uuid

class PremiumReportCreate(BaseModel):
    report_type: str = "company"  # company | industry | macro | theme
    company_id: str | None = None
    sector: str | None = None
    title: str
    summary: str | None = None
    preview: str | None = None
    content: str
    price_jpy: int = 980
    author: str = "AI Analyst"
    tags: str | None = None
    cover_emoji: str = "📊"


@app.get("/api/premium")
async def list_premium_reports(request: Request, type: str = None, sector: str = None):
    """List all premium reports with lock state for current user."""
    user = get_current_user(request)
    user_id = user["id"] if user else None
    conn = get_connection()

    where = []
    params: list = []
    if type:
        where.append("p.report_type = ?")
        params.append(type)
    if sector:
        where.append("p.sector = ?")
        params.append(sector)
    where_sql = "WHERE " + " AND ".join(where) if where else ""

    # For anon users, the LEFT JOIN with user_id IS NULL filter yields no rows,
    # so purchase_id is always NULL → unlocked=False. Logged-in users see their unlocks.
    rows = conn.execute(
        f"""SELECT p.*, c.name as company_name, c.sector as company_sector,
                   pp.id as purchase_id
            FROM premium_reports p
            LEFT JOIN companies c ON p.company_id = c.id
            LEFT JOIN premium_purchases pp ON pp.report_id = p.id AND pp.user_id = ?
            {where_sql}
            ORDER BY p.published_at DESC""",
        (user_id, *params),
    ).fetchall()
    conn.close()

    return [
        {
            "id": r["id"],
            "type": r["report_type"],
            "code": r["company_id"],
            "companyName": r["company_name"],
            "sector": r["sector"] or r["company_sector"],
            "title": r["title"],
            "summary": r["summary"],
            "preview": r["preview"],
            "priceJpy": r["price_jpy"],
            "publishedAt": r["published_at"],
            "author": r["author"],
            "tags": r["tags"].split(",") if r["tags"] else [],
            "coverEmoji": r["cover_emoji"],
            "unlocked": r["purchase_id"] is not None,
        }
        for r in rows
    ]


@app.get("/api/premium/{report_id}")
async def get_premium_report(report_id: str, request: Request):
    """Get report. Tier ≥ trial gets full content; lower tiers see preview only."""
    from auth.deps import _effective_tier  # local import to avoid cycle

    conn = get_connection()
    row = conn.execute(
        """SELECT p.*, c.name as company_name, c.sector as company_sector
           FROM premium_reports p
           LEFT JOIN companies c ON p.company_id = c.id
           WHERE p.id = ?""",
        (report_id,),
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(404, "Report not found")

    user = get_current_user(request)
    tier = _effective_tier(user) if user else "anon"
    unlocked = tier in ("trial", "pro")

    base = {
        "id": row["id"],
        "type": row["report_type"],
        "code": row["company_id"],
        "companyName": row["company_name"],
        "sector": row["sector"] or row["company_sector"],
        "title": row["title"],
        "summary": row["summary"],
        "preview": row["preview"],
        "priceJpy": row["price_jpy"],
        "publishedAt": row["published_at"],
        "author": row["author"],
        "tags": row["tags"].split(",") if row["tags"] else [],
        "coverEmoji": row["cover_emoji"],
        "unlocked": unlocked,
    }
    if unlocked:
        base["content"] = row["content"]
        log_delivery(user["id"] if user else None, "premium_report.read",
                     f"report:{report_id}", {"tier": tier})
    return base


@app.post("/api/premium/{report_id}/unlock")
async def unlock_premium_report_deprecated(report_id: str):
    """Deprecated — subscription replaced pay-per-report. Returns 410 Gone."""
    raise HTTPException(
        status_code=410,
        detail={
            "code": "deprecated",
            "message": "個別購入は廃止されました。サブスクリプションに加入してください。",
        },
    )


@app.post("/api/premium/admin/upload")
async def upload_premium_report(
    req: PremiumReportCreate,
    admin: dict = Depends(require_admin),
):
    """Upload a new premium report. Requires role='admin'."""
    conn = get_connection()
    report_id = str(_uuid.uuid4())
    conn.execute(
        """INSERT INTO premium_reports
           (id, report_type, company_id, sector, title, summary, preview, content,
            price_jpy, author, tags, cover_emoji)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (report_id, req.report_type, req.company_id, req.sector, req.title,
         req.summary, req.preview, req.content, req.price_jpy, req.author,
         req.tags, req.cover_emoji),
    )
    conn.commit()
    conn.close()
    return {"id": report_id, "ok": True}


# ---------------------------------------------------------------------------
# /api/share/{code} — OGP share card data
# ---------------------------------------------------------------------------
@app.get("/api/share/{code}")
async def share_card(code: str):
    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        raise HTTPException(404, "Company not found")

    report_row = conn.execute(
        "SELECT report_data, signal FROM reports WHERE company_id = ? ORDER BY generated_at DESC LIMIT 1",
        (code,),
    ).fetchone()
    conn.close()

    rd = json.loads(report_row["report_data"]) if report_row and report_row["report_data"] else {}
    signal = report_row["signal"] if report_row else "neutral"
    metrics = rd.get("metrics", [])
    summary = rd.get("summary", "")
    signal_score = _compute_signal_score(rd)

    return {
        "code": code,
        "name": company["name"],
        "sector": company["sector"],
        "signal": signal,
        "signalScore": signal_score,
        "signalLabel": _signal_from_score(signal_score),
        "metrics": metrics[:3],
        "summary": summary[:100] + ("..." if len(summary) > 100 else ""),
        "ogp": {
            "title": f"{company['name']}({code}) — AI決算分析 | Nikkei225 AI",
            "description": summary[:150] if summary else f"{company['name']}の最新決算をAIが分析",
        },
    }


# ---------------------------------------------------------------------------
# /api/report/{code}/full — comprehensive AI report with news
# ---------------------------------------------------------------------------
@app.post("/api/report/{code}/full")
@limiter.limit("10/hour")
async def generate_full_report(code: str, request: Request):
    """Generate a comprehensive report using all data sources + live news."""
    import subprocess, shutil

    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        raise HTTPException(404, "Company not found")

    # Gather ALL data
    fd_row = get_financial_data(conn, code)
    prices = get_stock_prices(conn, code, days=60)
    history_rows = get_financial_history(conn, code, limit=8)

    report_row = conn.execute(
        "SELECT report_data, signal FROM reports WHERE company_id = ? ORDER BY generated_at DESC LIMIT 1",
        (code,),
    ).fetchone()

    edinet_row = conn.execute(
        """SELECT metadata, title FROM documents
           WHERE company_id = ? AND doc_type IN ('yuho', 'quarterly_report')
             AND metadata IS NOT NULL
           ORDER BY filing_date DESC LIMIT 1""",
        (code,),
    ).fetchone()
    conn.close()

    # Build comprehensive context
    parts = [f"# {company['name']}（{code}）総合分析レポート\n"]
    parts.append(f"セクター: {company['sector']}")

    # Financial data
    if fd_row:
        fd = fd_row["data"]
        parts.append(f"\n## 最新決算データ ({fd.get('fiscal_year','')} {fd.get('fiscal_period','')})")
        parts.append(f"会計基準: {fd.get('accounting_standard', 'N/A')}")
        pl = fd.get("pl", {})
        for key, label in [("revenue","売上高"), ("operating_profit","営業利益"), ("pretax_profit","税引前利益"), ("net_income","最終利益")]:
            pair = pl.get(key, {})
            if pair.get("current"):
                yoy = f" (YoY {pair.get('yoy_pct')}%)" if pair.get("yoy_pct") else ""
                parts.append(f"  {label}: {pair['current']:,.0f}百万円{yoy}")
        bs = fd.get("bs", {})
        if bs.get("equity_ratio", {}).get("current"):
            parts.append(f"  自己資本比率: {bs['equity_ratio']['current']}%")
        ps = fd.get("per_share", {})
        if ps.get("eps", {}).get("current"):
            parts.append(f"  EPS: {ps['eps']['current']}円")

    # Historical trend
    if history_rows:
        parts.append(f"\n## 業績推移 ({len(history_rows)}期分)")
        for hr in reversed(history_rows):
            d = hr["data"]
            rev = d.get("pl", {}).get("revenue", {}).get("current")
            ni = d.get("pl", {}).get("net_income", {}).get("current")
            parts.append(f"  {d.get('fiscal_year','')} {d.get('fiscal_period','')}: 売上{rev:,.0f}百万円 / 最終利益{ni:,.0f}百万円" if rev and ni else "")

    # Stock price
    if prices:
        latest = prices[-1]
        oldest = prices[0]
        high = max(p["close"] for p in prices)
        low = min(p["close"] for p in prices)
        change_pct = round((latest["close"] - oldest["close"]) / oldest["close"] * 100, 1)
        parts.append(f"\n## 株価データ (60日間)")
        parts.append(f"  直近終値: {latest['close']:,.0f}円 ({latest['date']})")
        parts.append(f"  60日間高値: {high:,.0f}円 / 安値: {low:,.0f}円")
        parts.append(f"  60日間変動: {change_pct:+.1f}%")
        # Simple technicals
        closes = [p["close"] for p in prices]
        ma25 = sum(closes[-25:]) / 25 if len(closes) >= 25 else None
        if ma25:
            above = "上回る" if latest["close"] > ma25 else "下回る"
            parts.append(f"  25日移動平均: {ma25:,.0f}円 (現在値が{above})")

    # Report summary
    if report_row and report_row["report_data"]:
        rd = json.loads(report_row["report_data"])
        if rd.get("summary"):
            parts.append(f"\n## AI決算分析サマリー")
            parts.append(rd["summary"])
        if rd.get("riskFlags"):
            parts.append(f"\n## リスクフラグ")
            for flag in rd["riskFlags"]:
                parts.append(f"  - {flag}")

    # EDINET data
    if edinet_row and edinet_row["metadata"]:
        meta = json.loads(edinet_row["metadata"])
        if meta.get("description"):
            parts.append(f"\n## 事業内容 (有価証券報告書)")
            parts.append(meta["description"][:500])
        if meta.get("risks"):
            parts.append(f"\n## 事業リスク (有価証券報告書)")
            parts.append(meta["risks"][:500])

    context = "\n".join(parts)

    # Fetch live news via web search
    news_text = ""
    try:
        news_result = subprocess.run(
            ["claude", "-p", "--output-format", "text"],
            input=f"Search the web for the latest news about {company['name']} ({code}.T) Japanese stock in the past 2 weeks. Return ONLY 5 bullet points of the most important news items with dates. No commentary. Japanese language.",
            capture_output=True, text=True, timeout=20,
        )
        if news_result.returncode == 0 and news_result.stdout.strip():
            news_text = news_result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    if news_text:
        context += f"\n\n## 最新ニュース (直近2週間)\n{news_text}"

    # Generate comprehensive report via Claude CLI
    prompt = f"""以下の全データを基に、{company['name']}の包括的な投資分析レポートを日本語で生成してください。

構成:
1. **総合評価** (1段落: 強気/弱気/中立の判断と根拠)
2. **業績分析** (決算データの解釈、前年比較、トレンド)
3. **収益性・財務健全性** (利益率、自己資本比率、EPS推移)
4. **株価テクニカル** (60日間の値動き、移動平均との位置関係)
5. **リスク要因** (決算短信+有価証券報告書のリスク統合)
6. **直近ニュース・材料** (ニュースの業績への影響分析)
7. **注目ポイント** (今後の決算で注視すべき3つのポイント)

ルール:
- 数字は必ずデータに基づく
- 割安/買い時/有望/推奨/売り時は使わない
- 簡潔で読みやすく（各セクション3-5文）
- マークダウン形式

{context}"""

    if not shutil.which("claude"):
        raise HTTPException(503, "Claude CLI not available")

    async def stream_report():
        try:
            proc = subprocess.Popen(
                ["claude", "-p", "--output-format", "text"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            proc.stdin.write(prompt)
            proc.stdin.close()

            # Stream output in chunks
            while True:
                chunk = proc.stdout.read(50)
                if not chunk:
                    break
                yield f"data: {json.dumps({'text': chunk})}\n\n"
                await asyncio.sleep(0.01)

            proc.wait(timeout=60)
        except Exception:
            yield f"data: {json.dumps({'text': '\n\n⚠ レポート生成中にエラーが発生しました。'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(stream_report(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# /api/chat/{code} — streaming AI chat (with mock fallback)
# ---------------------------------------------------------------------------

def _build_company_context(code: str) -> tuple[dict | None, str]:
    """Build context string from DB for a company. Returns (company_dict, context_str)."""
    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        return None, ""

    fd_row = get_financial_data(conn, code)
    prices = get_stock_prices(conn, code, days=30)
    report_row = conn.execute(
        "SELECT report_data FROM reports WHERE company_id = ? ORDER BY generated_at DESC LIMIT 1",
        (code,),
    ).fetchone()
    conn.close()

    parts = [
        f"企業: {company['name']} ({code})",
        f"セクター: {company['sector']}",
    ]

    if fd_row:
        fd = fd_row["data"]
        parts.append(f"会計基準: {fd.get('accounting_standard', 'N/A')}")
        parts.append(f"決算期: {fd.get('fiscal_year', '')} {fd.get('fiscal_period', '')}")
        pl = fd.get("pl", {})
        if pl.get("revenue", {}).get("current"):
            parts.append(f"売上高: {pl['revenue']['current']:,.0f}百万円 (YoY {pl['revenue'].get('yoy_pct', 'N/A')}%)")
        if pl.get("net_income", {}).get("current"):
            parts.append(f"最終利益: {pl['net_income']['current']:,.0f}百万円 (YoY {pl['net_income'].get('yoy_pct', 'N/A')}%)")
        if pl.get("pretax_profit", {}).get("current"):
            parts.append(f"税引前利益: {pl['pretax_profit']['current']:,.0f}百万円 (YoY {pl['pretax_profit'].get('yoy_pct', 'N/A')}%)")
        bs = fd.get("bs", {})
        if bs.get("equity_ratio", {}).get("current"):
            parts.append(f"自己資本比率: {bs['equity_ratio']['current']}% (前期末: {bs['equity_ratio'].get('prior', 'N/A')}%)")
        if bs.get("total_assets", {}).get("current"):
            parts.append(f"総資産: {bs['total_assets']['current']:,.0f}百万円")
        if bs.get("equity", {}).get("current"):
            parts.append(f"親会社帰属持分: {bs['equity']['current']:,.0f}百万円")
        ps = fd.get("per_share", {})
        if ps.get("eps", {}).get("current"):
            parts.append(f"EPS: {ps['eps']['current']}円 (前期: {ps['eps'].get('prior', 'N/A')}円)")

    if prices:
        latest = prices[-1]
        parts.append(f"直近株価: {latest['close']:,.0f}円 ({latest['date']})")

    # NOTE: `reports.report_data.summary` is intentionally NOT injected here.
    # That cached prose (from a prior LLM pipeline pass) makes the chat model
    # regurgitate stale analysis instead of calling live tools. For fresh
    # analysis, the chat loop must invoke fetch_news / fetch_disclosures /
    # fetch_edinet_filing, which return cite-able, timestamped data.

    return company, "\n".join(parts)


def _smart_chat_response(code: str, message: str) -> str:
    """Generate a data-driven response from actual extracted financial data."""
    from pipeline.smart_chat import generate_smart_response
    return generate_smart_response(code, message)


def _claude_cli_response(code: str, message: str, history: list[dict]) -> str:
    """Use claude CLI (Claude Code) as AI backend for testing."""
    import subprocess

    _, context = _build_company_context(code)
    if not context:
        return _smart_chat_response(code, message)

    # Build conversation history with smart truncation
    # Always preserve the FIRST report (if generated) + last 4 turns
    # This keeps the comprehensive report context across follow-ups
    history_text = ""
    if history:
        # Find the most recent "report" message (long assistant message > 1000 chars)
        report_msg = None
        report_idx = -1
        for i in range(len(history) - 1, -1, -1):
            h = history[i]
            if h.get("role") == "assistant" and len(h.get("content", "")) > 1000:
                report_msg = h
                report_idx = i
                break

        # Get recent turns (last 4)
        recent = history[-4:] if len(history) > 4 else history

        # Build history with report (if exists and not in recent) + recent turns
        included = []
        if report_msg and report_idx < len(history) - 4:
            user_q = history[report_idx - 1] if report_idx > 0 else None
            if user_q:
                included.append(user_q)
            # Truncate the report to first 1500 chars to save tokens
            truncated_report = dict(report_msg)
            if len(report_msg["content"]) > 1500:
                truncated_report["content"] = report_msg["content"][:1500] + "\n...(以下省略)"
            included.append(truncated_report)
            included.append({"role": "system", "content": "[省略: 中間の会話]"})

        included.extend(recent)

        for h in included:
            role = "ユーザー" if h["role"] == "user" else "アナリスト" if h["role"] == "assistant" else "システム"
            history_text += f"{role}: {h['content']}\n\n"

    prompt = f"""あなたは日本株のAIアナリストです。以下のルールと企業データに基づいて、ユーザーの質問に簡潔に答えてください。

ルール:
- 日本語で回答
- 数字はデータに基づく。推測しない
- 割安/買い時/有望/推奨/売り時は使わない
- 簡潔に（300字以内）。表は使ってよい
- 丁寧語で回答
- 会話履歴を踏まえて、フォローアップ質問に文脈を維持して答える

【企業データ】
{context}

{f"【会話履歴】{chr(10)}{history_text}" if history_text else ""}
ユーザーの質問: {message}"""

    try:
        result = subprocess.run(
            ["claude", "-p", "--output-format", "text"],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    # Fallback to smart_chat
    return _smart_chat_response(code, message)


# ---------------------------------------------------------------------------
# Chat (server-side threads + tool-use streaming)
# ---------------------------------------------------------------------------

def _resolve_owner(request: Request, response: Response | None = None,
                   *, create_anon: bool = False) -> tuple[str | None, str | None]:
    """Resolve the current caller to (user_id, anon_session). Exactly one
    will be non-null; if the user is logged in, anon is ignored."""
    user = get_current_user(request)
    if user:
        return user["id"], None
    if create_anon and response is not None:
        return None, ensure_anon_session(request, response)
    return None, read_anon_session(request)


def _chat_quota_snapshot(request: Request) -> dict:
    """Return a compact representation of the caller's chat_message quota
    so the UI can show N/M usage."""
    from auth.deps import _effective_tier as _eff
    user = get_current_user(request)
    tier = _eff(user) if user else "anon"
    win = TIER_LIMITS[tier]["chat_message"]
    tool_cap = CHAT_TOOL_ITERATIONS.get(tier, 0)
    used = None
    if win.limit is not None and user:
        from pipeline.pg import get_connection as _pg
        with _pg() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT count(*) FROM usage_events
                        WHERE user_id = %s AND kind = 'chat_message'
                          AND created_at > NOW() - (%s::interval)""",
                    (user["id"], win.window),
                )
                used = cur.fetchone()[0]
    return {
        "tier": tier,
        "limit": win.limit,
        "window": win.window,
        "used": used,
        "tool_iterations_max": tool_cap,
    }


def _enforce_chat_message_quota(request: Request) -> tuple[str | None, str]:
    """Imperative quota check for /messages POST. Returns (user_id, tier).

    Raises 429 when the caller has exhausted their window.
    """
    from auth.deps import _tier_for_quota
    tier, user_id = _tier_for_quota(request)
    win = TIER_LIMITS[tier]["chat_message"]
    if win.unlimited():
        return user_id, tier
    if win.limit == 0:
        raise HTTPException(
            status_code=402,
            detail={"code": "payment_required", "message": "この機能はサブスクリプション限定です"},
        )
    from pipeline.pg import get_connection as _pg
    with _pg() as conn:
        with conn.cursor() as cur:
            if user_id:
                cur.execute(
                    """SELECT count(*) FROM usage_events
                        WHERE user_id = %s AND kind = 'chat_message'
                          AND created_at > NOW() - (%s::interval)""",
                    (user_id, win.window),
                )
            else:
                ip = request.client.host if request.client else None
                cur.execute(
                    """SELECT count(*) FROM usage_events
                        WHERE user_id IS NULL AND kind = 'chat_message'
                          AND metadata->>'ip' = %s
                          AND created_at > NOW() - (%s::interval)""",
                    (ip, win.window),
                )
            used = cur.fetchone()[0]
    if used >= win.limit:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "quota_exceeded",
                "message": "本日の利用回数上限に達しました",
                "limit": win.limit,
                "window": win.window,
                "current_tier": tier,
            },
        )
    return user_id, tier


@app.post("/api/chat/threads")
async def chat_thread_create(body: CreateThreadBody, request: Request, response: Response):
    conn = get_connection()
    company = get_company(conn, body.code)
    conn.close()
    if not company:
        raise HTTPException(404, f"Company {body.code} not found")
    user_id, anon = _resolve_owner(request, response, create_anon=True)
    thread = create_thread(
        code=body.code, user_id=user_id, anon_session=anon, title=body.title,
    )
    return thread


@app.get("/api/chat/threads")
async def chat_thread_list(request: Request, code: str | None = None, limit: int = 20):
    user_id, anon = _resolve_owner(request, None, create_anon=False)
    if not user_id and not anon:
        return []
    return list_threads(code=code, user_id=user_id, anon_session=anon, limit=min(limit, 100))


@app.patch("/api/chat/threads/{thread_id}")
async def chat_thread_rename(thread_id: str, body: RenameThreadBody, request: Request):
    thread = get_thread(thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")
    user_id, anon = _resolve_owner(request, None)
    if not assert_thread_owner(thread, user_id=user_id, anon_session=anon):
        raise HTTPException(403, "Forbidden")
    rename_thread(thread_id, body.title)
    return get_thread(thread_id)


@app.delete("/api/chat/threads/{thread_id}")
async def chat_thread_archive(thread_id: str, request: Request):
    thread = get_thread(thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")
    user_id, anon = _resolve_owner(request, None)
    if not assert_thread_owner(thread, user_id=user_id, anon_session=anon):
        raise HTTPException(403, "Forbidden")
    _chat_archive_thread(thread_id)
    return {"ok": True}


@app.get("/api/chat/threads/{thread_id}/messages")
async def chat_thread_messages(thread_id: str, request: Request,
                               before: str | None = None, limit: int = 50):
    thread = get_thread(thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")
    user_id, anon = _resolve_owner(request, None)
    if not assert_thread_owner(thread, user_id=user_id, anon_session=anon):
        raise HTTPException(403, "Forbidden")
    msgs = list_messages(thread_id, before=before, limit=min(limit, 200))
    return {"thread": thread, "messages": msgs, "quota": _chat_quota_snapshot(request)}


async def _stream_chat_turn(
    *, thread: dict, user_message: str, request: Request,
    legacy_wire_format: bool = False,
):
    """Shared streaming generator used by both the thread-aware endpoint and
    the legacy /api/chat/{code} proxy.

    legacy_wire_format: when True, also emit the old `{text: "..."}` frames in
    addition to the new typed events, so pre-Sprint-A clients still work.
    """
    code = thread["code"]
    company_dict, baseline_context = _build_company_context(code)
    if not company_dict:
        raise HTTPException(404, f"Company {code} not found")

    user_id, tier = _enforce_chat_message_quota(request)
    ip = request.client.host if request.client else None

    history = recent_messages_for_prompt(thread["id"])

    # Persist the user message up-front so the thread stays consistent even if
    # the stream crashes mid-way.
    insert_message(thread_id=thread["id"], role="user", content=user_message, blocks=[])

    record_usage(user_id, "chat_message", resource_id=code,
                 metadata={"ip": ip, "thread_id": thread["id"]})
    try:
        log_delivery(user_id, "chat.message", f"thread:{thread['id']}",
                     {"code": code, "tier": tier})
    except Exception:
        pass  # audit log failures should not kill the stream

    # The new chat agent (chat/agent/) is DeepSeek-native via the OpenAI-compatible
    # API. CHAT_BACKEND is preserved as an env knob but currently has only one route.
    if not DEEPSEEK_API_KEY:
        async def no_key_stream():
            msg = "LLM APIキーが未設定です。DEEPSEEK_API_KEY を設定してください。"
            yield f"data: {json.dumps({'type': 'text', 'text': msg}, ensure_ascii=False)}\n\n"
            if legacy_wire_format:
                yield f"data: {json.dumps({'text': msg}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            insert_message(thread_id=thread["id"], role="assistant",
                           content=msg, blocks=[{"type": "text", "text": msg}])
        return no_key_stream

    async def generate():
        # emit a status frame so the UI can show "思考中…" immediately.
        yield f"data: {json.dumps({'type': 'status', 'text': '思考中…'}, ensure_ascii=False)}\n\n"
        final_state = None

        stream_iter = run_chat_stream(
            api_key=DEEPSEEK_API_KEY,
            code=code,
            company_name=company_dict["name"],
            sector=company_dict.get("sector"),
            baseline_context=baseline_context,
            tier=tier,
            history=history,
            user_message=user_message,
        )
        model_label = CHAT_MODEL

        try:
            async for sse_line, state in stream_iter:
                if sse_line is None:
                    final_state = state
                    continue
                yield sse_line
                if legacy_wire_format and sse_line.startswith("data: "):
                    try:
                        obj = json.loads(sse_line[6:].strip())
                        if obj.get("type") == "text":
                            yield f"data: {json.dumps({'text': obj['text']}, ensure_ascii=False)}\n\n"
                    except Exception:
                        pass
        except Exception as exc:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'text': '生成中にエラーが発生しました'}, ensure_ascii=False)}\n\n"

        # Persist the assistant message.
        if final_state is not None:
            try:
                insert_message(
                    thread_id=thread["id"],
                    role="assistant",
                    content=final_state.text_buffer,
                    blocks=final_state.blocks,
                    token_count=(final_state.total_input_tokens + final_state.total_output_tokens) or None,
                    model=model_label,
                )
                bump_thread(thread["id"])
                # Auto-title on turn ~2: if no title and there are now ≥2 messages.
                if not thread.get("title"):
                    msgs = list_messages(thread["id"], limit=4)
                    if len(msgs) >= 2:
                        first_q = next((m["content"] for m in msgs if m["role"] == "user"), "")
                        title = first_q.strip().split("\n")[0][:32] or f"{code} チャット"
                        rename_thread(thread["id"], title)
            except Exception:
                pass
        yield "data: [DONE]\n\n"

    return generate


@app.post("/api/chat/threads/{thread_id}/messages")
async def chat_thread_send(thread_id: str, body: SendMessageBody, request: Request):
    thread = get_thread(thread_id)
    if not thread:
        raise HTTPException(404, "Thread not found")
    user_id, anon = _resolve_owner(request, None)
    if not assert_thread_owner(thread, user_id=user_id, anon_session=anon):
        raise HTTPException(403, "Forbidden")
    if not (body.message or "").strip():
        raise HTTPException(400, "Empty message")

    gen = await _stream_chat_turn(
        thread=thread, user_message=body.message.strip(), request=request,
    )
    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/chat/{code}")
@limiter.limit("60/hour")
async def chat_legacy(code: str, req: ChatRequest, request: Request, response: Response):
    """Legacy proxy — creates/reuses an anon thread and forwards to the new
    streaming engine. Wire-format: emits BOTH typed events AND legacy `{text}`
    frames so clients predating Sprint A continue to work.
    """
    conn = get_connection()
    company = get_company(conn, code)
    conn.close()
    if not company:
        raise HTTPException(404, f"Company {code} not found")

    user_id, anon = _resolve_owner(request, response, create_anon=True)
    # Reuse the most recent open thread for this owner+code; else create.
    existing = list_threads(code=code, user_id=user_id, anon_session=anon, limit=1)
    if existing:
        thread = existing[0]
    else:
        thread = create_thread(code=code, user_id=user_id, anon_session=anon)

    gen = await _stream_chat_turn(
        thread=thread, user_message=req.message,
        request=request, legacy_wire_format=True,
    )
    return StreamingResponse(gen(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Agent report endpoints (Premium features)
# ---------------------------------------------------------------------------

def _ensure_agent_tables():
    """Create agent_memos and agent_runs tables if they don't exist."""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS agent_memos (
            id              TEXT PRIMARY KEY,
            memo_type       TEXT NOT NULL,
            company_id      TEXT,
            fiscal_period   TEXT,
            content         TEXT NOT NULL,
            parent_memo_id  TEXT,
            agent_id        TEXT NOT NULL,
            created_at      TEXT DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS agent_runs (
            id              TEXT PRIMARY KEY,
            run_type        TEXT NOT NULL,
            company_id      TEXT,
            query           TEXT,
            status          TEXT DEFAULT 'running',
            result          TEXT,
            steps_log       TEXT,
            started_at      TEXT DEFAULT (datetime('now')),
            completed_at    TEXT
        );
    """)
    conn.close()


@app.get("/api/agents/rapid-rating/{code}")
async def get_rapid_rating(code: str, request: Request):
    """Get latest rapid rating for a company. Premium feature."""
    _ensure_agent_tables()
    try:
        from agents.data_layer.memo_store import get_memos_for_company
    except ImportError:
        raise HTTPException(503, "Agent modules are not available in this environment")

    memos = get_memos_for_company(code, memo_type="rapid_rating", limit=1)
    if not memos:
        raise HTTPException(404, "この銘柄のRapid Ratingはまだ生成されていません")

    memo = memos[0]
    return {
        "code": code,
        "memo_id": memo.id,
        "fiscal_period": memo.fiscal_period,
        "generated_at": str(memo.generated_at),
        "content": {
            "executive_summary": memo.content.executive_summary,
            "key_findings": memo.content.key_findings,
            "themes": memo.content.themes,
            "raw_text": memo.content.raw_text,
        },
    }


@app.post("/api/agents/rapid-rating/{code}/generate")
async def generate_rapid_rating(
    code: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Generate a new rapid rating."""
    _ensure_agent_tables()

    # Check company exists
    conn = get_connection()
    company = get_company(conn, code)
    conn.close()
    if not company:
        raise HTTPException(404, "銘柄が見つかりません")

    # Record usage + audit before starting (prevents free retries on agent failures).
    user = get_current_user(request)
    user_id = user["id"] if user else None
    ip = request.client.host if request.client else None
    record_usage(user_id, "rapid_rating", resource_id=code, metadata={"ip": ip})
    log_delivery(user_id, "rapid_rating.generate", f"company:{code}", {"ip": ip})

    # Record the run
    run_id = str(_uuid.uuid4())
    conn = get_connection()
    conn.execute(
        "INSERT INTO agent_runs (id, run_type, company_id, status, agent) VALUES (?, ?, ?, ?, ?)",
        (run_id, "rapid_rating", code, "running", "rapid_rating"),
    )
    conn.commit()
    conn.close()

    # Run in background
    async def _run():
        try:
            from agents.rapid_rating.pipeline import run_rapid_rating

            result, biz_output = await run_rapid_rating(code, return_biz=True)
            conn = get_connection()
            conn.execute(
                "UPDATE agent_runs SET status=?, result=?, completed_at=datetime('now') WHERE id=?",
                (
                    "completed",
                    json.dumps(
                        {
                            "rating": result.rating,
                            "confidence": result.confidence,
                            "explanation": result.rating_explanation,
                            "fiscal_period": result.fiscal_period,
                            "positive_factors": [
                                {"factor": f.factor, "weight": f.weight, "evidence": f.evidence}
                                for f in result.positive_factors
                            ],
                            "negative_factors": [
                                {"factor": f.factor, "weight": f.weight, "evidence": f.evidence}
                                for f in result.negative_factors
                            ],
                            # 6-section Business Analyzer output — feeds 詳細分析 in HTML report
                            "sections": [
                                {"section_type": s.section_type, "title": s.title, "content": s.content}
                                for s in biz_output.sections
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    run_id,
                ),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            conn = get_connection()
            conn.execute(
                "UPDATE agent_runs SET status=?, result=?, completed_at=datetime('now') WHERE id=?",
                ("failed", str(e), run_id),
            )
            conn.commit()
            conn.close()

    background_tasks.add_task(lambda: asyncio.run(_run()))

    return {
        "run_id": run_id,
        "status": "running",
        "message": "Rapid Rating生成を開始しました。数分お待ちください。",
    }


@app.get("/api/agents/rapid-rating/{code}/status/{run_id}")
async def get_rapid_rating_status(code: str, run_id: str):
    """Check generation status for a rapid rating run."""
    _ensure_agent_tables()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM agent_runs WHERE id=? AND company_id=?", (run_id, code)
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "実行記録が見つかりません")
    d = dict(row)
    result = json.loads(d["result"]) if d.get("result") and d["status"] == "completed" else None
    return {
        "run_id": run_id,
        "status": d["status"],
        "result": result,
        "started_at": d["started_at"],
        "completed_at": d.get("completed_at"),
    }


# ---------------------------------------------------------------------------
# Deep Research — generate + status + HTML
# ---------------------------------------------------------------------------

@app.post("/api/agents/deep-research/{code}/generate")
async def generate_deep_research(
    code: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Trigger deep research."""
    _ensure_agent_tables()

    conn = get_connection()
    company = get_company(conn, code)
    conn.close()
    if not company:
        raise HTTPException(404, "銘柄が見つかりません")

    # Default query based on company
    query_text = f"{company['name']}の事業環境と成長性の総合評価"

    run_id = str(_uuid.uuid4())
    conn = get_connection()
    conn.execute(
        "INSERT INTO agent_runs (id, run_type, company_id, query, status, agent) VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, "deep_research", code, query_text, "running", "deep_research"),
    )
    conn.commit()
    conn.close()

    async def _run():
        try:
            from agents.research.macro_agent import run as run_research
            from agents.report.planner import plan_report
            from agents.report.writer import write_section
            from agents.report.editor import edit_report
            from agents.report.renderer import ReportRenderer
            from agents.research.memo_generator import generate_memo, save_research_memo
            from agents.shared.types import ResearchQuery
            from agents.shared.llm_client import LLMClient
            from agents.data_layer.tools import Tools
            from agents.data_layer import memo_store

            query = ResearchQuery(query_text=query_text, target_companies=[code])
            tools = Tools()
            llm = LLMClient()

            findings = await run_research(query, tools, memo_store, llm)
            if findings:
                memo = generate_memo(code, "", findings, query_text)
                save_research_memo(memo)

            plan = await plan_report(query, findings, llm)
            # Write all sections in PARALLEL — they're independent and each
            # spawns its own `claude -p` subprocess. Before: 5 × 30s serial = 150s.
            # After: ~30s total (limited by the longest section).
            sections = await asyncio.gather(
                *[write_section(p, findings, llm) for p in plan]
            )
            report = await edit_report(list(sections), query, llm)

            # Render with data tables
            renderer = ReportRenderer()
            rendered = renderer.render_report(report, code=code, mode="markdown")

            # Save to agent_runs
            result_data = {
                "title": report.title,
                "executive_summary": report.executive_summary,
                "sections": [{"title": s.title, "content": s.content, "section_type": s.section_type} for s in report.sections],
                "rendered_text": rendered,
            }
            conn = get_connection()
            conn.execute(
                "UPDATE agent_runs SET status=?, result=?, completed_at=datetime('now') WHERE id=?",
                ("completed", json.dumps(result_data, ensure_ascii=False), run_id),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            conn = get_connection()
            conn.execute(
                "UPDATE agent_runs SET status=?, result=?, completed_at=datetime('now') WHERE id=?",
                ("failed", str(e), run_id),
            )
            conn.commit()
            conn.close()

    background_tasks.add_task(lambda: asyncio.run(_run()))

    return {"run_id": run_id, "status": "running", "message": "Deep Research生成を開始しました。5〜8分お待ちください。"}


@app.get("/api/agents/deep-research/{code}/status/{run_id}")
async def get_deep_research_status(code: str, run_id: str):
    """Check deep research generation status."""
    _ensure_agent_tables()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM agent_runs WHERE id=? AND company_id=?", (run_id, code)
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "実行記録が見つかりません")
    d = dict(row)
    # For deep research, result is a large JSON — only return title on completion
    result = None
    if d.get("result") and d["status"] == "completed":
        try:
            full = json.loads(d["result"])
            result = {"title": full.get("title", ""), "sections": len(full.get("sections", []))}
        except Exception:
            result = {"title": "完了"}
    return {
        "run_id": run_id,
        "status": d["status"],
        "result": result,
        "started_at": d["started_at"],
        "completed_at": d.get("completed_at"),
    }


@app.get("/api/agents/deep-research/{code}/exists")
async def deep_research_exists(code: str):
    """Lightweight existence check — returns whether a completed Deep Research
    report exists for this company. Used by the frontend to toggle the
    ¥980で生成 / 閲覧 button states. Avoids a HEAD request to the /html
    endpoint (FastAPI GET routes don't auto-handle HEAD, so that path returns 404
    even when a completed report exists)."""
    _ensure_agent_tables()
    conn = get_connection()
    row = conn.execute(
        """SELECT result, completed_at FROM agent_runs
           WHERE company_id=? AND run_type='deep_research' AND status='completed'
           ORDER BY completed_at DESC LIMIT 1""",
        (code,),
    ).fetchone()
    conn.close()
    if not row:
        return {"exists": False}
    title = ""
    try:
        r = json.loads(row["result"] or "{}")
        if isinstance(r, dict):
            title = r.get("title", "") or ""
    except (ValueError, TypeError):
        pass
    return {"exists": True, "title": title, "completed_at": row["completed_at"]}


@app.get("/api/agents/deep-research/{code}/html")
async def get_deep_research_html(code: str, request: Request):
    """Serve deep research HTML report. Uses latest completed run."""
    from fastapi.responses import HTMLResponse
    _ensure_agent_tables()

    conn = get_connection()
    row = conn.execute(
        """SELECT * FROM agent_runs WHERE company_id=? AND run_type='deep_research' AND status='completed'
           ORDER BY completed_at DESC LIMIT 1""",
        (code,),
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(404, "Deep Researchレポートがまだ生成されていません")

    try:
        result = json.loads(dict(row)["result"])
    except Exception:
        raise HTTPException(500, "レポートデータの読み込みに失敗しました")

    try:
        from agents.html_report import generate_deep_research_html
        from agents.report.renderer import ReportRenderer
        from agents.data_layer.tools import Tools
    except ImportError:
        raise HTTPException(503, "Agent modules not available")

    renderer = ReportRenderer()
    km = renderer.render("{{KEY_METRICS}}", code, "markdown")
    stock_text = renderer.render(f"{{{{STOCK_CHART:{code}:6M}}}}", code, "markdown")
    pl = renderer.render(f"{{{{PL_TABLE:{code}:4}}}}", code, "markdown")

    data = {
        "title": result.get("title", "Deep Research Report"),
        "query": dict(row).get("query", ""),
        "executive_summary": result.get("executive_summary", ""),
        "generated_at": dict(row).get("completed_at", ""),
        "sections": result.get("sections", []),
        "rendered_text": result.get("rendered_text", ""),
        "stock_summary": stock_text,
        "key_metrics_table": km,
        "pl_table": pl,
    }

    output_path = f"/tmp/agent_deep_research_{code}.html"
    generate_deep_research_html(data, output_path)

    from pathlib import Path
    html_content = Path(output_path).read_text(encoding="utf-8")
    return HTMLResponse(content=html_content)


@app.get("/api/agents/runs/{code}/active")
async def get_active_runs(code: str):
    """Return any currently running agent jobs for this company."""
    _ensure_agent_tables()
    conn = get_connection()
    rows = conn.execute(
        "SELECT id, run_type FROM agent_runs WHERE company_id=? AND status='running'",
        (code,),
    ).fetchall()
    conn.close()
    return [{"run_id": r["id"], "run_type": r["run_type"]} for r in rows]


@app.get("/api/agents/report/{code}")
async def get_agent_report(code: str, request: Request):
    """Get full agent report with rendered data tables. Premium feature."""
    _ensure_agent_tables()

    try:
        from agents.data_layer.memo_store import get_memos_for_company
        from agents.report.renderer import ReportRenderer
        from agents.data_layer.tools import Tools
    except ImportError:
        raise HTTPException(503, "Agent modules are not available in this environment")

    # Get latest rapid rating memo
    memos = get_memos_for_company(code, memo_type="rapid_rating", limit=1)

    # Get renderer data (always available — no LLM needed)
    try:
        renderer = ReportRenderer()
        key_metrics = renderer.render("{{KEY_METRICS}}", code, "markdown")
        pl_table = renderer.render(f"{{{{PL_TABLE:{code}:4}}}}", code, "markdown")
        stock_summary = renderer.render(f"{{{{STOCK_CHART:{code}:6M}}}}", code, "markdown")
        disclosure_table = renderer.render(f"{{{{DISCLOSURE_TABLE:{code}:5}}}}", code, "markdown")
        news_table = renderer.render(f"{{{{NEWS_TABLE:{code}:5}}}}", code, "markdown")
    except Exception:
        key_metrics = pl_table = stock_summary = disclosure_table = news_table = ""

    # Get stock prices for chart
    tools = Tools()
    prices = tools.get_prices(code, 132)
    closes = [p["close"] for p in prices if p.get("close")]

    # Get company info
    company = tools.get_company(code)

    result = {
        "code": code,
        "company_name": company["name"] if company else code,
        "has_rapid_rating": len(memos) > 0,
        "rapid_rating": None,
        "key_metrics": key_metrics,
        "pl_table": pl_table,
        "stock_summary": stock_summary,
        "disclosure_table": disclosure_table,
        "news_table": news_table,
        "stock_closes": closes,
    }

    if memos:
        memo = memos[0]
        result["rapid_rating"] = {
            "fiscal_period": memo.fiscal_period,
            "generated_at": str(memo.generated_at),
            "executive_summary": memo.content.executive_summary,
            "key_findings": memo.content.key_findings,
            "themes": memo.content.themes,
        }

    return result


# ---------------------------------------------------------------------------
# Agent HTML Report — full-page rendered report (opens in new tab)
# ---------------------------------------------------------------------------

@app.get("/api/agents/report/{code}/html")
async def get_agent_report_html(code: str, request: Request):
    """Serve a self-contained HTML report page for a company."""
    from fastapi.responses import HTMLResponse

    try:
        from agents.data_layer.memo_store import get_memos_for_company
        from agents.report.renderer import ReportRenderer
        from agents.data_layer.tools import Tools
    except ImportError:
        raise HTTPException(503, "Agent modules not available")

    _ensure_agent_tables()
    memos = get_memos_for_company(code, memo_type="rapid_rating", limit=1)

    tools = Tools()
    company = tools.get_company(code)
    company_name = company["name"] if company else code

    renderer = ReportRenderer()
    km = renderer.render("{{KEY_METRICS}}", code, "markdown")
    pl = renderer.render(f"{{{{PL_TABLE:{code}:4}}}}", code, "markdown")
    stock_text = renderer.render(f"{{{{STOCK_CHART:{code}:6M}}}}", code, "markdown")
    disc = renderer.render(f"{{{{DISCLOSURE_TABLE:{code}:5}}}}", code, "markdown")
    news = renderer.render(f"{{{{NEWS_TABLE:{code}:5}}}}", code, "markdown")

    # Stock chart SVG
    prices = tools.get_prices(code, 132)
    closes = [p["close"] for p in prices if p.get("close")]

    from agents.html_report import generate_rapid_rating_html
    import io, json as _json
    from datetime import datetime as _dt

    data = {
        "company_name": company_name,
        "company_ticker": code,
        "fiscal_period": "",
        "generated_at": _dt.now().strftime("%Y-%m-%d %H:%M"),
        "rating": "N/A",
        "confidence": 0,
        "rating_explanation": "",
        "metrics": {},
        "flags": [],
        "sections": [],
        "positive_factors": [],
        "negative_factors": [],
        "raw_financial": {},
        "key_metrics_table": km,
        "pl_table": pl,
        "stock_summary": stock_text,
        "disclosure_table": disc,
        "news_table": news,
        "profit_trend": [],
    }

    # Overlay rapid rating data — PREFER agent_runs (has structured factors + weights)
    # Fall back to memo only if no agent_runs record exists
    conn_ar = get_connection()
    ar_row = conn_ar.execute(
        """SELECT result FROM agent_runs
           WHERE company_id = ? AND run_type = 'rapid_rating' AND status = 'completed'
             AND result IS NOT NULL
           ORDER BY completed_at DESC LIMIT 1""",
        (code,),
    ).fetchone()
    conn_ar.close()

    overlay_applied = False
    if ar_row and ar_row["result"]:
        try:
            ar = _json.loads(ar_row["result"])
            if isinstance(ar, dict) and "rating" in ar:
                data["rating"] = ar.get("rating", "N/A")
                data["confidence"] = float(ar.get("confidence") or 0)
                data["rating_explanation"] = ar.get("explanation", "")
                data["fiscal_period"] = ar.get("fiscal_period", "") or data["fiscal_period"]
                # Use the authoritative structured factors — no keyword guessing
                data["positive_factors"] = [
                    {"factor": f.get("factor", ""),
                     "weight": float(f.get("weight") or 0),
                     "evidence": f.get("evidence", "")}
                    for f in (ar.get("positive_factors") or [])
                ]
                data["negative_factors"] = [
                    {"factor": f.get("factor", ""),
                     "weight": float(f.get("weight") or 0),
                     "evidence": f.get("evidence", "")}
                    for f in (ar.get("negative_factors") or [])
                ]
                # 6-section Business Analyzer output (may be missing on old runs)
                data["sections"] = [
                    {"section_type": s.get("section_type", ""),
                     "title": s.get("title", ""),
                     "content": s.get("content", "")}
                    for s in (ar.get("sections") or [])
                ]
                overlay_applied = True
        except (ValueError, TypeError):
            pass

    if not overlay_applied and memos:
        # Legacy fallback — memo has no per-factor polarity or weight.
        # Show only rating + summary; leave factor lists empty rather than fabricating.
        memo = memos[0]
        summary = memo.content.executive_summary
        import re as _re
        rating_pattern = r"Rating:\s*(POSITIVE|SLIGHTLY_POSITIVE|MIXED|SLIGHTLY_NEGATIVE|NEGATIVE)"
        rating_match = _re.search(rating_pattern, summary)
        data["rating"] = rating_match.group(1) if rating_match else "N/A"
        data["fiscal_period"] = memo.fiscal_period or ""
        data["rating_explanation"] = _re.sub(rf"^{rating_pattern}\.?\s*", "", summary)
        # positive_factors / negative_factors / confidence remain at defaults

    # Get financial data for metrics
    try:
        from agents.financial.metrics import calc_yoy
        fin = tools.get_latest_financials(code)
        data["fiscal_period"] = data["fiscal_period"] or fin.current_period.fiscal_period
        data["raw_financial"] = {
            "revenue": str(fin.current_period.revenue),
            "operating_profit": str(fin.current_period.operating_profit),
            "net_income": str(fin.current_period.net_income),
            "eps": str(fin.current_period.eps),
        }
        if fin.same_quarter_last_year:
            prior = fin.same_quarter_last_year
            for key, name, cur, prev in [
                ("revenue_yoy", "売上高 前年比", float(fin.current_period.revenue), float(prior.revenue)),
                ("net_income_yoy", "純利益 前年比", float(fin.current_period.net_income), float(prior.net_income)),
            ]:
                yoy = calc_yoy(cur, prev)
                if yoy is not None:
                    data["metrics"][key] = {"name": name, "value": round(yoy, 1), "unit": "percent"}

        # Build enriched multi-period history — combines financial_data (決算短信) with
        # EDINET 有報 annual series when the kessan history is sparse. This is the same
        # technique used on the company-page route.
        history = tools.get_financial_history(code, 5)
        fin_history = []
        for h in reversed(history):  # oldest first
            d = h["data"] if isinstance(h, dict) else {}
            pl = d.get("pl", {}) or {}
            mul = _unit_multiplier(d.get("unit"))

            def _pl_cur(key):
                obj = pl.get(key)
                return _scale((obj or {}).get("current"), mul) if isinstance(obj, dict) else None

            fin_history.append({
                "period": f"{d.get('fiscal_year','')} {d.get('fiscal_period','')}".strip(),
                "revenue": _pl_cur("revenue"),
                "operating_profit": _pl_cur("operating_profit"),
                "ordinary_profit": _pl_cur("ordinary_profit"),
                "pretax_profit": _pl_cur("pretax_profit"),
                "net_income": _pl_cur("net_income"),
            })

        # Fall back to EDINET 有報 Summary series when kessan history is thin
        if len(fin_history) < 3:
            conn_ed = get_connection()
            ed_row = conn_ed.execute(
                """SELECT metadata, title FROM documents
                   WHERE company_id=? AND doc_type IN ('yuho','quarterly_report') AND metadata IS NOT NULL
                   ORDER BY filing_date DESC LIMIT 1""",
                (code,),
            ).fetchone()
            conn_ed.close()
            if ed_row and ed_row["metadata"]:
                try:
                    em = _json.loads(ed_row["metadata"])

                    def _period_order(p):
                        if "Prior4" in p: return 0
                        if "Prior3" in p: return 1
                        if "Prior2" in p: return 2
                        if "Prior1" in p: return 3
                        if "Current" in p: return 4
                        return -1

                    def _lookup(items):
                        cons, non = {}, {}
                        for it in (items or []):
                            o = _period_order(it.get("period", ""))
                            if o < 0 or o > 4: continue
                            target = non if "NonConsolidated" in it.get("period", "") else cons
                            if o not in target: target[o] = it.get("value")
                        merged = dict(non); merged.update(cons)
                        return merged

                    rev_lk = _lookup(em.get("revenue_history"))
                    op_lk  = _lookup(em.get("operating_profit"))
                    ord_lk = _lookup(em.get("ordinary_profit"))
                    pt_lk  = _lookup(em.get("pretax_profit"))
                    ni_lk  = _lookup(em.get("profit_history"))

                    # Derive fiscal-year labels from title (e.g. "(2024/04/01－2025/03/31)")
                    import re as _re_srv
                    labels = {0: "4年前", 1: "3年前", 2: "2年前", 3: "前年", 4: "当期"}
                    m = _re_srv.search(r"[－\-~〜](\d{4})/(\d{2})/\d{2}", ed_row["title"] or "")
                    if m:
                        cy, cm = int(m.group(1)), int(m.group(2))
                        labels = {i: f"{(cy-(4-i))%100:02d}/{cm}" for i in range(5)}

                    edinet_hist = []
                    for i in range(5):
                        if rev_lk.get(i) is None and ni_lk.get(i) is None: continue
                        edinet_hist.append({
                            "period": labels.get(i, f"P{i}"),
                            "revenue": rev_lk.get(i),
                            "operating_profit": op_lk.get(i),
                            "ordinary_profit": ord_lk.get(i),
                            "pretax_profit": pt_lk.get(i),
                            "net_income": ni_lk.get(i),
                        })
                    if len(edinet_hist) > len(fin_history):
                        fin_history = edinet_hist
                except (ValueError, TypeError, KeyError):
                    pass

        # Profit trend — 3-tier (営業 / 経常 or 税引前 / 最終) × up to 5 periods
        # Upgraded from single-metric bar to full P&L tier visualization
        data["profit_trend"] = [
            {
                "period": p["period"],
                "op": p.get("operating_profit"),
                "ordinary": p.get("ordinary_profit"),
                "pretax": p.get("pretax_profit"),
                "net": p.get("net_income"),
            }
            for p in fin_history
        ]

        # Rebuild PL markdown table with multi-period data when renderer fell short.
        # Renderer reads financial_data directly; if that's thin, this replaces its output.
        if len(fin_history) >= 2 and not data.get("pl_table_fallback"):
            def _fmt_yen(v, unit=1_000_000):
                if v is None: return "N/A"
                v = float(v)
                abs_v = abs(v)
                sign = "-" if v < 0 else ""
                if abs_v * unit >= 1e12: return f"{sign}{abs_v*unit/1e12:.2f}兆"
                if abs_v * unit >= 1e8:  return f"{sign}{round(abs_v*unit/1e8):,.0f}億"
                return f"{sign}{round(abs_v):,}百万"
            def _pct(cur, prev):
                if cur is None or prev is None or prev == 0: return "N/A"
                p = (float(cur)-float(prev))/abs(float(prev))*100
                sign = "+" if p > 0 else ""
                return f"{sign}{p:.1f}%"
            hist = fin_history
            periods = [p["period"] for p in hist]
            rows = []
            for label, key in [("売上高","revenue"), ("営業利益","operating_profit"),
                               ("経常利益","ordinary_profit"), ("純利益","net_income")]:
                vals = [p.get(key) for p in hist]
                if not any(v is not None for v in vals): continue
                cells = [_fmt_yen(v) for v in vals]
                cells.append(_pct(vals[-1], vals[-2]))
                rows.append(f"| {label} | " + " | ".join(cells) + " |")
            if rows:
                header = "| 項目 | " + " | ".join(periods) + " | YoY |"
                sep = "| :--- | " + " | ".join(["---:"] * len(periods)) + " | ---: |"
                data["pl_table"] = "\n".join([header, sep] + rows)
                data["pl_table_fallback"] = True
    except Exception:
        pass

    # Generate HTML using html_report module
    output_path = f"/tmp/agent_report_{code}.html"
    generate_rapid_rating_html(data, output_path)

    html_content = Path(output_path).read_text(encoding="utf-8")
    return HTMLResponse(content=html_content)


# ---------------------------------------------------------------------------
# Serve frontend (production)
# ---------------------------------------------------------------------------
frontend_dist = BASE_DIR / "web" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
