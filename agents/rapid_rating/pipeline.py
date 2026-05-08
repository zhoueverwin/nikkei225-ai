"""
Rapid Rating Pipeline — orchestrates Stage 1 -> 2 -> 3 -> memo writeback.

Chains:
  Financial Analyzer -> Business Analyzer -> Conclusion Deriver -> Memo Writeback

The memo writeback is CRITICAL: it saves a MemoNode to the memo store so that
the Deep Research track's ICL engine can cross-reference past rapid ratings.

Target latency: ~20 seconds (3 sequential LLM calls).

Backend: DeepSeek V4 Pro by default (cheap + fast for the rating use case).
Override via env var: RAPID_RATING_BACKEND=claude (uses CLAUDE_AGENT_MODEL).
"""

from __future__ import annotations

import os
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


# Rapid Rating defaults to DeepSeek V4 Pro — cheap+fast for the 20s rating
# pipeline. Override per-call via env var if you want to A/B against Claude.
_RAPID_RATING_BACKEND = os.environ.get("RAPID_RATING_BACKEND", "deepseek").lower()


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
    llm = LLMClient(backend=_RAPID_RATING_BACKEND)

    print(f"[Rapid Rating] Starting for {code} (LLM backend: {llm.backend} / model: {llm._model_label()})...")

    # Stage 1: Financial Analyzer
    print("[Stage 1] Financial Analyzer...")
    fin_input = tools.get_latest_financials(code)
    fin_output = await run_financial(fin_input, llm)
    print(f"  Flags: {fin_output.flags}")

    # Stage 2: Business Analyzer
    print("[Stage 2] Business Analyzer...")
    edinet = tools.get_edinet_data(code)
    news = tools.get_news(code, limit=5)

    # Build qualitative text from the 21 EDINET narrative sections.
    # Per-section caps keep the total under ~40K chars for the 20s analysis budget;
    # the most decision-relevant sections come first so even if the LLM truncates
    # mid-prompt the highest-signal info survives.
    #
    # Field mapping: see migrations/extract_edinet_narrative_full.py for what each
    # XBRL TextBlock contains.
    qualitative_text = ""
    if edinet:
        meta = edinet.get("metadata") if isinstance(edinet.get("metadata"), dict) else None
        if meta:
            sections = [
                # (label, metadata key, max_chars)
                ("事業の内容",                          "description",          3000),
                ("事業等のリスク",                       "risks",                8000),
                ("経営者の視点 (MD&A)",                 "mdna",                 8000),
                ("経営方針・経営環境・対処すべき課題",      "management_policy",    4000),
                ("セグメント情報 (narrative)",           "segments_narrative_ifrs", 3000),
                ("セグメント情報",                       "segments_narrative",   3000),
                ("経営上の重要な契約",                   "key_contracts",        2000),
                ("研究開発活動",                         "rd_activities",        2000),
                ("サステナビリティ",                     "sustainability",       3000),
                ("コーポレート・ガバナンスの概要",          "governance",           3000),
                ("配当政策",                             "dividend_policy",      1000),
                ("重要な後発事象",                       "subsequent_events",    1500),
            ]
            parts = []
            for label, key, cap in sections:
                v = meta.get(key) or ""
                if v and isinstance(v, str):
                    excerpt = v[:cap]
                    suffix = "…（省略）" if len(v) > cap else ""
                    parts.append(f"【{label}】\n{excerpt}{suffix}")
            qualitative_text = "\n\n".join(parts)
        # Fall back to raw PDF text only if metadata had nothing usable
        if not qualitative_text:
            qualitative_text = (edinet.get("text_content") or "")[:30000]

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
