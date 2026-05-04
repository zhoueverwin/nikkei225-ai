"""
Report Section Writer — writes individual sections of a deep research report.

Takes a section plan (title, brief, relevant finding indices) and the full
findings list, extracts the relevant data, and asks the LLM to write a
professional Japanese section.

Stateless agent function.
"""

from __future__ import annotations

from pathlib import Path

from agents.shared.types import AnalysisUnitOutput, LLMCallConfig, ReportSection
from agents.shared.llm_client import LLMClient

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    return (_PROMPTS_DIR / name).read_text(encoding="utf-8")


def _format_relevant_findings(
    findings: list[AnalysisUnitOutput],
    indices: list[int],
) -> str:
    """Extract and format the findings at the given indices."""
    parts: list[str] = []
    for idx in indices:
        if 0 <= idx < len(findings):
            f = findings[idx]
            themes = ", ".join(f.themes_identified) if f.themes_identified else ""
            parts.append(
                f"--- Finding [{idx}] (confidence: {f.confidence}) ---\n"
                f"Themes: {themes}\n"
                f"{f.findings}\n"
            )

    if not parts:
        # If no valid indices, include all findings as context
        for idx, f in enumerate(findings):
            parts.append(
                f"--- Finding [{idx}] (confidence: {f.confidence}) ---\n"
                f"{f.findings[:500]}\n"
            )

    return "\n".join(parts)


async def write_section(
    section_plan: dict,
    findings: list[AnalysisUnitOutput],
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> ReportSection:
    """Write one report section based on plan and relevant findings.

    Args:
        section_plan: Dict with keys: title, brief, relevant_findings (indices).
        findings: Full list of AnalysisUnitOutput from research.
        llm: LLM client instance.
        config: Optional LLM call configuration.

    Returns:
        ReportSection with title, content, and section_type.
    """
    title = section_plan.get("title", "無題")
    brief = section_plan.get("brief", "")
    indices = section_plan.get("relevant_findings", [])

    template = _load_template("writer.md")

    prompt = template.format(
        section_title=title,
        section_brief=brief,
        relevant_findings=_format_relevant_findings(findings, indices),
    )

    print(f"[Report Writer] Writing section: {title}")
    response = await llm.call(prompt, config=config)

    # Clean up any accidental markdown headers in the response
    content = response.content.strip()

    return ReportSection(
        title=title,
        content=content,
        section_type="research",
    )
