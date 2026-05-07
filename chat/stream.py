"""Thin adapter — wires the dexter-style chat agent (chat.agent.run) into
the existing FastAPI SSE protocol consumed by the React frontend.

Public surface (kept identical to the original implementation so server.py
needs no changes):

    run_chat_stream(*, api_key, code, company_name, sector, baseline_context,
                    tier, history, user_message)
        async generator yielding (sse_line, None) per SSE block, then
        (None, LoopState) sentinel for persistence.

`api_key` is now ignored — the agent reads DEEPSEEK_API_KEY from config.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import AsyncIterator

from auth.tiers import CHAT_TOOL_ITERATIONS, Tier
from chat.agent import run as run_agent
from chat.agent.event_translator import translate
from chat.agent.types import (
    AgentConfig,
    DoneEvent,
    Message,
    StreamProgressEvent,
    ToolEndEvent,
    ToolStartEvent,
)


# Frontend-visible model label (server.py persists this in chat_messages.model).
# Imported by server.py as `MODEL`.
MODEL = "deepseek-chat"
EVENT_TYPES = (
    "status", "tool_call", "tool_result", "widget",
    "citation", "text", "suggestions", "context_note", "error",
)


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@dataclass
class LoopState:
    """State persisted to chat_messages.blocks JSONB at the end of a turn.

    Matches the shape the legacy run_chat_stream returned, so server.py's
    persistence path keeps working unchanged.
    """
    code: str
    company_name: str
    tier: Tier
    max_iterations: int
    blocks: list[dict] = field(default_factory=list)
    text_buffer: str = ""
    citation_counter: int = 1
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    tool_calls_made: int = 0


async def run_chat_stream(
    *,
    api_key: str,  # ignored; kept for backward-compatible signature
    code: str,
    company_name: str,
    sector: str | None,
    baseline_context: str,
    tier: Tier,
    history: list[dict],
    user_message: str,
) -> AsyncIterator[tuple[str | None, LoopState | None]]:
    """Async generator: yields (sse_line, None) and a final (None, state) sentinel."""
    state = LoopState(
        code=code,
        company_name=company_name,
        tier=tier,
        max_iterations=CHAT_TOOL_ITERATIONS.get(tier, 0),
    )

    config = AgentConfig(
        model=MODEL,
        model_provider="deepseek",
        max_iterations=state.max_iterations,
        channel="web_chat",
        memory_enabled=True,
        tier=tier,
        company_context={
            "code": code,
            "name": company_name,
            "sector": sector,
            "baseline": baseline_context or "",
        },
    )

    history_msgs: list[Message] = []
    for h in history or []:
        if isinstance(h, dict) and h.get("role") in ("user", "assistant", "system"):
            content = h.get("content")
            if isinstance(content, str):
                history_msgs.append(Message(role=h["role"], content=content))

    try:
        async for ev in run_agent(user_message=user_message, history=history_msgs, config=config):
            if isinstance(ev, ToolStartEvent):
                state.tool_calls_made += 1

            for block in translate(ev):
                btype = block.get("type")
                if btype == "text":
                    state.text_buffer += block.get("text", "")
                if btype != "text" or block.get("text"):
                    state.blocks.append(block)
                    yield _sse(block), None

            if isinstance(ev, ToolEndEvent):
                state.citation_counter += len(ev.citations or [])

            if isinstance(ev, DoneEvent):
                if ev.token_usage:
                    state.total_input_tokens += ev.token_usage.input_tokens
                    state.total_output_tokens += ev.token_usage.output_tokens
    except Exception as exc:  # noqa: BLE001
        err = {"type": "error", "text": f"内部エラー: {type(exc).__name__}: {exc}"}
        state.blocks.append(err)
        yield _sse(err), None

    yield None, state
