"""
Rapid Rating Pipeline — orchestrates Stage 1 -> 2 -> 3 -> memo writeback.

Chains:
  Financial Analyzer -> Business Analyzer -> Conclusion Deriver -> Memo Writeback

The memo writeback is CRITICAL: it saves a MemoNode to the memo store so that
the Deep Research track's ICL engine can cross-reference past rapid ratings.

Target latency: ~20 seconds (3 sequential LLM calls).
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from agents.shared.types import (
    BusinessAnalyzerInput,
    ConclusionInput,
    ConclusionOutput,
    MemoContent,
    MemoNode,
)
from agents.shared.llm_client import LLMClient
from agents.data_layer.tools import Tools
from agents.data_layer.memo_store import save_memo
from agents.financial.analyzer import run as run_financial
from agents.business.analyzer import run as run_business
from agents.conclusion.deriver import run as run_conclusion


async def run_rapid_rating(code: str, return_biz: bool = False):
    """Run the full Rapid Rating pipeline for a company.

    Args:
        code: Company ticker code (e.g. "9984").
        return_biz: if True, return tuple (conclusion, biz_output) so callers can
            persist the 6-section Business Analyzer output. Default False for
            backwards compatibility with existing callers.

    Returns:
        ConclusionOutput (default) or (ConclusionOutput, BusinessAnalyzerOutput) tuple.
    """
    tools = Tools()
    llm = LLMClient()

    print(f"[Rapid Rating] Starting for {code}...")

    # Stage 1: Financial Analyzer
    print("[Stage 1] Financial Analyzer...")
    fin_input = tools.get_latest_financials(code)
    fin_output = await run_financial(fin_input, llm)
    print(f"  Flags: {fin_output.flags}")

    # Stage 2: Business Analyzer
    print("[Stage 2] Business Analyzer...")
    edinet = tools.get_edinet_data(code)
    news = tools.get_news(code, limit=5)

    # Build qualitative text: prefer EDINET metadata (business description + risks),
    # fall back to text_content, then empty string. Must always be a str (not None)
    # to satisfy BusinessAnalyzerInput's schema.
    qualitative_text = ""
    if edinet:
        meta = edinet.get("metadata") if isinstance(edinet.get("metadata"), dict) else None
        if meta:
            desc = meta.get("description") or ""
            risks = meta.get("risks") or ""
            parts = []
            if desc: parts.append(f"【事業の内容】\n{desc}")
            if risks: parts.append(f"【事業等のリスク】\n{risks}")
            qualitative_text = "\n\n".join(parts)
        if not qualitative_text:
            qualitative_text = edinet.get("text_content") or ""

    biz_input = BusinessAnalyzerInput(
        financial_output=fin_output,
        qualitative_text=qualitative_text,
        recent_news=[n.get("title", "") for n in news] if news else [],
    )
    biz_output = await run_business(biz_input, llm)
    print(
        f"  Positive: {len(biz_output.positive_factors)}, "
        f"Negative: {len(biz_output.negative_factors)}"
    )

    # Stage 3: Conclusion Deriver
    print("[Stage 3] Conclusion Deriver...")
    conclusion = await run_conclusion(
        ConclusionInput(business_output=biz_output), llm
    )
    print(f"  Rating: {conclusion.rating} (confidence: {conclusion.confidence})")

    # Stage 4: Memo Writeback (CRITICAL — cross-feed to deep research)
    print("[Stage 4] Memo Writeback...")
    memo = MemoNode(
        id=str(uuid4()),
        memo_type="rapid_rating",
        company_ticker=code,
        fiscal_period=conclusion.fiscal_period,
        content=MemoContent(
            executive_summary=(
                f"Rating: {conclusion.rating}. {conclusion.rating_explanation}"
            ),
            key_findings=[
                f.factor
                for f in conclusion.positive_factors + conclusion.negative_factors
            ],
            themes=[s.section_type for s in biz_output.sections],
            open_questions=[],
            raw_text=biz_output.raw_analysis,
        ),
        generated_at=datetime.utcnow(),
        agent_id="rapid_rating_pipeline",
    )
    save_memo(memo)
    print(f"  Memo saved: {memo.id}")

    if return_biz:
        return conclusion, biz_output
    return conclusion
