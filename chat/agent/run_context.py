"""Per-run mutable state. Holds token counters, scratchpad, citation counter.

One RunContext is created per `run_chat_stream()` call.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from chat.agent.scratchpad import Scratchpad
from chat.agent.types import TokenUsage


@dataclass
class RunContext:
    code: str
    company_name: str
    sector: Optional[str]
    tier: str
    citation_counter: int = 1
    token_usage: TokenUsage = field(default_factory=TokenUsage)
    scratchpad: Scratchpad = field(default_factory=Scratchpad)
    last_api_input_tokens: int = 0
