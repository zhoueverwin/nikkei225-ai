"""Number/date formatters for tool summaries fed back to the LLM."""
from __future__ import annotations

from typing import Any


def fmt_number(n: Any) -> str:
    if n is None:
        return "—"
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    if abs(v) >= 1e12:
        return f"{v / 1e12:.2f}兆"
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f}億"
    if abs(v) >= 1e4:
        return f"{v / 1e4:.1f}万"
    return f"{v:,.0f}" if v.is_integer() else f"{v:,.2f}"


def fmt_pct(n: Any, decimals: int = 1) -> str:
    if n is None:
        return "—"
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    return f"{v:.{decimals}f}%"


def fmt_yoy(curr: Any, prev: Any) -> str:
    if curr is None or prev is None or prev == 0:
        return "—"
    try:
        delta = (float(curr) - float(prev)) / abs(float(prev)) * 100
    except (TypeError, ValueError, ZeroDivisionError):
        return "—"
    sign = "+" if delta >= 0 else ""
    return f"{sign}{delta:.1f}%"


def truncate(s: str, max_len: int = 200) -> str:
    if not s:
        return ""
    if len(s) <= max_len:
        return s
    return s[: max_len - 1] + "…"
