"""
Analysis Unit — focused sub-agent for the Deep Research track.

Receives a single AnalysisTask from the Macro-Agent, selects relevant documents
from the catalog, analyzes them, and returns structured findings.

Pattern: SELECT docs -> ANALYZE -> RETURN findings.
"""

from __future__ import annotations

import re
from pathlib import Path

from agents.data_layer import catalog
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

    # 2. Load prompt template
    template = _load_prompt_template("analysis_unit.md")

    # 3. Build prompt with task details
    focus_str = ", ".join(task.focus_areas) if task.focus_areas else "general analysis"
    prompt = template.format(
        catalog_listing=listing,
        task_description=task.description,
        focus_areas=focus_str,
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
