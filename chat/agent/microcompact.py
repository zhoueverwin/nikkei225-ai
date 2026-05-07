"""Per-turn context cleanup — port of dexter/src/agent/microcompact.ts.

Strips old `tool` message content (replacing with a sentinel) once enough
tool messages have accumulated. Keeps the most recent KEEP_RECENT verbatim.
"""
from __future__ import annotations

from chat.agent.token_counter import estimate_tokens

MC_CLEARED = "[Old tool result content cleared]"
COUNT_TRIGGER = 8
KEEP_RECENT = 4
TOKEN_TRIGGER = 60_000


def microcompact_messages(messages: list[dict]) -> tuple[list[dict], int, int]:
    """Return (new_messages, cleared_count, tokens_saved).

    Operates on OpenAI-shaped messages. Targets messages with role='tool'.
    """
    tool_indices = [
        i for i, m in enumerate(messages)
        if m.get("role") == "tool" and m.get("content") and m.get("content") != MC_CLEARED
    ]

    count_triggered = len(tool_indices) > COUNT_TRIGGER
    token_total = 0
    if not count_triggered:
        for i in tool_indices:
            token_total += estimate_tokens(messages[i].get("content") or "")
    token_triggered = (not count_triggered) and token_total > TOKEN_TRIGGER

    if not (count_triggered or token_triggered):
        return messages, 0, 0

    keep = set(tool_indices[-KEEP_RECENT:])
    new_messages = list(messages)
    cleared = 0
    tokens_saved = 0
    for i in tool_indices:
        if i in keep:
            continue
        prev_content = new_messages[i].get("content") or ""
        tokens_saved += estimate_tokens(prev_content)
        new_messages[i] = {**new_messages[i], "content": MC_CLEARED}
        cleared += 1
    return new_messages, cleared, tokens_saved
