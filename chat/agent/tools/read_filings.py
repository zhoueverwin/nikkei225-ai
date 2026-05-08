"""Read narrative sections from EDINET 有報 / 半期報告書 + TDnet 決算短信.

For yuho/hanki: reads from documents.metadata JSONB where the EDINET XBRL
narrative TextBlocks were extracted (e.g. risks, MD&A, governance, segments
narrative). Each section is returned in full (post-truncation fix).

For kessan_tanshin: falls back to documents.text_content (full PDF text) and
finds the relevant Japanese section heading.
"""
from __future__ import annotations

import asyncio
import json

from chat.agent.tools._shared import RegisteredTool, ToolResult, cite, empty_result
from chat.agent.tools._sqlite import query_one


# section_name → (preferred metadata keys in priority order, Japanese label, fallback PDF heading)
_SECTION_MAP: dict[str, tuple[list[str], str, str]] = {
    "risks":           (["risks"],                                            "事業等のリスク", "事業等のリスク"),
    "mgmt_discussion": (["mdna"],                                             "経営者の視点 (MD&A)", "経営者の視点"),
    "business":        (["description"],                                      "事業の内容",       "事業の内容"),
    "governance":      (["governance", "governance_committees", "governance_auditors"], "コーポレート・ガバナンス", "ガバナンス"),
    "segments":        (["segments_narrative", "segments_narrative_ifrs"],   "セグメント情報",   "セグメント"),
    "sustainability":  (["sustainability"],                                  "サステナビリティ",  "サステナビリティ"),
    "key_contracts":   (["key_contracts"],                                   "経営上の重要な契約", "経営上の重要な契約"),
    "rd":              (["rd_activities"],                                   "研究開発活動",     "研究開発"),
    "policy":          (["management_policy"],                               "経営方針・経営環境・対処すべき課題", "経営方針"),
    "officers":        (["officers", "outside_directors", "officer_remuneration"], "役員の状況", "役員の状況"),
    "subsequent":      (["subsequent_events"],                               "重要な後発事象",   "重要な後発事象"),
    "audits":          (["audits"],                                          "監査の状況",       "監査の状況"),
    "dividend":        (["dividend_policy"],                                 "配当政策",         "配当政策"),
}

INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "section": {
            "type": "string",
            "enum": list(_SECTION_MAP.keys()),
            "description": (
                "Section to read from the latest annual or interim filing. "
                "Use 'risks' for risk factors, 'mgmt_discussion' for MD&A, "
                "'business' for business overview, 'governance' for board/committee structure, "
                "'segments' for segment-level narrative, 'sustainability' for ESG, "
                "'key_contracts' for major contracts, 'rd' for R&D, 'policy' for management strategy, "
                "'officers' for board composition, 'subsequent' for events after the period, "
                "'audits' for audit status, 'dividend' for dividend policy."
            ),
        },
        "max_chars": {
            "type": "integer",
            "minimum": 1000,
            "maximum": 12000,
            "default": 6000,
            "description": "Max characters to return. 6000 ≈ ~3 LLM-readable pages.",
        },
    },
    "required": ["section"],
}

DESCRIPTION = (
    "有価証券報告書（年次）・半期報告書のセクション本文を返します。"
    "リスク、MD&A、事業内容、ガバナンス、セグメント、サステナビリティ等を抽出済み。"
    "ユーザーが特定セクションについて深く質問したときに使用。"
)
COMPACT_DESCRIPTION = "有報・半期報告書のセクション本文（リスク・MD&A・ガバナンス等）"


def _execute_sync(code: str, company_name: str, section: str, max_chars: int, cid_start: int) -> ToolResult:
    fields, label, pdf_heading = _SECTION_MAP.get(section, (["risks"], section, section))

    # Latest filing with metadata (yuho preferred, then hanki, then quarterly)
    row = query_one(
        """SELECT id, title, filing_date, doc_type, pdf_url, metadata
           FROM documents
           WHERE company_id = ?
             AND doc_type IN ('yuho','hanki_report','quarterly_report')
             AND metadata IS NOT NULL
           ORDER BY
             CASE doc_type WHEN 'yuho' THEN 0 WHEN 'hanki_report' THEN 1 ELSE 2 END,
             filing_date DESC
           LIMIT 1""",
        (code,),
    )

    if not row:
        return empty_result(
            f"{company_name}（{code}）の有価証券報告書／半期報告書 メタデータが見つかりませんでした。"
        )

    raw = row["metadata"]
    meta = json.loads(raw) if isinstance(raw, str) else (raw or {})
    section_text = ""
    field_used = ""
    for f in fields:
        v = meta.get(f)
        if v and isinstance(v, str) and len(v) > 50:
            section_text = v
            field_used = f
            break

    if not section_text:
        return empty_result(
            f"{company_name}（{code}）の {label} セクションは未取得（{row['doc_type']} {row['filing_date']}）。"
        )

    snippet = section_text[: max_chars]
    truncated = len(section_text) > max_chars

    citation = cite(
        cid_start,
        source_type="edinet",
        title=row["title"] or f"{company_name} {row['doc_type']}",
        url=row["pdf_url"] or "",
        pdf_url=row["pdf_url"] or None,
        date=row["filing_date"],
    )
    suffix = "…（一部省略）" if truncated else ""
    summary = (
        f"【{company_name}（{code}）{row['doc_type']} {label}（{row['filing_date']}）】\n"
        f"[{cid_start}] 本文（全{len(section_text):,}文字 → 抜粋{len(snippet):,}文字）:\n"
        f"{snippet}{suffix}"
    )
    return {"summary_for_llm": summary, "widget": None, "citations": [citation]}


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    section = args.get("section") or "risks"
    max_chars = int(args.get("max_chars") or 6000)
    max_chars = max(1000, min(max_chars, 12000))
    return await asyncio.to_thread(_execute_sync, code, company_name, section, max_chars, cid_start)


TOOL = RegisteredTool(
    name="read_filing",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=False,
    issues_citations=True,
)
