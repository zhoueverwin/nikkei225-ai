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
    get_financial_data, get_stock_prices, seed_companies,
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
    return JSONResponse(status_code=429, content={"error": "Rate limit exceeded. Try again later."})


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
    # Lightweight — return cached or mock for now
    return [
        {"name": "日経225", "value": "38,450", "change": "+0.8%", "positive": True},
        {"name": "TOPIX", "value": "2,680", "change": "+0.5%", "positive": True},
        {"name": "USD/JPY", "value": "149.23", "change": "-0.3%", "positive": False},
    ]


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
           LEFT JOIN reports r ON r.document_id = d.id AND r.tier = 'free'
           WHERE d.doc_type = 'kessan_tanshin'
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

        results.append({
            "code": r["company_id"],
            "name": r["company_name"],
            "sector": r["sector"],
            "title": r["title"],
            "filingDate": r["filing_date"],
            "fiscalYear": r["fiscal_year"],
            "fiscalPeriod": r["fiscal_period"],
            "signal": r["signal"] or "neutral",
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

    # Get stock prices
    prices = get_stock_prices(conn, code, days=60)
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

    return {
        "code": code,
        "name": company["name"],
        "sector": company["sector"],
        "report": report_data,
        "financials": fd_row["data"] if fd_row else None,
        "prices": prices,
    }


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


@app.post("/api/chat/{code}")
@limiter.limit("20/hour")
async def chat(code: str, req: ChatRequest, request: Request):
    conn = get_connection()
    company = get_company(conn, code)
    if not company:
        conn.close()
        raise HTTPException(404, f"Company {code} not found")
    conn.close()

    # If no API key, use mock streaming responses
    if not ANTHROPIC_API_KEY:
        response_text = _smart_chat_response(code, req.message)

        async def mock_stream():
            # Stream character by character for realistic feel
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

    # Build messages
    messages = []
    for h in req.history[-10:]:  # Last 10 turns max
        messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": req.message})

    # Stream from Claude
    client = Anthropic(api_key=ANTHROPIC_API_KEY)

    async def generate():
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
