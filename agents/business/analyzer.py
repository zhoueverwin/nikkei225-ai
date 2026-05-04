"""
Business Analyzer — Rapid Rating Stage 2.

Receives quantitative analysis (FinancialAnalyzerOutput) plus qualitative text
and recent news. Produces a 6-section business analysis with positive/negative
factor extraction.

Stateless agent function: no class state between calls.
"""

from __future__ import annotations

import re
from pathlib import Path

from agents.shared.llm_client import LLMClient
from agents.shared.types import (
    BusinessAnalyzerInput,
    BusinessAnalyzerOutput,
    LLMCallConfig,
    ReportSection,
    WeightedFactor,
)

_PROMPTS_DIR = Path(__file__).parent / "prompts"

# Section mapping: title -> section_type identifier
_SECTION_MAP = {
    "決算概要": "earnings_overview",
    "セグメント分析": "segment_analysis",
    "変動要因": "change_drivers",
    "経営環境": "business_environment",
    "経営者コメント": "management_commentary",
    "見通し評価": "outlook_assessment",
}


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    path = _PROMPTS_DIR / name
    return path.read_text(encoding="utf-8")


def _format_financial_analysis(fin_output) -> str:
    """Format FinancialAnalyzerOutput into a readable text block."""
    lines: list[str] = []
    for key, metric in fin_output.metrics.items():
        interp = f" ({metric.interpretation})" if metric.interpretation else ""
        lines.append(f"- {metric.name}: {metric.value} {metric.unit}{interp}")
    if not lines:
        lines.append("（計算済み指標なし）")
    return "\n".join(lines)


def _format_flags(flags: list[str]) -> str:
    """Format flag list for prompt injection."""
    if not flags:
        return "なし"
    return "\n".join(f"- {f}" for f in flags)


def _format_news(news: list[str]) -> str:
    """Format news headlines for prompt injection."""
    if not news:
        return "ニュース情報なし"
    return "\n".join(f"- {n}" for n in news)


def _build_user_prompt(input_data: BusinessAnalyzerInput) -> str:
    """Build the user prompt from input data and the template."""
    template = _load_template("user.md")
    fin = input_data.financial_output

    return template.format(
        company_name=fin.company_ticker,  # ticker doubles as name in context
        company_ticker=fin.company_ticker,
        fiscal_period=fin.fiscal_period,
        financial_analysis=_format_financial_analysis(fin),
        flags=_format_flags(fin.flags),
        qualitative_text=input_data.qualitative_text or "定性テキストなし",
        recent_news=_format_news(input_data.recent_news),
    )


def _parse_sections(text: str) -> list[ReportSection]:
    """Parse LLM response into 6 ReportSection objects.

    Looks for section headers matching the pattern:
        ## N. セクション名
    or just the section name on its own line.
    """
    sections: list[ReportSection] = []
    section_titles = list(_SECTION_MAP.keys())

    # Split by known section markers
    remaining = text
    for i, title in enumerate(section_titles):
        # Find this section's start
        markers = [
            f"## {i+1}. {title}",
            f"## {title}",
            f"### {i+1}. {title}",
            f"### {title}",
            f"{i+1}. {title}",
            f"**{i+1}. {title}**",
            f"**{title}**",
            title,
        ]
        found_pos = -1
        found_marker = ""
        for marker in markers:
            pos = remaining.find(marker)
            if pos != -1:
                if found_pos == -1 or pos < found_pos:
                    found_pos = pos
                    found_marker = marker
                    break

        if found_pos == -1:
            continue

        # Move past the marker
        content_start = found_pos + len(found_marker)

        # Find the next section's start (or end of text)
        next_pos = len(remaining)
        for j in range(i + 1, len(section_titles)):
            next_title = section_titles[j]
            next_markers = [
                f"## {j+1}. {next_title}",
                f"## {next_title}",
                f"### {j+1}. {next_title}",
                f"### {next_title}",
                f"{j+1}. {next_title}",
                f"**{j+1}. {next_title}**",
                f"**{next_title}**",
                next_title,
            ]
            for nm in next_markers:
                p = remaining.find(nm, content_start)
                if p != -1 and p < next_pos:
                    next_pos = p
                    break
            if next_pos < len(remaining):
                break

        # Also check for POSITIVE_FACTORS / NEGATIVE_FACTORS markers
        for stop_marker in ["POSITIVE_FACTORS", "NEGATIVE_FACTORS"]:
            p = remaining.find(stop_marker, content_start)
            if p != -1 and p < next_pos:
                next_pos = p

        content = remaining[content_start:next_pos].strip()
        section_type = _SECTION_MAP.get(title, "unknown")

        sections.append(
            ReportSection(
                title=title,
                content=content,
                section_type=section_type,
            )
        )

    return sections


_FACTOR_META_RE = re.compile(
    r"""^\[\s*
        weight\s*=\s*(?P<weight>[0-9]*\.?[0-9]+)   # weight=0.8
        \s*,\s*
        evidence\s*=\s*"(?P<evidence>[^"]*)"        # evidence="..."
        \s*\]\s*
        (?P<factor>.+)$                             # 残りのテキスト
    """,
    re.VERBOSE,
)


def _parse_one_factor_line(line: str) -> WeightedFactor:
    """Parse a single bullet line into a WeightedFactor.

    Expected format (new, from upgraded prompt):
        [weight=0.8, evidence="..."] ファクター説明

    Graceful fallback: if the meta prefix is missing (legacy LLM output or
    parse drift), return weight=0.5, evidence="" with the whole line as the
    factor text. This keeps the pipeline from crashing on imperfect LLM output.
    """
    m = _FACTOR_META_RE.match(line.strip())
    if m:
        try:
            w = float(m.group("weight"))
        except ValueError:
            w = 0.5
        w = max(0.0, min(1.0, w))
        return WeightedFactor(
            factor=m.group("factor").strip(),
            weight=w,
            evidence=m.group("evidence").strip(),
        )
    return WeightedFactor(factor=line.strip(), weight=0.5, evidence="")


def _parse_factors(text: str, marker: str) -> list[WeightedFactor]:
    """Extract weighted factor list following a marker (POSITIVE_FACTORS / NEGATIVE_FACTORS).

    Each bullet line is parsed via `_parse_one_factor_line` which extracts the
    `[weight=X, evidence="..."]` prefix when present.
    """
    factors: list[WeightedFactor] = []

    pos = text.find(marker)
    if pos == -1:
        return factors

    after = text[pos + len(marker):]
    if after.startswith(":"):
        after = after[1:]

    # Read until the sibling marker or end-of-text
    stop_markers = ["POSITIVE_FACTORS", "NEGATIVE_FACTORS"]
    end_pos = len(after)
    for sm in stop_markers:
        if sm == marker:
            continue
        p = after.find(sm)
        if p != -1 and p < end_pos:
            end_pos = p

    block = after[:end_pos]

    for raw in block.strip().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Strip bullet markers first — the prompt uses "- ", "* ", "・", or "N."
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        elif line.startswith("・"):
            line = line[1:].strip()
        else:
            line = re.sub(r"^\d+[\.\)]\s*", "", line).strip()
            if not line:
                continue
        factors.append(_parse_one_factor_line(line))

    return [f for f in factors if f.factor]


async def run(
    input_data: BusinessAnalyzerInput,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> BusinessAnalyzerOutput:
    """Business Analyzer agent — Stage 2 of Rapid Rating.

    Merges quantitative metrics with qualitative context to produce
    a 6-section analysis plus positive/negative factor lists.
    """
    system_prompt = _load_template("system.md")
    user_prompt = _build_user_prompt(input_data)

    response = await llm.call(user_prompt, system_prompt=system_prompt, config=config)
    raw = response.content

    # Parse sections
    sections = _parse_sections(raw)

    # If parsing found no sections, create a single fallback section
    if not sections:
        sections = [
            ReportSection(
                title="分析結果",
                content=raw,
                section_type="full_analysis",
            )
        ]

    # Parse factors
    positive_factors = _parse_factors(raw, "POSITIVE_FACTORS")
    negative_factors = _parse_factors(raw, "NEGATIVE_FACTORS")

    fin = input_data.financial_output

    return BusinessAnalyzerOutput(
        company_ticker=fin.company_ticker,
        fiscal_period=fin.fiscal_period,
        sections=sections,
        positive_factors=positive_factors,
        negative_factors=negative_factors,
        raw_analysis=raw,
    )
