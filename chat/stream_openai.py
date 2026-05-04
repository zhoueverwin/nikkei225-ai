"""OpenAI-compatible chat stream (used for DeepSeek testing).

DeepSeek exposes an OpenAI-compatible endpoint that supports function-calling,
so we can drive the same agentic tool-use loop as the Anthropic path — just
with a different wire format.

Yields the same typed SSE events as chat.stream.run_chat_stream so the client
doesn't care which backend it's talking to.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from openai import OpenAI
from openai import APIError as OpenAIAPIError
from openai import APITimeoutError as OpenAIAPITimeout
from openai import RateLimitError as OpenAIRateLimit

from auth.tiers import CHAT_TOOL_ITERATIONS, Tier
from chat.stream import LoopState, MID_LOOP_REMINDER, build_system_prompt
from chat.tools import TOOL_DEFINITIONS, execute_tool, UnknownToolError


MAX_TOKENS_PER_TURN = 2500


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _anthropic_tools_to_openai(tools: list[dict]) -> list[dict]:
    """Translate Anthropic `{name, description, input_schema}` to OpenAI
    `{type:"function", function:{name, description, parameters}}`."""
    out = []
    for t in tools:
        out.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("input_schema", {"type": "object", "properties": {}}),
            },
        })
    return out


def _messages_to_openai(system_blocks: list[dict], messages: list[dict]) -> list[dict]:
    """Flatten Anthropic-shaped messages to OpenAI-shaped messages.

    Anthropic assistant messages with tool_use + user messages with tool_result
    get rewritten as OpenAI `assistant.tool_calls` + `tool` role turns.
    """
    out: list[dict] = []
    # System prompt → one "system" message concatenating both parts.
    sys_text = "\n\n".join(b["text"] for b in system_blocks if b.get("type") == "text")
    if sys_text:
        out.append({"role": "system", "content": sys_text})

    for m in messages:
        role = m["role"]
        content = m["content"]

        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue

        if role == "assistant":
            # Split into text + tool_calls.
            text_parts = []
            tool_calls = []
            for b in content:
                btype = b.get("type") if isinstance(b, dict) else None
                if btype == "text":
                    text_parts.append(b.get("text", ""))
                elif btype == "tool_use":
                    tool_calls.append({
                        "id": b["id"],
                        "type": "function",
                        "function": {
                            "name": b["name"],
                            "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False),
                        },
                    })
            msg: dict[str, Any] = {"role": "assistant"}
            if text_parts:
                msg["content"] = "".join(text_parts)
            else:
                # OpenAI requires content to be null (not empty string) when only tool_calls.
                msg["content"] = None
            if tool_calls:
                msg["tool_calls"] = tool_calls
            out.append(msg)
        elif role == "user":
            # tool_result blocks → one "tool" role message per id. Any trailing
            # text block becomes a user message AFTER the tool messages.
            tool_msgs = []
            trailing_text_parts = []
            for b in content:
                btype = b.get("type") if isinstance(b, dict) else None
                if btype == "tool_result":
                    tool_msgs.append({
                        "role": "tool",
                        "tool_call_id": b["tool_use_id"],
                        "content": b.get("content") or "",
                    })
                elif btype == "text":
                    trailing_text_parts.append(b.get("text", ""))
            out.extend(tool_msgs)
            if trailing_text_parts:
                out.append({"role": "user", "content": "\n".join(trailing_text_parts)})
        else:
            # Fallback: serialize best-effort.
            out.append({"role": role, "content": json.dumps(content, ensure_ascii=False)})
    return out


async def run_chat_stream_openai(
    *,
    api_key: str,
    base_url: str,
    model: str,
    code: str,
    company_name: str,
    sector: str | None,
    baseline_context: str,
    tier: Tier,
    history: list[dict],
    user_message: str,
) -> AsyncIterator[tuple[str | None, LoopState | None]]:
    """DeepSeek-flavoured mirror of chat.stream.run_chat_stream.

    Yields `(sse_line, None)` tuples for each event, then a final
    `(None, state)` sentinel so the caller can persist blocks.
    """
    client = OpenAI(api_key=api_key, base_url=base_url)

    state = LoopState(
        code=code,
        company_name=company_name,
        tier=tier,
        max_iterations=CHAT_TOOL_ITERATIONS.get(tier, 0),
    )

    tools = TOOL_DEFINITIONS if state.max_iterations > 0 else []
    openai_tools = _anthropic_tools_to_openai(tools) if tools else None

    system_blocks = build_system_prompt(
        company_name=company_name, code=code, sector=sector,
        baseline_context=baseline_context, tier=tier,
        tools_available=bool(tools),
    )

    # Internal `messages` is kept in Anthropic-shape (so we can reuse the
    # existing serialization + persistence). We translate to OpenAI-shape only
    # at the request boundary.
    messages: list[dict] = list(history) + [{"role": "user", "content": user_message}]

    iteration = 0
    loop = asyncio.get_event_loop()

    while True:
        iteration += 1

        # Force last iteration to disable tools so the model must finalize.
        use_tools = openai_tools if (openai_tools and iteration <= state.max_iterations) else None
        tool_choice: Any = None
        if openai_tools and iteration > state.max_iterations:
            tool_choice = "none"

        oai_messages = _messages_to_openai(system_blocks, messages)

        kwargs: dict[str, Any] = dict(
            model=model,
            messages=oai_messages,
            max_tokens=MAX_TOKENS_PER_TURN,
            stream=True,
        )
        if use_tools:
            kwargs["tools"] = use_tools
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice

        try:
            collected = await loop.run_in_executor(None, _collect_openai_stream_sync, client, kwargs)
        except OpenAIAPITimeout:
            yield _sse({"type": "error", "text": "APIタイムアウトしました。もう一度お試しください。"}), None
            break
        except OpenAIRateLimit:
            yield _sse({"type": "error", "text": "DeepSeek APIレート制限に達しました。"}), None
            break
        except OpenAIAPIError as exc:
            yield _sse({"type": "error", "text": f"DeepSeek APIエラー: {getattr(exc, 'message', type(exc).__name__)}"}), None
            break
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "text": f"内部エラー: {type(exc).__name__}: {exc}"}), None
            break

        text_events, tool_calls, finish_reason, usage = collected

        # Stream text deltas as typed events AFTER completion (DeepSeek
        # arguments-only turns have no usable text deltas anyway).
        for ev in text_events:
            yield _sse(ev), None
            if ev["type"] == "text":
                state.text_buffer += ev["text"]
                state.blocks.append(ev)

        if usage:
            state.total_input_tokens += usage.get("input_tokens", 0)
            state.total_output_tokens += usage.get("output_tokens", 0)

        # Persist the assistant turn to our internal message log.
        assistant_content_blocks: list[dict] = []
        full_text = "".join(ev.get("text", "") for ev in text_events if ev.get("type") == "text")
        if full_text:
            assistant_content_blocks.append({"type": "text", "text": full_text})
        for tc in tool_calls:
            try:
                parsed_args = json.loads(tc["args_str"] or "{}")
            except json.JSONDecodeError:
                parsed_args = {}
            assistant_content_blocks.append({
                "type": "tool_use",
                "id": tc["id"] or f"call_{len(assistant_content_blocks)}",
                "name": tc["name"] or "unknown_tool",
                "input": parsed_args,
            })
        messages.append({"role": "assistant", "content": assistant_content_blocks})

        if finish_reason != "tool_calls" or not tool_calls:
            break

        if iteration > state.max_iterations:
            # Synthesize minimal tool_results and force one more tool-less turn.
            result_blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": tc["id"] or f"call_{i}",
                    "content": "（ツール呼び出し上限に達したため、手元のデータで最終回答を作成してください）",
                }
                for i, tc in enumerate(tool_calls)
            ]
            messages.append({"role": "user", "content": result_blocks})
            continue

        # Execute tools concurrently.
        async def _run_one(tc_entry):
            args: dict[str, Any]
            try:
                args = json.loads(tc_entry["args_str"] or "{}")
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}

            tc_id = tc_entry["id"] or f"call_{hash(tc_entry['name'])}"
            tc_name = tc_entry["name"] or "unknown"

            call_event = {"type": "tool_call", "id": tc_id, "tool": tc_name, "args": args}
            state.blocks.append(call_event)
            state.tool_calls_made += 1

            t0 = time.monotonic()
            try:
                result = await loop.run_in_executor(
                    None,
                    lambda: execute_tool(
                        tc_name,
                        code=state.code,
                        company_name=state.company_name,
                        args=args,
                        cid_start=state.citation_counter,
                    ),
                )
            except UnknownToolError:
                result = {"summary_for_llm": f"(unknown tool {tc_name})", "widget": None, "citations": []}
            except Exception as exc:  # noqa: BLE001
                result = {
                    "summary_for_llm": f"ツール {tc_name} 実行エラー: {type(exc).__name__}",
                    "widget": None,
                    "citations": [],
                }
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            new_cites = result.get("citations") or []
            state.citation_counter += len(new_cites)
            return tc_id, tc_name, args, result, call_event, elapsed_ms, new_cites

        results = await asyncio.gather(*[_run_one(tc) for tc in tool_calls])

        result_blocks: list[dict] = []
        for tc_id, tc_name, args, result, call_event, elapsed_ms, new_cites in results:
            yield _sse(call_event), None

            summary = result.get("summary_for_llm", "")
            rows = 0
            widget = result.get("widget")
            if widget and isinstance(widget, dict):
                wdata = widget.get("data") or {}
                if isinstance(wdata.get("rows"), list):
                    rows = len(wdata["rows"])

            result_event = {
                "type": "tool_result",
                "id": tc_id,
                "summary": summary[:320],
                "row_count": rows,
                "ms": elapsed_ms,
            }
            state.blocks.append(result_event)
            yield _sse(result_event), None

            for cite in new_cites:
                cev = {"type": "citation", **cite}
                state.blocks.append(cev)
                yield _sse(cev), None

            if widget:
                wev = {"type": "widget", **widget}
                state.blocks.append(wev)
                yield _sse(wev), None

            result_blocks.append({
                "type": "tool_result",
                "tool_use_id": tc_id,
                "content": summary or "(no result)",
            })

        result_blocks.append({"type": "text", "text": MID_LOOP_REMINDER})
        messages.append({"role": "user", "content": result_blocks})

    yield None, state


def _collect_openai_stream_sync(client: OpenAI, kwargs: dict) -> tuple[
    list[dict], list[dict], str | None, dict | None,
]:
    """Synchronously consume an OpenAI chat.completions stream.

    Returns:
        text_events   : list of {type:"text", text:"..."} ready to SSE-emit
        tool_calls    : list of {id, name, args_str} after delta reassembly
        finish_reason : final stop reason (e.g. "stop", "tool_calls")
        usage         : {input_tokens, output_tokens} if DeepSeek returned it
    """
    text_events: list[dict] = []
    tool_calls_by_idx: dict[int, dict] = {}
    finish_reason: str | None = None
    usage: dict | None = None

    # Ask for usage on the final chunk (DeepSeek supports this header).
    kw = {**kwargs, "stream_options": {"include_usage": True}}

    stream = client.chat.completions.create(**kw)
    for chunk in stream:
        if not chunk.choices:
            # Final usage-only chunk
            if getattr(chunk, "usage", None):
                usage = {
                    "input_tokens": chunk.usage.prompt_tokens or 0,
                    "output_tokens": chunk.usage.completion_tokens or 0,
                }
            continue
        choice = chunk.choices[0]
        delta = choice.delta

        # Text chunks arrive as content deltas.
        if delta and getattr(delta, "content", None):
            text_events.append({"type": "text", "text": delta.content})

        # Tool call deltas are indexed; reassemble incrementally.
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
    return text_events, tool_calls, finish_reason, usage
