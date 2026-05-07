"""Tool registry — single source of truth for all chat tools.

Top-level tools surfaced to the outer agent:
    - get_financials   (router, hides financials/earnings/filings_list)
    - get_market_data  (router, hides news/stock_price)
    - read_filing      (single purpose, no routing benefit)
    - web_search       (Exa, single purpose)
    - memory_search    (single purpose)

The "leaf" tools (financials, earnings, filings_list, news, stock_price)
are still importable as Python modules — the routers call them directly —
they're just not registered at the top level.
"""
from __future__ import annotations

from chat.agent.tools._shared import RegisteredTool
from chat.agent.tools import (
    get_financials,
    get_market_data,
    read_filings,
    web_search,
    memory_search,
)


_REGISTRY: list[RegisteredTool] = [
    get_market_data.TOOL,
    get_financials.TOOL,
    read_filings.TOOL,
    web_search.TOOL,
    memory_search.TOOL,
]


def get_tool_registry(tier: str = "free") -> list[RegisteredTool]:
    """Return all registered tools regardless of tier.

    Tier-based gating happens upstream: agent.py only binds tools when
    `max_iterations > 0`, and prompts.py renders the no-tools rulebook
    when an empty registry is passed in. Anon users get max_iterations=0
    (per auth.tiers.CHAT_TOOL_ITERATIONS) so they see no tools in either
    place. This separation lets tests elevate tiers without code changes.
    """
    return list(_REGISTRY)


def get_tool_map(registry: list[RegisteredTool]) -> dict[str, RegisteredTool]:
    return {t.name: t for t in registry}


def get_openai_tool_specs(registry: list[RegisteredTool]) -> list[dict]:
    """Convert RegisteredTool list → OpenAI/DeepSeek function calling format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
            },
        }
        for t in registry
    ]
