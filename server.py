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
from datetime import datetime
from pathlib import Path

import anthropic
from anthropic import Anthropic
from fastapi import FastAPI, HTTPException, Request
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
_cors_origins = _os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []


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
@app.get("/api/market")
async def market_overview():
    return {
        "indices": [
            {"name": "日経225", "value": "38,450", "change": "+0.8%", "positive": True},
            {"name": "TOPIX", "value": "2,680", "change": "+0.5%", "positive": True},
            {"name": "USD/JPY", "value": "149.23", "change": "-0.3%", "positive": False},
        ],
        "updated_at": datetime.now().strftime("%H:%M JST"),
        "stale": False,
    }


# ---------------------------------------------------------------------------
# /api/earnings — today's filings
# ---------------------------------------------------------------------------
@app.get("/api/earnings")
async def earnings_feed(date: str = None):
    conn = get_connection()
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")

    rows = conn.execute(
        """SELECT d.*, c.name as company_name, c.sector,
                  r.signal, r.report_data
           FROM documents d
           JOIN companies c ON d.company_id = c.id
           LEFT JOIN reports r ON r.company_id = d.company_id AND r.tier = 'free'
           WHERE d.doc_type = 'kessan_tanshin'
             AND d.source != 'seed-hist'
             AND d.id = (
               SELECT d2.id FROM documents d2
               WHERE d2.company_id = d.company_id
                 AND d2.doc_type = 'kessan_tanshin'
                 AND d2.source != 'seed-hist'
               ORDER BY d2.filing_date DESC
               LIMIT 1
             )
           GROUP BY d.company_id
           ORDER BY d.filing_date DESC
           LIMIT 50""",
    ).fetchall()
    conn.close()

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
        fc = d.get("forecasts", {})

        def safe_get(obj, *keys):
            for k in keys:
                if not obj or not isinstance(obj, dict):
                    return None
                obj = obj.get(k)
            return obj

        rev = safe_get(pl, "revenue", "current")
        op = safe_get(pl, "operating_profit", "current")
        ni = safe_get(pl, "net_income", "current")
        op_margin = round(op / rev * 100, 1) if (rev and op and rev > 0) else None
        ni_margin = round(ni / rev * 100, 1) if (rev and ni and rev > 0) else None

        fin_history.append({
            "period": f"{d.get('fiscal_year', '')} {d.get('fiscal_period', '')}".strip(),
            "revenue": rev,
            "operatingProfit": op,
            "pretaxProfit": safe_get(pl, "pretax_profit", "current"),
            "netIncome": ni,
            "opMargin": op_margin,
            "niMargin": ni_margin,
            "eps": safe_get(ps, "eps", "current"),
            "bps": safe_get(ps, "bps", "current"),
            "dps": safe_get(ps, "dps_forecast_annual", "current") or safe_get(ps, "dps_annual", "current"),
            "totalAssets": safe_get(bs, "total_assets", "current"),
            "equity": safe_get(bs, "equity", "current"),
            "equityRatio": safe_get(bs, "equity_ratio", "current"),
        })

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
    if edinet_row and edinet_row["metadata"]:
        try:
            meta = json.loads(edinet_row["metadata"])
            edinet_data = {
                "title": edinet_row["title"],
                "filingDate": edinet_row["filing_date"],
                "description": meta.get("description", ""),
                "risks": meta.get("risks", ""),
                "revenueHistory": sorted(meta.get("revenue_history", []), key=lambda x: x.get("period", "")),
                "profitHistory": sorted(meta.get("profit_history", []), key=lambda x: x.get("period", "")),
                "employees": meta.get("employees"),
            }
        except (json.JSONDecodeError, TypeError):
            pass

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
# /api/watchlist — user watchlist (IP-based for v1)
# ---------------------------------------------------------------------------
class WatchlistAdd(BaseModel):
    code: str

@app.get("/api/watchlist")
async def get_watchlist(request: Request):
    ip = get_remote_address(request)
    conn = get_connection()
    rows = conn.execute(
        """SELECT w.company_id, c.name, c.sector,
                  r.signal, r.report_data
           FROM watchlist w
           JOIN companies c ON w.company_id = c.id
           LEFT JOIN reports r ON r.company_id = c.id AND r.tier = 'free'
           WHERE w.user_ip = ?
           ORDER BY w.created_at DESC""",
        (ip,),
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
async def add_to_watchlist(req: WatchlistAdd, request: Request):
    ip = get_remote_address(request)
    conn = get_connection()
    # Free tier: max 5
    count = conn.execute("SELECT COUNT(*) as c FROM watchlist WHERE user_ip = ?", (ip,)).fetchone()["c"]
    if count >= 5:
        conn.close()
        return JSONResponse(status_code=400, content={"error": "ウォッチリストは最大5銘柄です（無料プラン）", "code": "watchlist_limit"})
    try:
        conn.execute("INSERT INTO watchlist (id, user_ip, company_id) VALUES (?, ?, ?)",
                     (str(__import__('uuid').uuid4()), ip, req.code))
        conn.commit()
    except Exception:
        pass  # duplicate, ignore
    conn.close()
    return {"ok": True}

@app.delete("/api/watchlist/{code}")
async def remove_from_watchlist(code: str, request: Request):
    ip = get_remote_address(request)
    conn = get_connection()
    conn.execute("DELETE FROM watchlist WHERE user_ip = ? AND company_id = ?", (ip, code))
    conn.commit()
    conn.close()
    return {"ok": True}


# ---------------------------------------------------------------------------
# /api/calendar — earnings calendar
# ---------------------------------------------------------------------------
@app.get("/api/calendar")
async def earnings_calendar(month: str = None):
    conn = get_connection()
    if month is None:
        month = datetime.now().strftime("%Y-%m")
    rows = conn.execute(
        """SELECT ec.*, c.name, c.sector
           FROM earnings_calendar ec
           JOIN companies c ON ec.company_id = c.id
           WHERE ec.expected_date LIKE ?
           ORDER BY ec.expected_date ASC""",
        (f"{month}%",),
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
    rows = conn.execute(
        """SELECT c.id, c.name, c.sector,
                  r.signal, r.report_data,
                  d.filing_date
           FROM companies c
           LEFT JOIN documents d ON d.company_id = c.id AND d.doc_type = 'kessan_tanshin'
           LEFT JOIN reports r ON r.company_id = c.id AND r.tier = 'free'
           WHERE c.is_nikkei225 = 1
           GROUP BY c.id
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
    """Returns {used: int, limit: int, remaining: int, allowed: bool}."""
    conn = get_connection()
    used = conn.execute(
        """SELECT COUNT(*) as c FROM ai_summary_usage
           WHERE user_ip = ? AND used_at > datetime('now', '-1 day')""",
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

        # Record usage
        conn = get_connection()
        conn.execute(
            "INSERT INTO ai_summary_usage (id, user_ip, disclosure_id) VALUES (?, ?, ?)",
            (str(_uuid.uuid4()), ip, disclosure_id),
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
    ip = get_remote_address(request)
    conn = get_connection()

    where = []
    params = []
    if type:
        where.append("p.report_type = ?")
        params.append(type)
    if sector:
        where.append("p.sector = ?")
        params.append(sector)
    where_sql = "WHERE " + " AND ".join(where) if where else ""

    rows = conn.execute(
        f"""SELECT p.*, c.name as company_name, c.sector as company_sector,
                   pp.id as purchase_id
            FROM premium_reports p
            LEFT JOIN companies c ON p.company_id = c.id
            LEFT JOIN premium_purchases pp ON pp.report_id = p.id AND pp.user_ip = ?
            {where_sql}
            ORDER BY p.published_at DESC""",
        (ip, *params),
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
    """Get full report content if user has unlocked it."""
    ip = get_remote_address(request)
    conn = get_connection()

    row = conn.execute(
        """SELECT p.*, c.name as company_name, c.sector as company_sector,
                  pp.id as purchase_id, pp.paid_at
           FROM premium_reports p
           LEFT JOIN companies c ON p.company_id = c.id
           LEFT JOIN premium_purchases pp ON pp.report_id = p.id AND pp.user_ip = ?
           WHERE p.id = ?""",
        (ip, report_id),
    ).fetchone()
    conn.close()

    if not row:
        raise HTTPException(404, "Report not found")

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
        "unlocked": row["purchase_id"] is not None,
    }
    if row["purchase_id"]:
        base["content"] = row["content"]
        base["paidAt"] = row["paid_at"]
    return base


@app.post("/api/premium/{report_id}/unlock")
async def unlock_premium_report(report_id: str, request: Request):
    """Mock unlock (no real payment yet). In production, this would verify Stripe/payment."""
    ip = get_remote_address(request)
    conn = get_connection()

    report = conn.execute("SELECT id, price_jpy FROM premium_reports WHERE id = ?", (report_id,)).fetchone()
    if not report:
        conn.close()
        raise HTTPException(404, "Report not found")

    try:
        conn.execute(
            """INSERT INTO premium_purchases (id, user_ip, report_id, paid_jpy)
               VALUES (?, ?, ?, ?)""",
            (str(_uuid.uuid4()), ip, report_id, report["price_jpy"]),
        )
        conn.commit()
    except Exception:
        pass  # already purchased

    conn.close()
    return {"unlocked": True, "report_id": report_id}


@app.post("/api/premium/admin/upload")
async def upload_premium_report(req: PremiumReportCreate, request: Request):
    """Upload a new premium report. In production, gate this with admin auth.
    For now, only allow from localhost."""
    ip = get_remote_address(request)
    if ip not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "Admin only")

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

    if report_row and report_row["report_data"]:
        rd = json.loads(report_row["report_data"])
        if rd.get("summary"):
            parts.append(f"AI分析サマリー: {rd['summary']}")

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


@app.post("/api/chat/{code}")
@limiter.limit("20/hour")
async def chat(code: str, req: ChatRequest, request: Request):
    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        raise HTTPException(404, f"Company {code} not found")
    conn.close()

    # If no API key, try claude CLI first, then fall back to smart_chat
    if not ANTHROPIC_API_KEY:
        import shutil
        use_cli = shutil.which("claude") is not None

        if use_cli:
            # Run claude CLI in background thread to not block event loop
            loop = asyncio.get_event_loop()
            response_text = await loop.run_in_executor(
                None, _claude_cli_response, code, req.message, req.history
            )
        else:
            response_text = _smart_chat_response(code, req.message)

        async def mock_stream():
            chunk = ""
            for char in response_text:
                chunk += char
                if char in ("。", "\n", "、", "）", "）") or len(chunk) > 15:
                    await asyncio.sleep(0.02)
                    yield f"data: {json.dumps({'text': chunk})}\n\n"
                    chunk = ""
            if chunk:
                yield f"data: {json.dumps({'text': chunk})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(mock_stream(), media_type="text/event-stream")

    # Real Claude API path
    company_dict, context = _build_company_context(code)
    if not company_dict:
        raise HTTPException(404, f"Company {code} not found")

    system_prompt = f"""あなたは日本株のAIアナリストです。以下の企業の財務データを基に、ユーザーの質問に答えてください。

ルール:
- 日本語で回答してください
- 数字は必ずデータに基づいてください。推測しないでください。
- 割安、買い時、有望、推奨、売り時 などの投資判断を示す言葉は使わないでください
- データの出典を明記してください（決算短信、株価データ等）
- 丁寧語で回答してください

【企業データ】
{context}"""

    # Build messages with sliding window context management
    # Budget: ~3500 tokens for history (system context takes ~3500 tokens)
    # Heuristic: ~3.5 chars per token for Japanese text
    HISTORY_TOKEN_BUDGET = 3500
    messages = []
    token_count = len(req.message) / 3.5
    context_truncated = False
    for h in reversed(req.history):
        msg_tokens = len(h["content"]) / 3.5
        if token_count + msg_tokens > HISTORY_TOKEN_BUDGET:
            context_truncated = True
            break
        messages.insert(0, {"role": h["role"], "content": h["content"]})
        token_count += msg_tokens
    messages.append({"role": "user", "content": req.message})

    # Stream from Claude
    client = Anthropic(api_key=ANTHROPIC_API_KEY)

    async def generate():
        if context_truncated:
            yield f"data: {json.dumps({'type': 'context_note', 'text': '古いメッセージはコンテキストから外れました'})}\n\n"
        try:
            with client.messages.stream(
                model="claude-sonnet-4-20250514",
                max_tokens=2000,
                system=system_prompt,
                messages=messages,
            ) as stream:
                for text in stream.text_stream:
                    yield f"data: {json.dumps({'text': text})}\n\n"
        except anthropic.APITimeoutError:
            yield f"data: {json.dumps({'text': '\n\n⚠ APIがタイムアウトしました。もう一度お試しください。'})}\n\n"
        except anthropic.RateLimitError:
            yield f"data: {json.dumps({'text': '\n\n⚠ APIのレート制限に達しました。しばらくお待ちください。'})}\n\n"
        except anthropic.APIError:
            yield f"data: {json.dumps({'text': '\n\n⚠ AI分析サービスに一時的な問題が発生しています。'})}\n\n"
        except Exception:
            yield f"data: {json.dumps({'text': '\n\n⚠ エラーが発生しました。もう一度お試しください。'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Serve frontend (production)
# ---------------------------------------------------------------------------
frontend_dist = BASE_DIR / "web" / "dist"
if frontend_dist.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
