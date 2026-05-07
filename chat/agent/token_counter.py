"""Token estimation — heuristic, no external dependency.

Char-to-token ratio: ~3.5 chars/token for English, ~2.0 for Japanese-heavy
text (kanji/kana cost more tokens per char on most tokenizers). Use 2.5 as
a conservative average for our mixed JA/EN content.
"""

CHARS_PER_TOKEN = 2.5


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / CHARS_PER_TOKEN))


def estimate_messages_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += estimate_tokens(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    total += estimate_tokens(str(part.get("text") or part.get("content") or ""))
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            total += estimate_tokens(str(fn.get("arguments") or ""))
        total += 4
    return total
