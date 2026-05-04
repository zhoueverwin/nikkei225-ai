"""
Macro-Agent — THINK -> ASSIGN -> CHECK orchestrator for Deep Research.

Runs an iterative loop that:
1. THINK: reviews accumulated findings, identifies gaps and new angles
2. ASSIGN: creates focused sub-tasks for Analysis Units
3. CHECK: evaluates whether the research question is adequately covered

Loop terminates when: (a) coverage is sufficient, or (b) max iterations reached.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from uuid import uuid4

from agents.research import analysis_unit, icl_engine
from agents.shared.config import MAX_MACRO_ITERATIONS
from agents.shared.llm_client import LLMClient
from agents.shared.types import (
    AnalysisTask,
    AnalysisUnitOutput,
    LLMCallConfig,
    MacroAgentState,
    ResearchQuery,
)


# ---------------------------------------------------------------------------
# Prompt helpers
# ---------------------------------------------------------------------------

_PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


def _load_template(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    path = _PROMPT_DIR / name
    return path.read_text(encoding="utf-8")


def load_think_template(
    query: str,
    findings_so_far: str,
    themes: list[str],
    institutional_knowledge: str,
    iteration: int,
) -> str:
    """Load prompts/think.md and fill in template variables.

    Args:
        query: The research question text.
        findings_so_far: Formatted accumulated findings.
        themes: List of identified theme strings.
        institutional_knowledge: Formatted ICL memo section.
        iteration: Current iteration number.

    Returns:
        Filled prompt string ready for LLM call.
    """
    template = _load_template("think.md")
    themes_str = ", ".join(themes) if themes else "(none yet)"
    return template.format(
        query=query,
        findings_so_far=findings_so_far if findings_so_far else "(no findings yet)",
        themes=themes_str,
        institutional_knowledge=institutional_knowledge,
        iteration=iteration,
    )


def format_findings(findings: list[AnalysisUnitOutput]) -> str:
    """Format a list of AnalysisUnitOutput as readable text for the THINK prompt.

    Args:
        findings: List of analysis outputs accumulated so far.

    Returns:
        Formatted multi-line string summarizing each finding.
    """
    if not findings:
        return "(no findings yet)"

    blocks: list[str] = []
    for i, f in enumerate(findings, start=1):
        themes_str = ", ".join(f.themes_identified) if f.themes_identified else "N/A"
        block = (
            f"### Finding {i} (confidence: {f.confidence:.1f})\n"
            f"Themes: {themes_str}\n"
            f"{f.findings}\n"
        )
        blocks.append(block)
    return "\n".join(blocks)


def parse_assigned_tasks(text: str, company: str | None = None) -> list[AnalysisTask]:
    """Parse LLM output from the THINK phase to extract AnalysisTask objects.

    Expected format in the LLM response:
        TASK: [task description]
        COMPANY: [company code or "all"]
        FOCUS: [comma-separated focus areas]

    Multiple tasks can appear sequentially. Each TASK line starts a new task.

    Args:
        text: Raw LLM response from the THINK phase.
        company: Default company code if COMPANY line is missing or "all".

    Returns:
        List of AnalysisTask objects.
    """
    tasks: list[AnalysisTask] = []

    # Split the text into task blocks using TASK: as delimiter
    task_blocks = re.split(r"(?=TASK:)", text)

    for block in task_blocks:
        block = block.strip()
        if not block.startswith("TASK:"):
            continue

        # Extract task description
        task_match = re.search(r"TASK:\s*(.+)", block)
        if not task_match:
            continue
        description = task_match.group(1).strip()

        # Extract company
        company_match = re.search(r"COMPANY:\s*(.+)", block)
        task_company = company  # default
        if company_match:
            raw_company = company_match.group(1).strip().strip('"').strip("'")
            if raw_company.lower() != "all" and raw_company:
                task_company = raw_company

        # Extract focus areas
        focus_match = re.search(r"FOCUS:\s*(.+)", block)
        focus_areas: list[str] = []
        if focus_match:
            raw_focus = focus_match.group(1).strip()
            focus_areas = [f.strip() for f in raw_focus.split(",") if f.strip()]

        tasks.append(
            AnalysisTask(
                task_id=str(uuid4()),
                description=description,
                target_company=task_company,
                focus_areas=focus_areas,
            )
        )

    return tasks


# ---------------------------------------------------------------------------
# Agent entry point
# ---------------------------------------------------------------------------

async def run(
    query: ResearchQuery,
    tools,
    memo_store,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> list[AnalysisUnitOutput]:
    """Run the Macro-Agent THINK -> ASSIGN -> CHECK loop.

    Args:
        query: The research query with target companies and depth.
        tools: Tools instance (for data access, unused directly here but
               kept for interface consistency with the build plan).
        memo_store: Memo store (unused directly — ICL engine accesses it).
        llm: LLM client instance.
        config: Optional LLM call configuration.

    Returns:
        List of all accumulated AnalysisUnitOutput findings.
    """
    state = MacroAgentState(
        query=query,
        iteration=0,
        accumulated_findings=[],
        identified_themes=[],
        coverage_assessment="",
        status="thinking",
    )

    # Determine the primary target company
    company = query.target_companies[0] if query.target_companies else None

    # Retrieve institutional knowledge (past memos) for context
    icl = icl_engine.get_institutional_knowledge(query.query_text, company=company)
    if icl:
        print(f"  [Macro-Agent] Retrieved institutional knowledge ({len(icl)} chars)")
    else:
        print("  [Macro-Agent] No prior institutional knowledge found")

    for i in range(MAX_MACRO_ITERATIONS):
        state.iteration = i
        state.status = "thinking"
        print(f"  [Macro-Agent] Iteration {i + 1}/{MAX_MACRO_ITERATIONS} \u2014 THINK")

        # THINK: review findings, identify gaps, decide next steps
        think_prompt = load_think_template(
            query=query.query_text,
            findings_so_far=format_findings(state.accumulated_findings),
            themes=state.identified_themes,
            institutional_knowledge=icl,
            iteration=i,
        )
        think_result = await llm.call(think_prompt, config=config)

        # CHECK: if the LLM says coverage is sufficient, stop
        content_upper = think_result.content.upper()
        if "SUFFICIENT" in content_upper or "COMPLETE" in content_upper:
            state.status = "complete"
            print(f"  [Macro-Agent] Research complete at iteration {i + 1}")
            break

        # ASSIGN: parse tasks from the THINK response
        tasks = parse_assigned_tasks(think_result.content, company)
        state.status = "assigning"

        if not tasks:
            # LLM didn't produce parseable tasks — treat as complete
            print(f"  [Macro-Agent] No tasks parsed, treating as complete at iteration {i + 1}")
            state.status = "complete"
            break

        print(f"  [Macro-Agent] Assigned {len(tasks)} tasks (running in parallel)")

        # Execute all analysis units for this iteration in PARALLEL.
        # They are independent within an iteration — only ACROSS iterations is
        # there a data dependency (iter N+1 THINK reads iter N findings).
        # Before: 3 tasks × 30s serial = 90s per iteration. After: ~30s.
        for task in tasks:
            print(f"  [Macro-Agent] Queuing analysis unit: {task.description[:50]}...")
        new_findings = await asyncio.gather(
            *[analysis_unit.run(task, llm, config) for task in tasks]
        )
        for finding in new_findings:
            state.accumulated_findings.append(finding)
            for theme in finding.themes_identified:
                if theme not in state.identified_themes:
                    state.identified_themes.append(theme)

    if state.status != "complete":
        print(f"  [Macro-Agent] Max iterations ({MAX_MACRO_ITERATIONS}) reached")

    print(
        f"  [Macro-Agent] Total findings: {len(state.accumulated_findings)}, "
        f"Themes: {state.identified_themes}"
    )

    return state.accumulated_findings
