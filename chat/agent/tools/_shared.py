"""Shared tool primitives — RegisteredTool dataclass, ToolResult, citation helper."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, TypedDict


class Citation(TypedDict):
    id: int
    source_type: str
    title: str
    url: str
    pdf_url: Optional[str]
    date: Optional[str]


class ToolResult(TypedDict):
    summary_for_llm: str
    widget: Optional[dict]
    citations: list[Citation]


# Tool execute signature: async (code, company_name, args, cid_start) -> ToolResult
ToolExecute = Callable[[str, str, dict, int], Awaitable[ToolResult]]


@dataclass(frozen=True)
class RegisteredTool:
    name: str
    description: str
    compact_description: str
    input_schema: dict
    execute: ToolExecute
    concurrency_safe: bool = True
    issues_citations: bool = False
    requires_approval: bool = False


def cite(
    cid: int,
    *,
    source_type: str,
    title: str,
    url: str,
    pdf_url: Optional[str] = None,
    date: Optional[str] = None,
) -> Citation:
    return {
        "id": cid,
        "source_type": source_type,
        "title": title or "",
        "url": url or "",
        "pdf_url": pdf_url,
        "date": date,
    }


def empty_result(message: str) -> ToolResult:
    return {"summary_for_llm": message, "widget": None, "citations": []}
