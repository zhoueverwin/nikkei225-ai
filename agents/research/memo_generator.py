"""
Memo Generator — converts accumulated research findings into a MemoNode.

After the Macro-Agent loop completes, this module aggregates all Analysis Unit
outputs into a single structured MemoNode and saves it to the memo store.
This is the cross-feed mechanism that makes future research smarter.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from agents.data_layer.memo_store import get_memos_for_company, save_memo
from agents.shared.types import AnalysisUnitOutput, MemoContent, MemoNode


def generate_memo(
    company: str,
    fiscal_period: str,
    findings: list[AnalysisUnitOutput],
    query: str,
) -> MemoNode:
    """Convert accumulated research findings into a MemoNode.

    Aggregates all findings into a structured memo with:
    - executive_summary: synthesized from all findings
    - key_findings: top findings extracted from each AnalysisUnitOutput
    - themes: deduplicated theme list
    - open_questions: gaps identified during research

    Args:
        company: Company ticker code (e.g., "9984").
        fiscal_period: Fiscal period label (e.g., "FY2025Q3").
        findings: List of AnalysisUnitOutput from the Macro-Agent loop.
        query: The original research query text.

    Returns:
        A fully populated MemoNode with memo_type="deep_research".
    """
    if not findings:
        return MemoNode(
            id=str(uuid4()),
            memo_type="deep_research",
            company_ticker=company,
            fiscal_period=fiscal_period,
            content=MemoContent(
                executive_summary=f"Research query: {query} - No findings produced.",
                key_findings=[],
                themes=[],
                open_questions=[f"Research on '{query}' yielded no findings."],
                raw_text="",
            ),
            generated_at=datetime.utcnow(),
            agent_id="deep_research_pipeline",
        )

    # Aggregate executive summary from top findings (sorted by confidence)
    sorted_findings = sorted(findings, key=lambda f: f.confidence, reverse=True)
    summary_parts: list[str] = []
    for f in sorted_findings[:3]:
        # Take the first 200 chars of each top finding
        snippet = f.findings[:200].replace("\n", " ")
        summary_parts.append(snippet)
    executive_summary = (
        f"Research: {query}\n\n" + "\n\n".join(summary_parts)
    )

    # Collect key findings — one per AnalysisUnitOutput
    key_findings: list[str] = []
    for f in findings:
        # Take a concise summary line from each finding
        first_line = f.findings.split("\n")[0].strip()
        if first_line and first_line not in key_findings:
            key_findings.append(first_line)

    # Collect and deduplicate themes
    all_themes: list[str] = []
    for f in findings:
        for theme in f.themes_identified:
            if theme not in all_themes:
                all_themes.append(theme)

    # Identify open questions: findings with low confidence suggest gaps
    open_questions: list[str] = []
    low_confidence = [f for f in findings if f.confidence < 0.4]
    for f in low_confidence:
        first_line = f.findings.split("\n")[0].strip()
        open_questions.append(f"Low confidence ({f.confidence:.1f}): {first_line}")

    # Build raw text from all findings concatenated
    raw_text = "\n\n---\n\n".join(
        f"[Task {f.task_id[:8]}] (confidence: {f.confidence:.1f})\n{f.findings}"
        for f in findings
    )

    return MemoNode(
        id=str(uuid4()),
        memo_type="deep_research",
        company_ticker=company,
        fiscal_period=fiscal_period,
        content=MemoContent(
            executive_summary=executive_summary,
            key_findings=key_findings,
            themes=all_themes,
            open_questions=open_questions,
            raw_text=raw_text,
        ),
        generated_at=datetime.utcnow(),
        agent_id="deep_research_pipeline",
    )


def save_research_memo(memo: MemoNode) -> str:
    """Save a research memo with parent chain linking.

    Checks for existing deep_research memos for the same company.
    If found, sets parent_memo_id to the most recent one (append-only pattern).

    Args:
        memo: The MemoNode to save.

    Returns:
        The saved memo's id.
    """
    # Check for existing memos for this company
    existing = get_memos_for_company(
        memo.company_ticker,
        memo_type="deep_research",
        limit=1,
    )
    if existing:
        memo.parent_memo_id = existing[0].id

    return save_memo(memo)
