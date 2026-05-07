"""Translate dexter-style AgentEvent → existing SSE block format consumed by
the React frontend (status / tool_call / tool_result / citation / widget /
text / error). Only place where the two vocabularies meet.
"""
from __future__ import annotations

from typing import Iterator

from chat.agent.types import (
    AgentEvent,
    DoneEvent,
    MemoryRecalledEvent,
    MicrocompactEvent,
    StreamProgressEvent,
    ThinkingEvent,
    ToolEndEvent,
    ToolErrorEvent,
    ToolLimitEvent,
    ToolStartEvent,
)


def translate(event: AgentEvent) -> Iterator[dict]:
    """Yield zero or more SSE block dicts for one AgentEvent.

    The SSE block format is the existing on-the-wire shape the React
    frontend already understands; we don't change it.
    """
    if isinstance(event, ThinkingEvent):
        yield {"type": "status", "text": event.message}
        return

    if isinstance(event, MemoryRecalledEvent):
        if event.memo_count:
            yield {"type": "status", "text": f"過去メモを{event.memo_count}件参照"}
        return

    if isinstance(event, MicrocompactEvent):
        if event.cleared:
            yield {"type": "status", "text": f"古いツール結果を圧縮（{event.cleared}件）"}
        return

    if isinstance(event, StreamProgressEvent):
        if event.text_delta:
            yield {"type": "text", "text": event.text_delta}
        return

    if isinstance(event, ToolStartEvent):
        yield {
            "type": "tool_call",
            "id": event.tool_call_id,
            "tool": event.tool,
            "args": event.args,
        }
        return

    if isinstance(event, ToolEndEvent):
        summary = (event.summary_for_llm or "")[:320]
        rows = 0
        widget = event.widget
        if widget and isinstance(widget, dict):
            wdata = widget.get("data") or {}
            if isinstance(wdata.get("rows"), list):
                rows = len(wdata["rows"])
        yield {
            "type": "tool_result",
            "id": event.tool_call_id,
            "summary": summary,
            "row_count": rows,
            "ms": event.duration_ms,
        }
        for cite in event.citations or []:
            yield {"type": "citation", **cite}
        if widget:
            yield {"type": "widget", **widget}
        return

    if isinstance(event, ToolErrorEvent):
        yield {
            "type": "tool_result",
            "id": event.tool_call_id,
            "summary": f"エラー: {event.error}",
            "row_count": 0,
            "ms": 0,
        }
        return

    if isinstance(event, ToolLimitEvent):
        if event.warning:
            yield {"type": "status", "text": f"⚠ {event.warning}"}
        return

    if isinstance(event, DoneEvent):
        return
