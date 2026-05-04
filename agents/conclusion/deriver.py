"""
Conclusion Deriver — Rapid Rating Stage 3.

Receives BusinessAnalyzerOutput (6-section analysis + factors) and produces
a final POSITIVE/NEGATIVE rating with weighted factors and confidence score.

Stateless agent function: no class state between calls.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from agents.shared.llm_client import LLMClient
from agents.shared.types import (
    ConclusionInput,
    ConclusionOutput,
    LLMCallConfig,
    WeightedFactor,
)

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    path = _PROMPTS_DIR / name
    return path.read_text(encoding="utf-8")


def _format_business_analysis(biz_output) -> str:
    """Format BusinessAnalyzerOutput sections into readable text."""
    lines: list[str] = []
    for section in biz_output.sections:
        lines.append(f"## {section.title}")
        lines.append(section.content)
        lines.append("")
    return "\n".join(lines) if lines else "（分析セクションなし）"


def _format_factor_list(factors: list) -> str:
    """Format a list of WeightedFactor objects for prompt injection.

    Each factor is rendered as:
        - [weight=0.8] factor_text
          evidence: "..."
    so the LLM sees weight + evidence inline and does NOT re-weight them.
    Accepts bare strings too (legacy records) for graceful degradation.
    """
    if not factors:
        return "なし"
    lines: list[str] = []
    for f in factors:
        if hasattr(f, "factor"):  # WeightedFactor
            lines.append(f'- [weight={f.weight:.2f}] {f.factor}')
            if f.evidence:
                lines.append(f'  evidence: "{f.evidence}"')
        else:  # legacy str
            lines.append(f"- {f}")
    return "\n".join(lines)


def _build_user_prompt(input_data: ConclusionInput) -> str:
    """Build the user prompt from ConclusionInput and the template."""
    template = _load_template("user.md")
    biz = input_data.business_output

    return template.format(
        company_ticker=biz.company_ticker,
        fiscal_period=biz.fiscal_period,
        business_analysis=_format_business_analysis(biz),
        positive_factors=_format_factor_list(biz.positive_factors),
        negative_factors=_format_factor_list(biz.negative_factors),
    )


def _extract_json(text: str) -> dict | None:
    """Try to extract a JSON object from LLM response text.

    Handles cases where the LLM wraps JSON in markdown code blocks.
    """
    # Try direct parse first
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        pass

    # Try extracting from markdown code block
    patterns = [
        r"```json\s*\n?(.*?)```",
        r"```\s*\n?(.*?)```",
        r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.DOTALL)
        if match:
            candidate = match.group(1) if match.lastindex else match.group(0)
            try:
                return json.loads(candidate.strip())
            except json.JSONDecodeError:
                continue

    return None


def _parse_weighted_factors(raw_list: list) -> list[WeightedFactor]:
    """Parse a list of factor dicts from the LLM response into WeightedFactor objects."""
    factors: list[WeightedFactor] = []
    for item in raw_list:
        if isinstance(item, dict):
            factors.append(
                WeightedFactor(
                    factor=str(item.get("factor", "")),
                    weight=float(item.get("weight", 0.5)),
                    evidence=str(item.get("evidence", "")),
                )
            )
        elif isinstance(item, str):
            factors.append(WeightedFactor(factor=item, weight=0.5, evidence=""))
    return factors


_VALID_RATINGS = (
    "POSITIVE",
    "SLIGHTLY_POSITIVE",
    "MIXED",
    "SLIGHTLY_NEGATIVE",
    "NEGATIVE",
)


def _coerce_rating(raw: str) -> str:
    """Map a raw rating string to one of the 5 valid values.

    Handles common LLM drift (e.g. "slightly positive" with spaces, "neutral").
    Falls back to MIXED instead of NEGATIVE — MIXED is the honest default when
    the signal is unclear, not a pessimistic guess.
    """
    s = raw.upper().strip().replace(" ", "_").replace("-", "_")
    if s in _VALID_RATINGS:
        return s
    # Common variants
    if "SLIGHT" in s and "POS" in s:
        return "SLIGHTLY_POSITIVE"
    if "SLIGHT" in s and "NEG" in s:
        return "SLIGHTLY_NEGATIVE"
    if s in ("NEUTRAL", "NEUTRAL/MIXED", "BALANCED"):
        return "MIXED"
    if s == "POSITIVE" or ("POS" in s and "NEG" not in s):
        return "POSITIVE"
    if s == "NEGATIVE" or ("NEG" in s and "POS" not in s):
        return "NEGATIVE"
    return "MIXED"


def _fallback_parse(text: str, company_ticker: str, fiscal_period: str) -> ConclusionOutput:
    """Best-effort parsing when JSON extraction fails.

    Defaults to MIXED (not NEGATIVE) — honest uncertainty beats a pessimistic guess.
    """
    rating = _coerce_rating(text[:200]) if text else "MIXED"

    return ConclusionOutput(
        company_ticker=company_ticker,
        fiscal_period=fiscal_period,
        rating=rating,
        rating_explanation=text[:500] if text else "JSON解析に失敗しました",
        positive_factors=[],
        negative_factors=[],
        confidence=0.25,  # Low confidence for fallback
    )


async def run(
    input_data: ConclusionInput,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> ConclusionOutput:
    """Conclusion Deriver agent — Stage 3 of Rapid Rating.

    Weights all positive/negative factors and produces a final
    POSITIVE or NEGATIVE rating with confidence score.
    """
    system_prompt = _load_template("system.md")
    user_prompt = _build_user_prompt(input_data)

    response = await llm.call(user_prompt, system_prompt=system_prompt, config=config)
    raw = response.content

    biz = input_data.business_output

    # Parse JSON response
    parsed = _extract_json(raw)

    if parsed is None:
        return _fallback_parse(raw, biz.company_ticker, biz.fiscal_period)

    # Extract rating — coerce to one of the 5 valid values
    raw_rating = _coerce_rating(str(parsed.get("rating", "")))

    # Extract weighted factors
    positive_factors = _parse_weighted_factors(parsed.get("positive_factors", []))
    negative_factors = _parse_weighted_factors(parsed.get("negative_factors", []))

    # Extract confidence, clamped to [0.0, 1.0]
    raw_confidence = parsed.get("confidence", 0.5)
    try:
        confidence = max(0.0, min(1.0, float(raw_confidence)))
    except (TypeError, ValueError):
        confidence = 0.5

    return ConclusionOutput(
        company_ticker=biz.company_ticker,
        fiscal_period=biz.fiscal_period,
        rating=raw_rating,
        rating_explanation=str(parsed.get("rating_explanation", "")),
        positive_factors=positive_factors,
        negative_factors=negative_factors,
        confidence=confidence,
    )
