"""
Report Editor — assembles, polishes, and finalizes a deep research report.

Takes written sections and the original query, asks the LLM to write an
executive summary, bull/bear cases, and key risks, then returns a complete
ResearchReport.

Stateless agent function.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from agents.shared.types import (
    LLMCallConfig,
    ReportSection,
    ResearchQuery,
    ResearchReport,
)
from agents.shared.llm_client import LLMClient

_PROMPTS_DIR = Path(__file__).parent / "prompts"

_DISCLAIMER = "本レポートは公開情報の機械的な整理・分析であり、投資助言ではありません。"


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    return (_PROMPTS_DIR / name).read_text(encoding="utf-8")


def _format_draft_sections(sections: list[ReportSection]) -> str:
    """Format sections into a draft report for the editor prompt."""
    parts: list[str] = []
    for i, s in enumerate(sections, start=1):
        parts.append(f"## Section {i}: {s.title}\n\n{s.content}\n")
    return "\n".join(parts)


_NO_OP_PATTERNS = (
    "修正なし",
    "変更なし",
    "原案どおり",
    "原案通り",
    "修正不要",
)


def _filter_polished_sections(polished: str) -> str:
    """Return polished text only if it contains substantive edits.

    The editor LLM frequently emits per-section no-op stamps like:
        Section 1: [title]
        （本文は原案どおり。修正なし）
    which are not editor feedback and shouldn't appear as 編集者注記 in the
    final report. This function detects and discards such patterns.
    """
    if not polished:
        return ""
    stripped = polished.strip()
    if not stripped:
        return ""
    # Exact whole-document no-op signals
    if stripped in _NO_OP_PATTERNS:
        return ""
    # Heuristic: if every non-title line is a no-op stamp, treat as no-op overall
    lines = [ln.strip() for ln in stripped.split("\n") if ln.strip()]
    if not lines:
        return ""
    # Count lines that are just no-op stamps (in brackets or otherwise)
    noop_count = sum(
        1 for ln in lines
        if any(p in ln for p in _NO_OP_PATTERNS)
    )
    # Count section-header-only lines (e.g. "Section 4: タイトル")
    header_count = sum(
        1 for ln in lines
        if re.match(r"^#{0,3}\s*Section\s+\d+[:：]", ln, re.IGNORECASE)
    )
    # If the block is mostly stamps + headers (≥70%), it's a no-op overall
    if (noop_count + header_count) / len(lines) >= 0.7:
        return ""
    return stripped


def _parse_editor_response(text: str) -> dict:
    """Parse the editor's structured response into components.

    Expected markers: TITLE:, EXECUTIVE_SUMMARY:, BULL_CASE:, BEAR_CASE:,
    KEY_RISKS:, POLISHED_SECTIONS:
    """
    result: dict = {}

    # Title
    title_match = re.search(r"TITLE:\s*(.+)", text)
    result["title"] = title_match.group(1).strip() if title_match else ""

    # Executive summary
    exec_match = re.search(
        r"EXECUTIVE_SUMMARY:\s*\n(.*?)(?=\n(?:BULL_CASE|BEAR_CASE|KEY_RISKS|POLISHED_SECTIONS):|\Z)",
        text,
        re.DOTALL,
    )
    result["executive_summary"] = exec_match.group(1).strip() if exec_match else ""

    # Bull case
    bull_match = re.search(
        r"BULL_CASE:\s*\n(.*?)(?=\n(?:BEAR_CASE|KEY_RISKS|POLISHED_SECTIONS):|\Z)",
        text,
        re.DOTALL,
    )
    result["bull_case"] = bull_match.group(1).strip() if bull_match else ""

    # Bear case
    bear_match = re.search(
        r"BEAR_CASE:\s*\n(.*?)(?=\n(?:KEY_RISKS|POLISHED_SECTIONS):|\Z)",
        text,
        re.DOTALL,
    )
    result["bear_case"] = bear_match.group(1).strip() if bear_match else ""

    # Key risks
    risk_match = re.search(
        r"KEY_RISKS:\s*\n(.*?)(?=\n(?:POLISHED_SECTIONS):|\Z)",
        text,
        re.DOTALL,
    )
    result["key_risks"] = risk_match.group(1).strip() if risk_match else ""

    # Polished sections
    polish_match = re.search(
        r"POLISHED_SECTIONS:\s*\n(.*)",
        text,
        re.DOTALL,
    )
    result["polished_sections"] = polish_match.group(1).strip() if polish_match else ""

    return result


async def edit_report(
    sections: list[ReportSection],
    query: ResearchQuery,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> ResearchReport:
    """Assemble, polish, and finalize the full report.

    1. Assemble sections into draft text
    2. Ask LLM to write executive summary + bull/bear case + key risks
    3. Polish Japanese writing
    4. Add disclaimer
    5. Return ResearchReport

    Args:
        sections: Written report sections from the writer module.
        query: The original research query.
        llm: LLM client instance.
        config: Optional LLM call configuration.

    Returns:
        Complete ResearchReport ready for display.
    """
    template = _load_template("editor.md")

    companies = ", ".join(query.target_companies) if query.target_companies else "N/A"
    primary_code = query.target_companies[0] if query.target_companies else "0000"
    prompt = template.format(
        query_text=query.query_text,
        target_companies=companies,
        draft_sections=_format_draft_sections(sections),
        primary_code=primary_code,
    )

    print("[Report Editor] Editing and finalizing report...")
    response = await llm.call(prompt, config=config)

    parsed = _parse_editor_response(response.content)

    # Build title
    title = parsed.get("title") or f"{query.query_text} — 調査レポート"

    # Build executive summary with disclaimer
    exec_summary = parsed.get("executive_summary", "")
    if not exec_summary:
        exec_summary = "（エグゼクティブサマリーの生成に失敗しました）"

    # Append bull/bear/risks to the executive summary as addendum
    addendum_parts: list[str] = []
    if parsed.get("bull_case"):
        addendum_parts.append(f"\n\n【ポジティブシナリオ】\n{parsed['bull_case']}")
    if parsed.get("bear_case"):
        addendum_parts.append(f"\n\n【ネガティブシナリオ】\n{parsed['bear_case']}")
    if parsed.get("key_risks"):
        addendum_parts.append(f"\n\n【主要リスク要因】\n{parsed['key_risks']}")

    exec_summary += "".join(addendum_parts)
    exec_summary += f"\n\n---\n{_DISCLAIMER}"

    # Use polished sections if editor provided SUBSTANTIVE corrections.
    # Filter out the common "no-op per-section stamp" pattern where the LLM
    # emits "Section N: ...\n（本文は原案どおり。修正なし）" for every section,
    # which is not actual editor feedback and shouldn't pollute the report.
    final_sections = list(sections)
    polished = _filter_polished_sections(parsed.get("polished_sections", ""))
    if polished:
        final_sections.append(
            ReportSection(
                title="編集者注記",
                content=polished,
                section_type="editor_notes",
            )
        )

    return ResearchReport(
        query=query,
        title=title,
        executive_summary=exec_summary,
        sections=final_sections,
        memos_used=[],
        generated_at=datetime.utcnow(),
    )
