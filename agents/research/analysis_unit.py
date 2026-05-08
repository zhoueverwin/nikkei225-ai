"""
Analysis Unit — focused sub-agent for the Deep Research track.

Receives a single AnalysisTask from the Macro-Agent, selects relevant documents
from the catalog, analyzes them, and returns structured findings.

Pattern: SELECT docs -> ANALYZE -> RETURN findings.
"""

from __future__ import annotations

import re
from pathlib import Path

import json

from agents.data_layer import catalog
from agents.data_layer.tools import Tools
from agents.shared.types import AnalysisTask, AnalysisUnitOutput, LLMCallConfig
from agents.shared.llm_client import LLMClient


# ---------------------------------------------------------------------------
# Prompt loading
# ---------------------------------------------------------------------------

_PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


def _load_prompt_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    path = _PROMPT_DIR / name
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

def _parse_findings(text: str) -> str:
    """Extract the FINDINGS section from the LLM response."""
    match = re.search(
        r"FINDINGS:\s*\n(.*?)(?=\nREFERENCED_DOCS:|\nTHEMES:|\nCONFIDENCE:|\Z)",
        text,
        re.DOTALL,
    )
    return match.group(1).strip() if match else text.strip()


def _parse_referenced_docs(text: str) -> list[str]:
    """Extract referenced document IDs from the response."""
    match = re.search(r"REFERENCED_DOCS:\s*\[?(.*?)\]?\s*$", text, re.MULTILINE)
    if not match:
        # Fallback: find all #N references in the text
        return re.findall(r"#(\d+)", text)
    raw = match.group(1).strip()
    # Parse comma-separated values, stripping whitespace and # symbols
    return [v.strip().lstrip("#") for v in raw.split(",") if v.strip()]


def _parse_themes(text: str) -> list[str]:
    """Extract themes from the response."""
    match = re.search(r"THEMES:\s*\[?(.*?)\]?\s*$", text, re.MULTILINE)
    if not match:
        return []
    raw = match.group(1).strip()
    return [t.strip() for t in raw.split(",") if t.strip()]


def _parse_confidence(text: str) -> float:
    """Extract confidence score from the response."""
    match = re.search(r"CONFIDENCE:\s*\[?([\d.]+)\]?", text)
    if match:
        try:
            return max(0.0, min(1.0, float(match.group(1))))
        except ValueError:
            pass
    return 0.5  # default


# ---------------------------------------------------------------------------
# Filing content formatters — inject real data into the prompt so the LLM
# analyzes source material, not just document titles.
# ---------------------------------------------------------------------------

def _fmt_financials(tools: Tools, code: str) -> str:
    """Recent quarterly financials as a compact block."""
    try:
        history = tools.get_financial_history(code, limit=8)
    except Exception:
        return "(financial data unavailable)"
    if not history:
        return "(no financial data)"
    lines = ["最近の業績推移 (financial_data table):"]
    for p in history:
        lines.append(
            f"  {p.fiscal_period:25s}  rev={int(p.revenue):>12,}  "
            f"opP={int(p.operating_profit):>12,}  net={int(p.net_income):>12,}  "
            f"eps={p.eps}"
        )
    return "\n".join(lines)


# Same per-section caps as Rapid Rating, but a bit larger since Deep Research
# has a bigger context budget.
_NARRATIVE_SECTIONS: list[tuple[str, str, int]] = [
    ("事業の内容",                          "description",          4000),
    ("事業等のリスク",                       "risks",               12000),
    ("経営者の視点 (MD&A)",                 "mdna",                12000),
    ("経営方針・経営環境・対処すべき課題",      "management_policy",    6000),
    ("セグメント情報 (narrative)",           "segments_narrative_ifrs", 4000),
    ("セグメント情報",                       "segments_narrative",   4000),
    ("経営上の重要な契約",                   "key_contracts",        3000),
    ("研究開発活動",                         "rd_activities",        2000),
    ("サステナビリティ",                     "sustainability",       4000),
    ("コーポレート・ガバナンスの概要",          "governance",           4000),
    ("配当政策",                             "dividend_policy",      1500),
    ("重要な後発事象",                       "subsequent_events",    2000),
]


def _fmt_yuho_narrative(tools: Tools, code: str) -> str:
    """Latest yuho/hanki narrative sections from documents.metadata JSONB."""
    try:
        ed = tools.get_edinet_data(code)
    except Exception:
        return "(EDINET data unavailable)"
    if not ed:
        return "(no yuho on file)"
    meta = ed.get("metadata") if isinstance(ed.get("metadata"), dict) else None
    if not meta:
        return f"(no metadata on yuho {ed.get('filing_date', '')})"
    parts = [f"最新有報: {ed.get('title', '')[:50]}  ({ed.get('filing_date', '')})"]
    for label, key, cap in _NARRATIVE_SECTIONS:
        v = meta.get(key) or ""
        if v and isinstance(v, str):
            excerpt = v[:cap]
            suffix = "…（一部省略）" if len(v) > cap else ""
            parts.append(f"\n【{label}】\n{excerpt}{suffix}")
    return "\n".join(parts)


def _fmt_latest_kessan(tools: Tools, code: str) -> str:
    """Latest TDnet kessan_tanshin PDF text (full extracted text, capped)."""
    try:
        docs = tools.get_disclosures(code, types=["kessan_tanshin"], limit=1)
    except Exception:
        return "(kessan unavailable)"
    if not docs:
        return "(no recent kessan)"
    d = docs[0]
    # get_disclosures returns metadata only — fetch text_content separately
    try:
        from agents.data_layer.catalog import get_document_content
        full = get_document_content(d["id"])
    except Exception:
        full = None
    text = (full or {}).get("text_content") or ""
    if not text:
        return f"最新決算短信: {d.get('title', '')[:50]} ({d.get('filing_date', '')})\n(本文未抽出)"
    excerpt = text[:8000]
    suffix = "…（一部省略）" if len(text) > 8000 else ""
    return (
        f"最新決算短信: {d.get('title', '')[:50]} ({d.get('filing_date', '')})\n"
        f"【本文抜粋】\n{excerpt}{suffix}"
    )


def _fmt_news(tools: Tools, code: str) -> str:
    """Recent news headlines (live fetch via Google News + Yahoo + RSS)."""
    try:
        items = tools.get_news(code, limit=10)
    except Exception:
        return "(news unavailable)"
    if not items:
        return "(no recent news)"
    lines = ["最近のニュース:"]
    for n in items:
        lines.append(
            f"  - [{n.get('publishedAt', '')[:10]}] {n.get('title', '')[:90]} "
            f"({n.get('source', '')})"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Agent entry point
# ---------------------------------------------------------------------------

async def run(
    task: AnalysisTask,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> AnalysisUnitOutput:
    """Execute a focused analysis task.

    1. Get catalog listing for the target company.
    2. Load the analysis_unit.md prompt template.
    3. Build the user prompt with task details + catalog listing.
    4. Call the LLM.
    5. Parse the response into AnalysisUnitOutput.

    Args:
        task: The analysis task assigned by the Macro-Agent.
        llm: LLM client instance.
        config: Optional LLM call configuration.

    Returns:
        AnalysisUnitOutput with findings, referenced docs, themes, and confidence.
    """
    # 1. Get catalog listing for target company
    entries = (
        catalog.get_catalog_for_company(task.target_company)
        if task.target_company
        else []
    )
    listing = catalog.format_catalog_listing(entries)

    # 1b. Fetch real filing content for the target company so the LLM can analyze
    # source material, not just titles. (Catalog alone left the agent guessing.)
    financials_block = "(no target company)"
    narrative_block = "(no target company)"
    kessan_block = "(no recent kessan)"
    news_block = "(no recent news)"
    if task.target_company:
        tools = Tools()
        financials_block = _fmt_financials(tools, task.target_company)
        narrative_block = _fmt_yuho_narrative(tools, task.target_company)
        kessan_block = _fmt_latest_kessan(tools, task.target_company)
        news_block = _fmt_news(tools, task.target_company)

    # 2. Load prompt template
    template = _load_prompt_template("analysis_unit.md")

    # 3. Build prompt with task details + filing content
    focus_str = ", ".join(task.focus_areas) if task.focus_areas else "general analysis"
    prompt = template.format(
        catalog_listing=listing,
        task_description=task.description,
        focus_areas=focus_str,
        financials_block=financials_block,
        narrative_block=narrative_block,
        kessan_block=kessan_block,
        news_block=news_block,
    )

    print(f"  [Analysis Unit] Task: {task.description[:60]}...")

    # 4. Call LLM
    response = await llm.call(prompt, config=config)

    # 5. Parse response
    findings = _parse_findings(response.content)
    referenced_docs = _parse_referenced_docs(response.content)
    themes = _parse_themes(response.content)
    confidence = _parse_confidence(response.content)

    return AnalysisUnitOutput(
        task_id=task.task_id,
        findings=findings,
        referenced_doc_ids=referenced_docs,
        themes_identified=themes,
        confidence=confidence,
    )
