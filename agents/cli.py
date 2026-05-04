"""
FinAgent CLI — local testing entry point.

Usage:
    python -m agents.cli rapid-rating --code 9984
    python -m agents.cli deep-research --code 9984 --query "OpenAI投資の持続性"
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure project root is on sys.path
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def main():
    parser = argparse.ArgumentParser(description="FinAgent CLI")
    sub = parser.add_subparsers(dest="command")

    # Rapid Rating subcommand
    rr = sub.add_parser("rapid-rating", help="Run Rapid Rating pipeline")
    rr.add_argument("--code", required=True, help="Company ticker code (e.g. 9984)")

    # Deep Research subcommand
    dr = sub.add_parser("deep-research", help="Run Deep Research pipeline")
    dr.add_argument("--code", required=True, help="Company ticker code (e.g. 9984)")
    dr.add_argument("--query", required=True, help="Research query in Japanese")

    args = parser.parse_args()

    if args.command == "rapid-rating":
        from agents.rapid_rating.pipeline import run_rapid_rating

        result = asyncio.run(run_rapid_rating(args.code))
        print("\n" + "=" * 60)
        print(f"RATING: {result.rating}")
        print(f"CONFIDENCE: {result.confidence}")
        print(f"EXPLANATION: {result.rating_explanation}")
        print("=" * 60)

    elif args.command == "deep-research":
        from agents.research.macro_agent import run as run_research
        from agents.research.memo_generator import generate_memo, save_research_memo
        from agents.report.planner import plan_report
        from agents.report.writer import write_section
        from agents.report.editor import edit_report
        from agents.shared.types import ResearchQuery
        from agents.shared.llm_client import LLMClient
        from agents.data_layer.tools import Tools
        from agents.data_layer import memo_store

        query = ResearchQuery(
            query_text=args.query,
            target_companies=[args.code],
        )
        tools = Tools()
        llm = LLMClient()

        print(f"[Deep Research] {args.query} for {args.code}")

        # Phase 1: Macro-Agent research loop
        findings = asyncio.run(run_research(query, tools, memo_store, llm))
        print(f"  Findings: {len(findings)}")

        # Save research memo (cross-feed for future runs)
        if findings:
            research_memo = generate_memo(
                company=args.code,
                fiscal_period="",
                findings=findings,
                query=args.query,
            )
            save_research_memo(research_memo)
            print(f"  Research memo saved: {research_memo.id}")

        # Phase 2: Report generation
        plan = asyncio.run(plan_report(query, findings, llm))
        print(f"  Report sections: {len(plan)}")

        # Write sections in parallel — independent work, big latency win
        async def _write_all():
            return await asyncio.gather(*[write_section(p, findings, llm) for p in plan])
        sections = list(asyncio.run(_write_all()))

        report = asyncio.run(edit_report(sections, query, llm))

        # Output final report
        print("\n" + "=" * 60)
        print(report.title)
        print("=" * 60)
        print(report.executive_summary)
        for s in report.sections:
            print(f"\n## {s.title}")
            print(s.content)

    else:
        parser.print_help()


if __name__ == "__main__":
    main()
