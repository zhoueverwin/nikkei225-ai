"""
In-Context Learning engine — retrieves relevant past memos for prompt injection.

Queries the memo store (both rapid_rating and deep_research memos) and formats
them as an "Institutional Knowledge" section for injection into macro-agent prompts.
"""

from __future__ import annotations

from agents.data_layer.memo_store import get_memos_for_company, search_memos
from agents.shared.config import ICL_TOP_K
from agents.shared.types import MemoNode


def _format_memo(memo: MemoNode) -> str:
    """Format a single MemoNode as a readable text block."""
    lines = [
        f"### Memo: {memo.generated_at} \u2014 {memo.memo_type}",
        f"Company: {memo.company_ticker} | Period: {memo.fiscal_period}",
        memo.content.executive_summary,
    ]
    if memo.content.key_findings:
        lines.append(f"Key findings: {', '.join(memo.content.key_findings)}")
    if memo.content.themes:
        lines.append(f"Themes: {', '.join(memo.content.themes)}")
    lines.append("")  # trailing blank line
    return "\n".join(lines)


def get_institutional_knowledge(
    query: str,
    company: str | None = None,
    k: int = ICL_TOP_K,
) -> str:
    """Retrieve relevant past memos and format as 'Institutional Knowledge' section.

    1. BM25 search over all memos matching the query (+ optional company filter).
    2. If no BM25 results, fall back to get_memos_for_company (most recent).
    3. Format each memo into a readable block.
    4. Return empty string if no memos found at all.

    Args:
        query: Free-text search query describing the research topic.
        company: Optional company ticker to scope the search.
        k: Maximum number of memos to retrieve.

    Returns:
        Formatted institutional knowledge string, or empty string.
    """
    # Primary: BM25 search
    memos = search_memos(query, company=company, k=k)

    # Fallback: if BM25 returned nothing and we have a company, fetch recent memos
    if not memos and company:
        memos = get_memos_for_company(company, limit=k)

    if not memos:
        return ""

    header = (
        "## Institutional Knowledge\n\n"
        "The following Research Memos contain historical analysis relevant to your "
        "current query. Use them to identify patterns, validate hypotheses, and "
        "generate insights that would not be visible from current-period data alone.\n\n"
    )
    body = "\n".join(_format_memo(m) for m in memos)

    return header + body
