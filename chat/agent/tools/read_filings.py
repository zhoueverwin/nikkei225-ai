"""EDINET 有価証券報告書 section reader (risks / mgmt_discussion / business)."""
from __future__ import annotations

import asyncio

from chat.agent.tools._shared import RegisteredTool, ToolResult, cite, empty_result
from chat.agent.tools._sqlite import query_one


_SECTION_LABELS = {
    "risks": "事業等のリスク",
    "mgmt_discussion": "経営者の視点",
    "business": "事業の内容",
}


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "section": {
            "type": "string",
            "enum": ["risks", "mgmt_discussion", "business"],
            "description": "Section of the annual report to extract.",
        },
    },
    "required": ["section"],
}

DESCRIPTION = (
    "有価証券報告書のセクション本文を返します。ユーザーがリスク情報・事業内容・"
    "経営者視点（MD&A）について深く問うたときに使用。本文（最大3500文字）を返します。"
)
COMPACT_DESCRIPTION = "有報の本文セクション（リスク・MD&A・事業内容）"


def _execute_sync(code: str, company_name: str, section: str, cid_start: int) -> ToolResult:
    label = _SECTION_LABELS.get(section, section)

    row = query_one(
        """SELECT id, title, filing_date, pdf_url, text_content
           FROM documents
           WHERE company_id = ? AND doc_type = 'annual_report'
           ORDER BY filing_date DESC
           LIMIT 1""",
        (code,),
    )

    if not row or not row["text_content"]:
        return empty_result(
            f"{company_name}（{code}）の有価証券報告書本文が見つかりませんでした。"
            f"（{label} セクションは未取得）"
        )

    text = row["text_content"]
    idx = text.find(label)
    if idx < 0:
        snippet = text[:2000]
    else:
        snippet = text[idx : idx + 3500]
    if len(snippet) > 3500:
        snippet = snippet[:3500] + "…"

    citation = cite(
        cid_start,
        source_type="edinet",
        title=row["title"] or f"{company_name} 有価証券報告書",
        url=row["pdf_url"] or "",
        pdf_url=row["pdf_url"] or None,
        date=row["filing_date"],
    )
    summary = (
        f"【{company_name}（{code}）有価証券報告書 {label}（{row['filing_date']}）】\n"
        f"[{cid_start}] 抜粋:\n{snippet}"
    )
    return {"summary_for_llm": summary, "widget": None, "citations": [citation]}


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    section = args.get("section") or "risks"
    return await asyncio.to_thread(_execute_sync, code, company_name, section, cid_start)


TOOL = RegisteredTool(
    name="read_filing",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=False,
    issues_citations=True,
)
