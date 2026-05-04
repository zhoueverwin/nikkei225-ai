"""Tier definitions and per-tier quota limits.

Single source of truth for the paywall matrix. Referenced by deps.enforce_quota
and deps.require_tier. Also exported for the frontend via /api/auth/me so the UI
can show "2/10 Deep Research used this month" without hardcoding limits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Tier = Literal["anon", "free", "trial", "pro"]

TIER_ORDER: dict[Tier, int] = {"anon": 0, "free": 1, "trial": 2, "pro": 3}


@dataclass(frozen=True)
class QuotaWindow:
    """Rolling window quota. `window` is a Postgres interval literal."""

    limit: int | None  # None = unlimited
    window: str  # e.g. '1 day', '1 month'

    def unlimited(self) -> bool:
        return self.limit is None


# Kind keys used in usage_events.kind
QuotaKind = Literal["rapid_rating", "deep_research", "ai_summary", "chat_message"]


# TIER_LIMITS[tier][kind] -> QuotaWindow
TIER_LIMITS: dict[Tier, dict[QuotaKind, QuotaWindow]] = {
    "anon": {
        "rapid_rating": QuotaWindow(1, "1 day"),
        "deep_research": QuotaWindow(0, "1 day"),  # blocked
        "ai_summary": QuotaWindow(3, "1 day"),
        "chat_message": QuotaWindow(10, "1 day"),
    },
    "free": {
        "rapid_rating": QuotaWindow(3, "1 day"),
        "deep_research": QuotaWindow(0, "1 day"),  # blocked
        "ai_summary": QuotaWindow(10, "1 day"),
        "chat_message": QuotaWindow(20, "1 day"),
    },
    "trial": {
        "rapid_rating": QuotaWindow(None, "1 day"),
        "deep_research": QuotaWindow(1, "7 days"),  # 1 per trial
        "ai_summary": QuotaWindow(30, "1 day"),
        "chat_message": QuotaWindow(None, "1 day"),
    },
    "pro": {
        "rapid_rating": QuotaWindow(None, "1 day"),
        "deep_research": QuotaWindow(10, "30 days"),
        "ai_summary": QuotaWindow(100, "1 day"),
        "chat_message": QuotaWindow(None, "1 day"),
    },
}


# Per-tier cap on agentic tool-use iterations within a single chat turn.
# Anon users get no tool-use (pure baseline prompt). Free gets one round
# (e.g. "fetch news then answer"). Paid tiers get the full 5-round loop.
CHAT_TOOL_ITERATIONS: dict[Tier, int] = {
    "anon": 0,
    "free": 1,
    "trial": 5,
    "pro": 5,
}


WATCHLIST_LIMITS: dict[Tier, int] = {
    "anon": 0,
    "free": 5,
    "trial": 5,
    "pro": 50,
}


def tier_at_least(actual: Tier, required: Tier) -> bool:
    return TIER_ORDER[actual] >= TIER_ORDER[required]
