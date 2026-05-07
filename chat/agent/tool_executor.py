"""Concurrent tool executor — port of dexter/src/agent/tool-executor.ts.

Partitions tool calls into batches of consecutive `concurrency_safe=True`
that run in parallel via asyncio.gather, with `concurrency_safe=False`
running solo. Yields agent events as tools execute.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from chat.agent.run_context import RunContext
from chat.agent.tools._shared import RegisteredTool
from chat.agent.types import (
    AgentEvent,
    ToolEndEvent,
    ToolErrorEvent,
    ToolLimitEvent,
    ToolStartEvent,
)


def _parse_args(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}
    return {}


async def _execute_one(
    tool: RegisteredTool,
    tool_call_id: str,
    args: dict,
    ctx: RunContext,
) -> AgentEvent:
    cid_start = ctx.citation_counter
    t0 = time.monotonic()
    try:
        result = await tool.execute(ctx.code, ctx.company_name, args, cid_start)
    except Exception as exc:  # noqa: BLE001
        return ToolErrorEvent(
            tool=tool.name,
            error=f"{type(exc).__name__}: {exc}",
            tool_call_id=tool_call_id,
        )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    citations = list(result.get("citations") or [])
    ctx.citation_counter += len(citations)

    return ToolEndEvent(
        tool=tool.name,
        args=args,
        summary_for_llm=result.get("summary_for_llm") or "",
        widget=result.get("widget"),
        citations=citations,
        duration_ms=elapsed_ms,
        tool_call_id=tool_call_id,
    )


def _partition(tool_uses: list[dict], tool_map: dict[str, RegisteredTool]) -> list[list[dict]]:
    batches: list[list[dict]] = []
    for tu in tool_uses:
        name = tu.get("name") or ""
        spec = tool_map.get(name)
        is_safe = bool(spec and spec.concurrency_safe)
        if batches and is_safe and all(tool_map.get(c.get("name") or "").concurrency_safe for c in batches[-1] if tool_map.get(c.get("name") or "")):
            batches[-1].append(tu)
        else:
            batches.append([tu])
    return batches


async def execute_tool_calls(
    tool_uses: list[dict],
    tool_map: dict[str, RegisteredTool],
    ctx: RunContext,
) -> AsyncIterator[AgentEvent]:
    """Yield events as tools execute.

    `tool_uses` is a list of dicts: {id, name, arguments_str (or args dict)}.
    """
    if not tool_uses:
        return

    batches = _partition(tool_uses, tool_map)

    for batch in batches:
        # Emit start events first, then run the batch.
        prepared: list[tuple[RegisteredTool | None, str, dict]] = []
        for tu in batch:
            name = tu.get("name") or ""
            tool_call_id = tu.get("id") or ""
            args = _parse_args(tu.get("arguments") or tu.get("input"))
            spec = tool_map.get(name)
            yield ToolStartEvent(tool=name, args=args, tool_call_id=tool_call_id)

            if spec is None:
                yield ToolErrorEvent(
                    tool=name,
                    error=f"Unknown tool: {name}",
                    tool_call_id=tool_call_id,
                )
                prepared.append((None, tool_call_id, args))
                continue

            check = ctx.scratchpad.can_call_tool(name, args)
            if check.warning:
                yield ToolLimitEvent(tool=name, warning=check.warning, blocked=False)
            ctx.scratchpad.record_call(name, args)
            prepared.append((spec, tool_call_id, args))

        # Run all known specs in this batch concurrently.
        coros = [
            _execute_one(spec, tcid, args, ctx)
            for (spec, tcid, args) in prepared
            if spec is not None
        ]
        if coros:
            results = await asyncio.gather(*coros)
            for ev in results:
                yield ev
