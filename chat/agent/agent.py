"""Main agent loop — port of dexter/src/agent/agent.ts.

Async generator that yields AgentEvent objects in real time. Tied to
DeepSeek's OpenAI-compatible API for streaming + function calling.

The loop:
  1. Build OpenAI-shaped messages from history + user message
  2. Per turn: microcompact, stream the LLM, accumulate tool_calls deltas
  3. Yield text deltas as StreamProgressEvent
  4. If tool_calls came back: execute via tool_executor, append `tool` messages
  5. Loop until response has no tool_calls or max_iterations reached
  6. Yield DoneEvent
"""
from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator

from openai import APIError, APITimeoutError, RateLimitError

from chat.agent.llm_client import stream_chat
from chat.agent.memory import recall_memo_text
from chat.agent.memory_flush import maybe_flush
from chat.agent.microcompact import microcompact_messages
from chat.agent.prompts import build_system_prompt
from chat.agent.run_context import RunContext
from chat.agent.tool_executor import execute_tool_calls
from chat.agent.tools import (
    get_openai_tool_specs,
    get_tool_map,
    get_tool_registry,
)
from chat.agent.types import (
    AgentConfig,
    AgentEvent,
    DoneEvent,
    MemoryRecalledEvent,
    Message,
    MicrocompactEvent,
    StreamProgressEvent,
    ThinkingEvent,
    ToolEndEvent,
    ToolErrorEvent,
    TokenUsage,
)


_TOOL_BUDGET_NOTICE = (
    "（ツール呼び出し上限に達したため、手元のデータで最終回答を作成してください）"
)
_MID_LOOP_REMINDER = (
    "以上のツール結果のみに基づいて回答してください。"
    "結果に記載のない数値・日付・タイトル・本文を作文しないでください。"
    "引用番号 [¹][²] は、ツール結果で [1] [2] と明示的に付与されたIDのみ使用可。"
    "投資判断語（買い時・推奨・有望・売り時等）は使用しないでください。"
)


async def run(
    *,
    user_message: str,
    history: list[Message] | list[dict],
    config: AgentConfig,
) -> AsyncIterator[AgentEvent]:
    """Run the agent — async generator yielding AgentEvent."""
    started = time.monotonic()
    company_ctx = config.company_context or {}
    code = company_ctx.get("code", "")
    company_name = company_ctx.get("name", "")
    sector = company_ctx.get("sector")
    baseline = company_ctx.get("baseline", "")

    ctx = RunContext(code=code, company_name=company_name, sector=sector, tier=config.tier)
    ctx.scratchpad.thread_id = config.thread_id

    # When max_iterations==0 we don't bind tools at all — also pass an empty
    # registry to the prompt builder so the system prompt renders the
    # no-tools rulebook (anon users, exhausted budget, etc.).
    if config.max_iterations <= 0:
        registry = []
    else:
        registry = get_tool_registry(config.tier)
    tool_map = get_tool_map(registry)
    tool_specs = get_openai_tool_specs(registry) if registry else None

    # Memory recall (best effort).
    memo_text, memo_count = "", 0
    if config.memory_enabled and code:
        try:
            memo_text, memo_count = await recall_memo_text(code)
        except Exception:
            memo_text, memo_count = "", 0
    if memo_count:
        yield MemoryRecalledEvent(memo_count=memo_count)

    system_prompt = build_system_prompt(
        registry=registry,
        channel=config.channel,
        company_name=company_name,
        code=code,
        sector=sector,
        baseline_context=baseline,
        memo_recall_text=memo_text,
    )

    messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for h in history:
        if isinstance(h, Message):
            messages.append(h.to_dict())
        elif isinstance(h, dict):
            messages.append(h)

    messages.append({"role": "user", "content": user_message})

    final_text = ""
    iteration = 0

    while True:
        iteration += 1

        # Microcompact stale tool messages
        new_messages, cleared, saved = microcompact_messages(messages)
        if cleared:
            messages = new_messages
            yield MicrocompactEvent(cleared=cleared, tokens_saved=saved)

        # Final iteration: force the model to finalize without more tool calls.
        use_tools: list[dict] | None = tool_specs if (tool_specs and iteration <= config.max_iterations) else None
        tool_choice: Any = None
        if tool_specs and iteration > config.max_iterations:
            tool_choice = "none"

        yield ThinkingEvent(message=f"思考中…（イテレーション {iteration}/{config.max_iterations + 1}）")

        try:
            text_buffer, tool_calls, finish_reason, usage = await _stream_one_turn(
                messages=messages,
                tools=use_tools,
                tool_choice=tool_choice,
                model=config.model,
            )
        except APITimeoutError:
            yield ToolErrorEvent(tool="llm", error="APIタイムアウトしました。")
            break
        except RateLimitError:
            yield ToolErrorEvent(tool="llm", error="DeepSeek APIレート制限に達しました。")
            break
        except APIError as exc:
            yield ToolErrorEvent(tool="llm", error=f"DeepSeek APIエラー: {getattr(exc, 'message', type(exc).__name__)}")
            break
        except Exception as exc:  # noqa: BLE001
            yield ToolErrorEvent(tool="llm", error=f"内部エラー: {type(exc).__name__}: {exc}")
            break

        # Text deltas streamed during the turn — re-emit them as agent events.
        for chunk in text_buffer:
            yield StreamProgressEvent(text_delta=chunk, char_delta=len(chunk), mode="responding")
            final_text += chunk

        if usage:
            ctx.token_usage.input_tokens += usage.get("input_tokens", 0)
            ctx.token_usage.output_tokens += usage.get("output_tokens", 0)
            ctx.last_api_input_tokens = usage.get("input_tokens", 0)

        # Append assistant turn (text + tool_calls if any).
        full_text_this_turn = "".join(text_buffer)
        assistant_msg: dict[str, Any] = {"role": "assistant"}
        if full_text_this_turn:
            assistant_msg["content"] = full_text_this_turn
        else:
            assistant_msg["content"] = None
        if tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc["id"] or f"call_{i}",
                    "type": "function",
                    "function": {
                        "name": tc["name"] or "unknown_tool",
                        "arguments": tc["args_str"] or "{}",
                    },
                }
                for i, tc in enumerate(tool_calls)
            ]
        messages.append(assistant_msg)

        if finish_reason != "tool_calls" or not tool_calls:
            break

        if iteration > config.max_iterations:
            for i, tc in enumerate(tool_calls):
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"] or f"call_{i}",
                    "content": _TOOL_BUDGET_NOTICE,
                })
            continue

        # Build tool_uses list for the executor.
        tool_uses: list[dict] = []
        for i, tc in enumerate(tool_calls):
            try:
                args = json.loads(tc["args_str"] or "{}")
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}
            tool_uses.append({
                "id": tc["id"] or f"call_{i}",
                "name": tc["name"] or "unknown_tool",
                "input": args,
            })

        # Execute and yield tool events. Capture results to feed back into messages.
        per_call_results: dict[str, str] = {}
        async for ev in execute_tool_calls(tool_uses, tool_map, ctx):
            yield ev
            if isinstance(ev, ToolEndEvent):
                per_call_results[ev.tool_call_id] = ev.summary_for_llm or "(no result)"
            elif isinstance(ev, ToolErrorEvent):
                per_call_results[ev.tool_call_id] = f"エラー: {ev.error}"

        # Feed tool results back as `tool` messages
        for tu in tool_uses:
            content = per_call_results.get(tu["id"]) or "(no result)"
            messages.append({
                "role": "tool",
                "tool_call_id": tu["id"],
                "content": content,
            })
        # Append a guardrail reminder as a user-style note in the next turn.
        messages.append({"role": "user", "content": _MID_LOOP_REMINDER})

    # Memory flush — best effort, fire-and-forget if it fails. Only runs when
    # the session has accumulated enough turns to be worth distilling.
    if config.memory_enabled and code:
        try:
            await maybe_flush(
                code=code,
                company_name=company_name,
                messages=messages,
                model=config.model,
            )
        except Exception:
            pass

    elapsed_ms = int((time.monotonic() - started) * 1000)
    yield DoneEvent(
        answer=final_text,
        iterations=iteration,
        duration_ms=elapsed_ms,
        token_usage=ctx.token_usage,
    )


async def _stream_one_turn(
    *,
    messages: list[dict],
    tools: list[dict] | None,
    tool_choice: Any,
    model: str,
) -> tuple[list[str], list[dict], str | None, dict | None]:
    """Stream one chat completion. Returns (text_chunks, tool_calls, finish_reason, usage)."""
    kwargs: dict[str, Any] = {"messages": messages, "model": model}
    if tools:
        kwargs["tools"] = tools
    if tool_choice is not None:
        kwargs["tool_choice"] = tool_choice

    text_chunks: list[str] = []
    tool_calls_by_idx: dict[int, dict] = {}
    finish_reason: str | None = None
    usage: dict | None = None

    from chat.agent.llm_client import get_client
    client = get_client()
    create_kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": 2500,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        create_kwargs["tools"] = tools
    if tool_choice is not None:
        create_kwargs["tool_choice"] = tool_choice

    stream = await client.chat.completions.create(**create_kwargs)
    async for chunk in stream:
        if not chunk.choices:
            if getattr(chunk, "usage", None):
                usage = {
                    "input_tokens": chunk.usage.prompt_tokens or 0,
                    "output_tokens": chunk.usage.completion_tokens or 0,
                }
            continue
        choice = chunk.choices[0]
        delta = choice.delta
        if delta and getattr(delta, "content", None):
            text_chunks.append(delta.content)
        if delta and getattr(delta, "tool_calls", None):
            for tc_delta in delta.tool_calls:
                idx = tc_delta.index
                slot = tool_calls_by_idx.setdefault(idx, {"id": None, "name": None, "args_str": ""})
                if tc_delta.id:
                    slot["id"] = tc_delta.id
                fn = getattr(tc_delta, "function", None)
                if fn is not None:
                    if fn.name:
                        slot["name"] = fn.name
                    if fn.arguments:
                        slot["args_str"] += fn.arguments
        if choice.finish_reason:
            finish_reason = choice.finish_reason

    tool_calls = [tool_calls_by_idx[k] for k in sorted(tool_calls_by_idx.keys())]
    return text_chunks, tool_calls, finish_reason, usage
