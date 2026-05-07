"""Eval runner CLI.

Run modes:
    python -m chat.agent.evals.run                  # full run
    python -m chat.agent.evals.run --sample 3       # random 3 questions
    python -m chat.agent.evals.run --id sony_eps    # single question
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import sys
from datetime import datetime
from pathlib import Path

from chat.agent import run as run_agent
from chat.agent.evals.judge import judge
from chat.agent.types import (
    AgentConfig,
    DoneEvent,
    StreamProgressEvent,
    ToolStartEvent,
)


_HERE = Path(__file__).resolve().parent
_DATASET = _HERE / "dataset.json"
_RESULTS = _HERE / "results"


def _load_dataset() -> list[dict]:
    with open(_DATASET, "r", encoding="utf-8") as f:
        return json.load(f)


async def _run_one(case: dict) -> dict:
    cfg = AgentConfig(
        model="deepseek-chat",
        max_iterations=5,
        tier="pro",
        memory_enabled=False,
        company_context={
            "code": case["code"],
            "name": case["company_name"],
            "sector": case.get("sector"),
            "baseline": case.get("baseline", ""),
        },
    )

    answer_chunks: list[str] = []
    tools_called: list[str] = []
    duration_ms = 0
    iterations = 0

    async for ev in run_agent(user_message=case["question"], history=[], config=cfg):
        if isinstance(ev, StreamProgressEvent):
            if ev.text_delta:
                answer_chunks.append(ev.text_delta)
        elif isinstance(ev, ToolStartEvent):
            tools_called.append(ev.tool)
        elif isinstance(ev, DoneEvent):
            duration_ms = ev.duration_ms
            iterations = ev.iterations

    answer = "".join(answer_chunks)

    j = await judge(
        question=case["question"],
        answer=answer,
        expected_facts=case.get("expected_facts") or [],
        must_not_say=case.get("must_not_say") or [],
    )

    must_call = case.get("must_call_tool")
    tool_assertion_ok = (must_call is None) or (must_call in tools_called)

    final_score = 1 if (j.score == 1 and tool_assertion_ok) else 0

    return {
        "id": case["id"],
        "question": case["question"],
        "score": final_score,
        "judge_score": j.score,
        "tool_assertion_ok": tool_assertion_ok,
        "must_call": must_call or "",
        "tools_called": ",".join(tools_called),
        "missing_facts": "; ".join(j.missing_facts),
        "violations": "; ".join(j.violations),
        "iterations": iterations,
        "duration_ms": duration_ms,
        "notes": j.notes,
        "answer_head": answer[:240],
    }


async def main_async(args: argparse.Namespace) -> int:
    cases = _load_dataset()
    if args.id:
        cases = [c for c in cases if c["id"] == args.id]
        if not cases:
            print(f"No case with id={args.id!r}", file=sys.stderr)
            return 2
    elif args.sample and args.sample < len(cases):
        cases = random.sample(cases, args.sample)

    print(f"Running {len(cases)} eval case(s)…")
    results = []
    for i, case in enumerate(cases, 1):
        print(f"\n[{i}/{len(cases)}] {case['id']}: {case['question'][:80]}")
        try:
            r = await _run_one(case)
        except Exception as exc:  # noqa: BLE001
            r = {
                "id": case["id"], "question": case["question"], "score": 0,
                "judge_score": 0, "tool_assertion_ok": False,
                "must_call": case.get("must_call_tool") or "",
                "tools_called": "", "missing_facts": "",
                "violations": "", "iterations": 0, "duration_ms": 0,
                "notes": f"runtime error: {type(exc).__name__}: {exc}",
                "answer_head": "",
            }
        results.append(r)
        marker = "✓" if r["score"] == 1 else "✗"
        print(f"  {marker} score={r['score']}  tools={r['tools_called'] or '(none)'}  ms={r['duration_ms']}")
        if r["score"] == 0:
            if r["missing_facts"]:
                print(f"    missing: {r['missing_facts']}")
            if r["violations"]:
                print(f"    violations: {r['violations']}")

    # Write CSV
    _RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    out = _RESULTS / f"eval_{stamp}.csv"
    fieldnames = [
        "id", "score", "judge_score", "tool_assertion_ok", "must_call",
        "tools_called", "iterations", "duration_ms",
        "missing_facts", "violations", "notes", "question", "answer_head",
    ]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in results:
            w.writerow({k: r.get(k, "") for k in fieldnames})

    passed = sum(1 for r in results if r["score"] == 1)
    pct = 100 * passed / len(results) if results else 0
    print(f"\n=== {passed}/{len(results)} passed ({pct:.0f}%) ===")
    print(f"CSV: {out}")
    return 0 if passed == len(results) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, help="Random N from dataset")
    parser.add_argument("--id", type=str, help="Run a single case by id")
    args = parser.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
