"""TDnet 適時開示 / EDINET 有報 list view."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from chat.agent.tools._shared import RegisteredTool, ToolResult, cite, empty_result
from chat.agent.tools._sqlite import query_all


_DEFAULT_TYPES = (
    "forecast_revision", "buyback", "dividend_change", "ma",
    "equity_issuance", "stock_split", "partnership", "ir_event",
)


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "types": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Filter to specific types. Omit for all. Possible: "
                "forecast_revision, buyback, dividend_change, ma, equity_issuance, "
                "stock_split, partnership, ir_event"
            ),
        },
        "days": {
            "type": "integer", "minimum": 7, "maximum": 730, "default": 90,
            "description": "How many days back. Default 90.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": 30, "default": 10,
        },
    },
}

DESCRIPTION = (
    "TDnet 適時開示（業績予想修正、自社株買い、配当変更、M&A など）を取得します。"
    "ユーザーが開示、IR、業績予想、買戻し、配当、資本政策について質問したときに使用。"
    "決算短信本体は read_filing を使用してください。"
)
COMPACT_DESCRIPTION = "TDnet 適時開示の一覧（業績予想修正、買戻し、配当、M&A 等）"


def _execute_sync(code: str, company_name: str, types: list[str] | None,
                  days: int, limit: int, cid_start: int) -> ToolResult:
    use_types = tuple(types) if types else _DEFAULT_TYPES
    placeholders = ",".join("?" * len(use_types))
    cutoff = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%d")

    rows = query_all(
        f"""SELECT id, doc_type, title, filing_date, pdf_url
            FROM documents
            WHERE company_id = ?
              AND doc_type IN ({placeholders})
              AND filing_date >= ?
            ORDER BY filing_date DESC
            LIMIT ?""",
        (code, *use_types, cutoff, limit),
    )

    citations: list[dict] = []
    out_rows: list[dict] = []
    for idx, r in enumerate(rows):
        cid = cid_start + idx
        citations.append(cite(
            cid,
            source_type="tdnet",
            title=r["title"] or "",
            url=r["pdf_url"] or "",
            pdf_url=r["pdf_url"] or None,
            date=r["filing_date"],
        ))
        out_rows.append({
            "id": cid, "doc_id": r["id"], "type": r["doc_type"],
            "title": r["title"], "date": r["filing_date"], "pdf_url": r["pdf_url"],
        })

    if not out_rows:
        return empty_result(f"{company_name}（{code}）の直近{days}日の該当開示はありません。")

    lines = [f"【{company_name}（{code}）適時開示 {len(out_rows)}件】"]
    for r in out_rows:
        lines.append(f"[{r['id']}] {r['date']} ({r['type']}) {r['title']}")
    return {
        "summary_for_llm": "\n".join(lines),
        "widget": {"kind": "disclosure_list", "data": {"rows": out_rows}},
        "citations": citations,
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    types = args.get("types") or None
    if types and not isinstance(types, list):
        types = None
    days = int(args.get("days", 90) or 90)
    limit = int(args.get("limit", 10) or 10)
    return await asyncio.to_thread(_execute_sync, code, company_name, types, days, limit, cid_start)


TOOL = RegisteredTool(
    name="fetch_disclosures",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
    issues_citations=True,
)
