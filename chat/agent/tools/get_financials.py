"""Router meta-tool — port of dexter/src/tools/finance/get-financials.ts.

The outer agent sees one tool: `get_financials`. This module makes a second
LLM call (DeepSeek) to route a free-form query to one or more financial
sub-tools (financials/earnings/filings_list/key_ratios), then executes
them and combines their outputs.

Trade-off: +1 LLM call per invocation, but the outer agent's tool list
stays compact and the inner LLM can specialize on financial routing.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from chat.agent.llm_client import call_chat
from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result

# Sub-tools (executed via their existing modules).
from chat.agent.tools import financials as _financials
from chat.agent.tools import earnings as _earnings
from chat.agent.tools import filings_list as _filings_list


_SUB_TOOLS = {
    "get_financial_history": _financials.TOOL,
    "get_earnings_calendar": _earnings.TOOL,
    "get_disclosures": _filings_list.TOOL,
}


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": (
                "Free-form description of the financial data the user is asking for. "
                "Examples: '直近4期の売上推移', '配当の履歴', '次の決算日と業績予想修正開示'."
            ),
        },
    },
    "required": ["query"],
}

DESCRIPTION = (
    "財務データのメタツール。決算履歴（売上・利益・EPS・DPS）・決算予定・"
    "業績予想修正/配当変更/M&A 等の適時開示を、内部のサブツールに自動振り分けして取得します。"
    "ユーザーの財務関連の質問は基本的にこのツールに渡してください。"
    "\n\n"
    "**重要な制約**: このツールが返す財務数値は『最後にDB保存された四半期決算開示時点』のスナップショットです。"
    "配当・業績予想・自社株買いなどは決算開示後にニュースや適時開示で修正されることが多く、"
    "このツール単独では最新状態を保証できません。"
    "**配当・予想・将来見通しの質問では、本ツールに加えて get_market_data（ニュース）または web_search を併用してください。**"
)
COMPACT_DESCRIPTION = "財務データ全般（履歴・決算予定・関連開示） — 配当/予想質問では news や web_search の併用を推奨"


def _build_router_prompt(query: str, company_name: str, code: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    return (
        f"あなたは財務データのルーターです。今日は {today}。\n"
        f"対象企業: {company_name}（{code}）\n\n"
        "ユーザーの財務関連クエリを受け取り、以下のサブツールから必要なものを選んで呼び出してください。\n"
        "複数のサブツールを並行で呼んで構いません。引数は質問内容に基づいて適切に組み立ててください。\n\n"
        "サブツール:\n"
        "- get_financial_history: 過去複数期の財務指標（売上・利益・EPS・DPS・自己資本比率）\n"
        "- get_earnings_calendar: 今後の決算発表予定（自社または同セクター）\n"
        "- get_disclosures: TDnet適時開示（業績予想修正・配当変更・M&A・自社株買い等）\n"
    )


def _sub_tool_specs() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_financial_history",
                "description": (
                    "Past N periods of financials (revenue, OP, NI, EPS, DPS, equity ratio). "
                    "Args: periods (2-16, default 8), metrics (subset of [revenue, operating_profit, net_income, eps, dps, equity_ratio])."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "periods": {"type": "integer", "minimum": 2, "maximum": 16, "default": 8},
                        "metrics": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["revenue", "operating_profit", "net_income", "eps", "dps", "equity_ratio"]},
                        },
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_earnings_calendar",
                "description": "Upcoming earnings dates. Args: scope ('self' | 'sector'), days_ahead (default 60).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "scope": {"type": "string", "enum": ["self", "sector"], "default": "self"},
                        "days_ahead": {"type": "integer", "minimum": 7, "maximum": 365, "default": 60},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_disclosures",
                "description": (
                    "TDnet 適時開示一覧. Args: types (forecast_revision/buyback/dividend_change/ma/equity_issuance/stock_split/partnership/ir_event), days, limit."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "types": {"type": "array", "items": {"type": "string"}},
                        "days": {"type": "integer", "minimum": 7, "maximum": 730, "default": 90},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
                    },
                },
            },
        },
    ]


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    query = (args.get("query") or "").strip()
    if not query:
        return empty_result("get_financials: query が空です。")

    # Inner LLM call — pick which sub-tools to invoke.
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
            max_tokens=600,
        )
    except Exception as exc:  # noqa: BLE001
        return empty_result(f"get_financials ルーター失敗: {type(exc).__name__}: {exc}")

    choice = response.choices[0]
    msg = choice.message
    tool_calls = getattr(msg, "tool_calls", None) or []
    if not tool_calls:
        # Inner router gave a plain answer — surface it without sub-tool data.
        text = (msg.content or "").strip()
        return empty_result(text or f"財務データの分類に失敗しました（クエリ: {query!r}）。")

    # Execute selected sub-tools concurrently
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
        # Wide private cid windows so sub-tools' returned IDs cannot collide
        # before we renumber sequentially in _combine_results.
        coros.append(spec.execute(code, company_name, sub_args, 10000 + 10000 * len(coros)))

    if not coros:
        return empty_result(f"get_financials: 適切なサブツールが見つかりませんでした（クエリ: {query!r}）。")

    results = await asyncio.gather(*coros, return_exceptions=True)

    # Renumber any sub-tool citations into a single contiguous range starting
    # from cid_start, rewriting [N] tokens in summaries to match.
    return _combine_results(chosen, results, cid_start)


def _combine_results(
    chosen: list[tuple[str, dict]], results: list, cid_start: int,
) -> dict:
    from chat.agent.tools.get_market_data import _renumber_widget_rows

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
            summaries.append(
                f"=== {name}{json.dumps(sub_args, ensure_ascii=False)} ===\n{s}"
            )
        if widget is None and result.get("widget"):
            widget = _renumber_widget_rows(result.get("widget"), id_map)

    return {
        "summary_for_llm": "\n\n".join(summaries) if summaries else "（サブツールから結果がありませんでした）",
        "widget": widget,
        "citations": citations,
    }


TOOL = RegisteredTool(
    name="get_financials",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
    issues_citations=True,
)
