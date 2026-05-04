"""
Report Planner — designs the structure of a deep research report.

Given a research query and accumulated findings from Analysis Units, asks the LLM
to create an optimal section layout. Returns a list of section plans that the
writer module can execute independently.

Stateless agent function.
"""

from __future__ import annotations

import re
from pathlib import Path

from agents.shared.types import AnalysisUnitOutput, LLMCallConfig, ResearchQuery
from agents.shared.llm_client import LLMClient

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    return (_PROMPTS_DIR / name).read_text(encoding="utf-8")


def _format_findings_summary(findings: list[AnalysisUnitOutput]) -> str:
    """Format findings into a compact summary for prompt injection."""
    if not findings:
        return "(No findings available)"

    lines: list[str] = []
    for i, f in enumerate(findings):
        themes = ", ".join(f.themes_identified) if f.themes_identified else "N/A"
        # Truncate to keep within token budget
        snippet = f.findings[:300] if f.findings else "(empty)"
        lines.append(
            f"### Finding [{i}] (confidence: {f.confidence})\n"
            f"Themes: {themes}\n"
            f"{snippet}\n"
        )
    return "\n".join(lines)


def _parse_section_plans(text: str) -> list[dict]:
    """Parse SECTION/BRIEF/FINDINGS blocks from LLM response.

    Expected format:
        SECTION: [title]
        BRIEF: [description]
        FINDINGS: [comma-separated indices]
    """
    plans: list[dict] = []

    # Split by SECTION: markers
    blocks = re.split(r"(?=SECTION:)", text)

    for block in blocks:
        block = block.strip()
        if not block.startswith("SECTION:"):
            continue

        title_match = re.search(r"SECTION:\s*(.+)", block)
        if not title_match:
            continue
        title = title_match.group(1).strip()

        brief_match = re.search(r"BRIEF:\s*(.+)", block)
        brief = brief_match.group(1).strip() if brief_match else ""

        findings_match = re.search(r"FINDINGS:\s*(.+)", block)
        relevant_findings: list[int] = []
        if findings_match:
            raw = findings_match.group(1).strip()
            for part in raw.split(","):
                part = part.strip()
                try:
                    relevant_findings.append(int(part))
                except ValueError:
                    continue

        plans.append({
            "title": title,
            "brief": brief,
            "relevant_findings": relevant_findings,
        })

    return plans


async def plan_report(
    query: ResearchQuery,
    findings: list[AnalysisUnitOutput],
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> list[dict]:
    """Plan report structure from research findings.

    Args:
        query: The original research query.
        findings: Accumulated findings from Analysis Units.
        llm: LLM client instance.
        config: Optional LLM call configuration.

    Returns:
        List of section plan dicts, each with:
        - title (str): Section title in Japanese
        - brief (str): What the section covers
        - relevant_findings (list[int]): Indices into the findings list
    """
    template = _load_template("planner.md")

    companies = ", ".join(query.target_companies) if query.target_companies else "N/A"
    prompt = template.format(
        query_text=query.query_text,
        target_companies=companies,
        findings_summary=_format_findings_summary(findings),
    )

    print("[Report Planner] Planning report structure...")
    response = await llm.call(prompt, config=config)

    plans = _parse_section_plans(response.content)

    # Fallback: if parsing produced nothing, create a single catch-all section
    if not plans:
        plans = [
            {
                "title": "分析結果",
                "brief": query.query_text,
                "relevant_findings": list(range(len(findings))),
            }
        ]
        print("[Report Planner] Fallback: single-section plan")
    else:
        print(f"[Report Planner] Planned {len(plans)} sections")

    return plans
