"""BM25 search over agent_memos — past insights about this company or related ones."""
from __future__ import annotations

import asyncio

from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result
from chat.agent.tools._formatters import truncate
from agents.data_layer.memo_store import search_memos, get_memos_for_company


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Search query for past memos. Empty string returns most recent.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": 10, "default": 5,
        },
    },
}

DESCRIPTION = (
    "過去のエージェント分析メモ（agent_memos）をBM25検索します。"
    "ラピッドレーティング・ディープリサーチ・過去の対話で蓄積された洞察を"
    "参照したいときに使用。クエリが空なら最新のメモを返します。"
)
COMPACT_DESCRIPTION = "過去の分析メモ検索（蓄積された洞察）"


def _execute_sync(code: str, query: str, limit: int) -> ToolResult:
    if query:
        memos = search_memos(query, company=code, k=limit)
    else:
        memos = get_memos_for_company(code, limit=limit)

    if not memos:
        return empty_result(f"過去のメモは見つかりませんでした。（code={code}, query={query!r}）")

    lines = [f"【過去メモ {len(memos)}件】"]
    rows = []
    for m in memos:
        text = (getattr(m.content, "raw_text", None) or "") if getattr(m, "content", None) else ""
        snippet = truncate(text, 300)
        lines.append(f"- [{m.memo_type}] {snippet}")
        rows.append({"type": m.memo_type, "text": snippet})

    return {
        "summary_for_llm": "\n".join(lines),
        "widget": None,
        "citations": [],
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    query = (args.get("query") or "").strip()
    limit = int(args.get("limit", 5) or 5)
    return await asyncio.to_thread(_execute_sync, code, query, limit)


TOOL = RegisteredTool(
    name="memory_search",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
)
