"""LLM provider registry. DeepSeek is the default; others stub for future."""
from __future__ import annotations

from dataclasses import dataclass

import config


@dataclass(frozen=True)
class Provider:
    id: str
    base_url: str
    api_key: str
    default_model: str


def resolve_provider(provider_id: str = "deepseek") -> Provider:
    if provider_id == "deepseek":
        return Provider(
            id="deepseek",
            base_url=config.DEEPSEEK_BASE_URL,
            api_key=config.DEEPSEEK_API_KEY,
            default_model=config.DEEPSEEK_MODEL,
        )
    if provider_id == "anthropic":
        return Provider(
            id="anthropic",
            base_url="https://api.anthropic.com",
            api_key=config.ANTHROPIC_API_KEY,
            default_model="claude-sonnet-4-20250514",
        )
    raise ValueError(f"Unknown provider: {provider_id}")
