"""Router meta-tool — port of dexter/src/tools/finance/get-market-data.ts.

Routes free-form market/news queries to the right sub-tool: stock prices
or company news.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from chat.agent.llm_client import call_chat
from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result
from chat.agent.tools import news as _news
from chat.agent.tools import stock_price as _stock_price


_SUB_TOOLS = {
    "get_stock_prices": _stock_price.TOOL,
    "get_company_news": _news.TOOL,
}


def _renumber_widget_rows(widget: dict | None, id_map: dict[int, int]) -> dict | None:
    """Rewrite widget.data.rows[].id using id_map (citation renumber)."""
    if not widget or not id_map:
        return widget
    data = widget.get("data") or {}
    rows = data.get("rows")
    if not isinstance(rows, list):
        return widget
    new_rows = []
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("id"), int) and r["id"] in id_map:
            r = {**r, "id": id_map[r["id"]]}
        new_rows.append(r)
    return {**widget, "data": {**data, "rows": new_rows}}


def _combine_results(
    router_name: str,
    chosen: list[tuple[str, dict]],
    results: list,
    cid_start: int,
) -> dict:
    """Renumber sub-tool citations sequentially from cid_start, rewriting any
    [N] tokens in the per-sub-tool summaries AND widget row IDs so they match.
    """
    summaries: list[str] = []
    citations: list[dict] = []
    widget = None
    next_cid = cid_start

    for (name, sub_args), result in zip(chosen, results):
        if isinstance(result, Exception):
            summaries.append(f"[{name}] エラー: {type(result).__name__}")
            continue
        if not isinstance(result, dict):
            continue
        sub_cits = result.get("citations") or []
        id_map: dict[int, int] = {}
        for c in sub_cits:
            old = c.get("id")
            if isinstance(old, int):
                id_map[old] = next_cid
                new_c = dict(c)
                new_c["id"] = next_cid
                citations.append(new_c)
                next_cid += 1
        s = (result.get("summary_for_llm") or "").strip()
        for old, new in id_map.items():
            s = s.replace(f"[{old}]", f"[{new}]")
        if s:
            import json as _json
            summaries.append(
                f"=== {name}{_json.dumps(sub_args, ensure_ascii=False)} ===\n{s}"
            )
        if widget is None and result.get("widget"):
            widget = _renumber_widget_rows(result.get("widget"), id_map)

    return {
        "summary_for_llm": "\n\n".join(summaries) if summaries else "（サブツールから結果がありませんでした）",
        "widget": widget,
        "citations": citations,
    }


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": (
                "Free-form description of the market data the user wants. "
                "Examples: '直近1ヶ月の値動き', '今週のニュース', '半年の高値安値とニュース'."
            ),
        },
    },
    "required": ["query"],
}

DESCRIPTION = (
    "市場データのメタツール。株価OHLCV履歴・最新ニュース記事を、"
    "サブツールへの自動振り分けで取得します。値動きやニュースの質問はこのツールへ。"
)
COMPACT_DESCRIPTION = "市場データ（株価/ニュース）"


def _build_router_prompt(query: str, company_name: str, code: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    return (
        f"あなたは市場データのルーターです。今日は {today}。\n"
        f"対象企業: {company_name}（{code}）\n\n"
        "ユーザーの市場データクエリを受け取り、以下のサブツールから必要なものを選んで呼び出してください。\n"
        "両方を並行で呼んでも構いません。引数は質問内容に基づいて適切に組み立ててください。\n\n"
        "サブツール:\n"
        "- get_stock_prices: 株価OHLCV履歴 (1m/3m/6m/1y/5y)\n"
        "- get_company_news: 直近の企業ニュース (Google News + Yahoo Finance JP + RSS)\n"
    )


def _sub_tool_specs() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_stock_prices",
                "description": "Stock price OHLCV. Args: period ('1m'|'3m'|'6m'|'1y'|'5y').",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "period": {"type": "string", "enum": ["1m", "3m", "6m", "1y", "5y"], "default": "3m"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_company_news",
                "description": "Recent news for the company. Args: days (1-30), limit (1-15).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "days": {"type": "integer", "minimum": 1, "maximum": 30, "default": 7},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 15, "default": 8},
                    },
                },
            },
        },
    ]


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    query = (args.get("query") or "").strip()
    if not query:
        return empty_result("get_market_data: query が空です。")

    router_prompt = _build_router_prompt(query, company_name, code)
    messages = [
        {"role": "system", "content": router_prompt},
        {"role": "user", "content": query},
    ]
    try:
        response = await call_chat(
            messages=messages,
            tools=_sub_tool_specs(),
            model="deepseek-chat",
            max_tokens=400,
        )
    except Exception as exc:  # noqa: BLE001
        return empty_result(f"get_market_data ルーター失敗: {type(exc).__name__}: {exc}")

    choice = response.choices[0]
    msg = choice.message
    tool_calls = getattr(msg, "tool_calls", None) or []
    if not tool_calls:
        text = (msg.content or "").strip()
        return empty_result(text or f"市場データの分類に失敗しました（クエリ: {query!r}）。")

    coros = []
    chosen: list[tuple[str, dict]] = []
    for tc in tool_calls:
        name = tc.function.name
        spec = _SUB_TOOLS.get(name)
        if spec is None:
            continue
        try:
            sub_args = json.loads(tc.function.arguments or "{}")
            if not isinstance(sub_args, dict):
                sub_args = {}
        except json.JSONDecodeError:
            sub_args = {}
        chosen.append((name, sub_args))
        # Each sub-tool gets a private cid window starting 10000 apart so the
        # IDs returned by sub-tools cannot collide before we renumber below.
        coros.append(spec.execute(code, company_name, sub_args, 10000 + 10000 * len(coros)))

    if not coros:
        return empty_result(f"get_market_data: 適切なサブツールが見つかりませんでした（クエリ: {query!r}）。")

    results = await asyncio.gather(*coros, return_exceptions=True)

    return _combine_results("get_market_data", chosen, results, cid_start)


TOOL = RegisteredTool(
    name="get_market_data",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
    issues_citations=True,
)
