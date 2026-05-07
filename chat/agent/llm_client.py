"""DeepSeek LLM client — wraps openai.AsyncOpenAI pointed at DeepSeek's
OpenAI-compatible endpoint. Replaces dexter/src/model/llm.ts.
"""
from __future__ import annotations

from typing import Any, AsyncIterator, Optional

from openai import AsyncOpenAI

from chat.agent.providers import resolve_provider

_client: Optional[AsyncOpenAI] = None


def get_client(provider_id: str = "deepseek") -> AsyncOpenAI:
    global _client
    if _client is None:
        provider = resolve_provider(provider_id)
        if not provider.api_key:
            raise RuntimeError(
                f"No API key configured for provider {provider_id}. "
                f"Set the corresponding env var (e.g. DEEPSEEK_API_KEY)."
            )
        _client = AsyncOpenAI(api_key=provider.api_key, base_url=provider.base_url)
    return _client


async def stream_chat(
    *,
    messages: list[dict],
    tools: Optional[list[dict]] = None,
    model: str = "deepseek-chat",
    max_tokens: int = 2500,
    tool_choice: Optional[str | dict] = None,
) -> AsyncIterator[Any]:
    """Stream a chat completion. Yields raw chunks from the OpenAI SDK.

    Tools must be in OpenAI format: [{"type": "function", "function": {"name", "description", "parameters"}}]
    """
    client = get_client()
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": True,
    }
    if tools:
        kwargs["tools"] = tools
    if tool_choice is not None:
        kwargs["tool_choice"] = tool_choice
    stream = await client.chat.completions.create(**kwargs)
    async for chunk in stream:
        yield chunk


async def call_chat(
    *,
    messages: list[dict],
    tools: Optional[list[dict]] = None,
    model: str = "deepseek-chat",
    max_tokens: int = 2500,
) -> Any:
    """Non-streaming call — used for inner-router meta-tools."""
    client = get_client()
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if tools:
        kwargs["tools"] = tools
    return await client.chat.completions.create(**kwargs)
