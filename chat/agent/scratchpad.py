"""Tool-call tracking + Jaccard retry-loop detection.

Port of dexter/src/agent/scratchpad.ts. Optional JSONL debug persistence
when the env var ``CHAT_DEBUG_SCRATCHPAD=1`` is set — writes to
``data/chat_scratchpad/{thread_id}.jsonl`` for ops/forensic review.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _debug_enabled() -> bool:
    return os.environ.get("CHAT_DEBUG_SCRATCHPAD", "").strip() in ("1", "true", "yes")


def _debug_dir() -> Path:
    p = Path(__file__).resolve().parent.parent.parent / "data" / "chat_scratchpad"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class ScratchpadResult:
    allowed: bool
    warning: str | None = None


@dataclass
class Scratchpad:
    max_calls_per_tool: int = 3
    similarity_threshold: float = 0.7
    counts: dict[str, int] = field(default_factory=dict)
    queries: dict[str, list[str]] = field(default_factory=dict)
    thread_id: str | None = None

    def record_call(self, tool_name: str, args: dict) -> None:
        self.counts[tool_name] = self.counts.get(tool_name, 0) + 1
        text = self._args_to_text(args)
        self.queries.setdefault(tool_name, []).append(text)
        self._maybe_write({
            "ts": datetime.utcnow().isoformat(timespec="seconds"),
            "kind": "tool_call",
            "tool": tool_name,
            "args": args,
            "count_so_far": self.counts[tool_name],
        })

    def record_warning(self, tool_name: str, warning: str) -> None:
        """Optional helper used by the executor for audit."""
        self._maybe_write({
            "ts": datetime.utcnow().isoformat(timespec="seconds"),
            "kind": "tool_limit_warning",
            "tool": tool_name,
            "warning": warning,
        })

    def _maybe_write(self, entry: dict) -> None:
        if not _debug_enabled() or not self.thread_id:
            return
        path = _debug_dir() / f"{self.thread_id}.jsonl"
        try:
            with open(path, "a") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def can_call_tool(self, tool_name: str, args: dict) -> ScratchpadResult:
        count = self.counts.get(tool_name, 0)

        if count >= self.max_calls_per_tool:
            return ScratchpadResult(
                allowed=True,
                warning=(
                    f"Tool '{tool_name}' has been called {count} times "
                    f"(suggested limit: {self.max_calls_per_tool}). "
                    "If previous calls didn't return needed data, consider "
                    "(1) trying a different tool, (2) different args, "
                    "or (3) proceeding with what you have."
                ),
            )

        text = self._args_to_text(args)
        if text:
            similar = self._find_similar(text, self.queries.get(tool_name, []))
            if similar is not None:
                remaining = self.max_calls_per_tool - count
                return ScratchpadResult(
                    allowed=True,
                    warning=(
                        f"This '{tool_name}' call is very similar to a previous one "
                        f"({remaining} attempts left). Consider trying different args "
                        "or a different tool."
                    ),
                )
        return ScratchpadResult(allowed=True)

    @staticmethod
    def _args_to_text(args: dict) -> str:
        try:
            return json.dumps(args, sort_keys=True, ensure_ascii=False)
        except Exception:
            return str(args)

    def _find_similar(self, text: str, prior: list[str]) -> str | None:
        new_words = self._tokenize(text)
        if not new_words:
            return None
        for prev in prior:
            prev_words = self._tokenize(prev)
            if not prev_words:
                continue
            sim = self._jaccard(new_words, prev_words)
            if sim >= self.similarity_threshold:
                return prev
        return None

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        return {w.lower() for w in _WORD_RE.findall(text or "")}

    @staticmethod
    def _jaccard(a: set[str], b: set[str]) -> float:
        if not a or not b:
            return 0.0
        inter = len(a & b)
        union = len(a | b)
        if union == 0:
            return 0.0
        return inter / union
