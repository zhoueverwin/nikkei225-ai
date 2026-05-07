"""Stock price OHLCV history."""
from __future__ import annotations

import asyncio

from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result
from pipeline.db import get_connection, get_stock_prices


_PERIOD_DAYS = {"1m": 22, "3m": 66, "6m": 130, "1y": 252, "5y": 1260}


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "period": {
            "type": "string",
            "enum": ["1m", "3m", "6m", "1y", "5y"],
            "default": "3m",
        },
    },
}

DESCRIPTION = (
    "株価OHLCV履歴（1m/3m/6m/1y/5y）を返します。値動き、高値安値、テクニカルな"
    "質問に使用してください。直近の終値、高値、安値、変動率を含みます。"
)
COMPACT_DESCRIPTION = "株価OHLCV履歴（値動き・高値安値・変動率）"


def _execute_sync(code: str, company_name: str, period: str) -> ToolResult:
    days = _PERIOD_DAYS.get(period, 66)
    conn = get_connection()
    try:
        prices = get_stock_prices(conn, code, days=days)
    finally:
        conn.close()

    if not prices:
        return empty_result(f"{company_name}（{code}）の株価履歴が取得できませんでした。")

    first, last = prices[0], prices[-1]
    closes = [p["close"] for p in prices if p.get("close") is not None]
    hi = max(closes) if closes else None
    lo = min(closes) if closes else None
    change_pct = ((last["close"] - first["close"]) / first["close"] * 100) if first["close"] else None

    summary = (
        f"【{company_name}（{code}）株価 {period}】\n"
        f"期初 {first['date']} {first['close']:,.0f}円 → 直近 {last['date']} {last['close']:,.0f}円 "
        f"({change_pct:+.1f}%)\n"
        f"高値 {hi:,.0f}円 / 安値 {lo:,.0f}円（終値ベース）"
    )
    return {
        "summary_for_llm": summary,
        "widget": {"kind": "sparkline", "data": {"period": period, "prices": prices}},
        "citations": [],
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    period = args.get("period", "3m") or "3m"
    return await asyncio.to_thread(_execute_sync, code, company_name, period)


TOOL = RegisteredTool(
    name="fetch_stock_price_history",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
)
