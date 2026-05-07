"""Memory recall — read agent_memos for the current company at session start.

Memory flush (writing new memos) is deferred — the chat thread itself is
already persisted in chat_messages, so the dexter "extract durable facts"
flow is lower-value here.
"""
from __future__ import annotations

import asyncio

from agents.data_layer.memo_store import get_memos_for_company


async def recall_memo_text(code: str, limit: int = 3) -> tuple[str, int]:
    """Return formatted memo digest + count for the given company.

    Empty string when nothing is found.
    """

    def _sync() -> tuple[str, int]:
        memos = get_memos_for_company(code, limit=limit)
        if not memos:
            return "", 0
        lines = []
        for m in memos:
            content = getattr(m, "content", None)
            text = getattr(content, "raw_text", "") if content else ""
            text = text.replace("\n", " ").strip()
            if not text:
                continue
            head = text[:240] + ("…" if len(text) > 240 else "")
            lines.append(f"- [{m.memo_type}] {head}")
        return "\n".join(lines), len(memos)

    return await asyncio.to_thread(_sync)
