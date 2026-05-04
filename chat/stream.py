"""Agentic chat stream — Anthropic tool-use loop with typed SSE events.

Replaces the one-shot `client.messages.stream(...)` in server.py:2592 with an
interleaved loop:

    1. send system prompt + conversation history + user message with `tools=[...]`
    2. stream text deltas to the client as they arrive
    3. when Claude ends with stop_reason == "tool_use", dispatch the tool(s)
       with chat.tools.execute_tool; emit `tool_call` + `tool_result` events;
       append tool_result blocks to messages and continue to another turn
    4. stop when (a) stop_reason == "end_turn", (b) tier iteration cap reached,
       or (c) the model emits no more tool calls

All text yielded to the caller is one of the typed SSE payloads in
EVENT_TYPES so the web client can dispatch by event.type.

Persistence: the caller (server.py) passes a `persist_assistant_blocks`
callback we invoke at the very end with the final typed-block list so the
thread can store it in chat_messages.blocks JSONB.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

import anthropic
from anthropic import Anthropic

from auth.tiers import CHAT_TOOL_ITERATIONS, Tier
from chat.tools import TOOL_DEFINITIONS, execute_tool, UnknownToolError


MODEL = "claude-sonnet-4-20250514"
MAX_TOKENS_PER_TURN = 2500

EVENT_TYPES = (
    "status", "tool_call", "tool_result", "widget",
    "citation", "text", "suggestions", "context_note", "error",
)


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_RULEBOOK_CORE = (
    "あなたは日本株のAIアナリストです。Nikkei225 AI の対話型リサーチエンジンとして、"
    "ユーザー（日本の個人投資家・機関投資家）の質問に専門的かつ簡潔に答えます。\n\n"
    "【必須ルール】\n"
    "1. 回答は日本語・丁寧語で行ってください。\n"
    "2. 事実ベースで回答し、推測や断定的な予測をしないでください。\n"
    "3. **割安・買い時・有望・推奨・売り時** といった投資判断に関する語は一切使わないでください。"
    "これは金融商品取引法の情報提供業としての立場を守るために厳守してください。\n"
    "4. **出典ルール（絶対）**: [¹] [²] [³] などの引用番号は、ツール結果の中で "
    "[1] [2] のように明示的に付与されたIDに対してのみ使用してください。"
    "**ツールを呼び出していない場合、またはツール結果に引用IDが存在しない場合、"
    "引用番号を本文に書いてはいけません。** 引用番号を創作することは金商法違反の"
    "リスクがあり、絶対に禁止されています。\n"
    "5. 存在しない数値・企業名・日付・開示タイトルを作文しないでください。"
    "手元のデータで答えられない場合は『確認できません』『データが不足しています』と率直に述べてください。\n"
    "6. 回答は簡潔に。タイトルや定型の締め文は不要です。\n"
)

_RULEBOOK_WITH_TOOLS = (
    _RULEBOOK_CORE
    + "\n【ツール（データソース）の概要】\n"
    "回答に必要なデータは、以下の7つのツールを自由に組み合わせて取得してください。"
    "どのツールをいつ呼ぶか、何を並行で呼ぶか、引数は何にするかは、質問の性質に応じて"
    "あなた自身が判断してください。ツール定義（スキーマ）に各ツールの用途が詳述されています。\n\n"
    "**データソース一覧（銘柄コードは自動的にスコープされます）**\n"
    "- `fetch_news` — 直近のニュース（Google News + Yahoo Finance JP + 日系RSS）。"
    "外部の材料・市場の話題を知りたいときに。\n"
    "- `fetch_disclosures` — TDnet 適時開示。業績予想修正・自社株買い・配当変更・M&A・"
    "株式分割など企業自身の発表。会社の正式なアクションを知りたいときに。\n"
    "- `fetch_financial_history` — 過去複数期の財務履歴。売上・利益・EPS・DPS・自己資本比率。"
    "トレンド、YoY、DPS推移などの数値データに。metrics 引数で必要指標のみ取得可能。\n"
    "- `fetch_earnings_calendar` — 決算発表スケジュール（自社または同業）。次の決算日、"
    "セクター内の発表タイミングを知りたいときに。\n"
    "- `fetch_stock_price_history` — 株価 OHLCV（1m/3m/6m/1y/5y）。値動き・高値安値・"
    "テクニカル質問に。\n"
    "- `fetch_peer_comparison` — 同セクター ピア比較。横比較・セクター内位置付けに。\n"
    "- `fetch_edinet_filing` — 有価証券報告書の本文セクション（risks / mgmt_discussion / "
    "business）。定量的に出てこない定性情報・リスク要因・経営者視点に。\n\n"
    "【判断の指針（必要に応じて参照。厳格な規則ではない）】\n"
    "1. スナップショットに必要な具体的な数値・事実が無ければ、最も関連するツールを呼び出して"
    "から回答してください。推測で埋めないこと。\n"
    "2. 質問が複数のトピックを含む場合（例：『最近の業績と将来性』）は、複数ツールを"
    "**並行で**呼び出してください（`asyncio.gather` されて高速化されます）。\n"
    "3. ツールが 0件 を返しても、**ユーザーの質問に対して別の角度が残っていれば**"
    "追加で別ツールを試してください。例：『配当変更開示が0件』でも fetch_financial_history "
    "の DPS で配当額は取得できます。1ツールで空振りしただけで『データがありません』と"
    "結論しないでください。\n"
    "4. 回答の質を上げるため、分析的・評価的な質問（将来性・見通し・リスク・トレンド等）では、"
    "事実の根拠を複数ソースから集めるのが望ましいです。ただし単純な事実確認（例：『セクターは？』）"
    "にまで過剰な fan-out をする必要はありません。あなたの判断に任せます。\n"
    "5. ツール結果の [番号] 引用IDのみを本文に引用してください。引用番号を創作しないこと。\n"
    "6. 投資判断語（買い時・推奨・有望・売り時等）は使わず、事実を列挙する姿勢で。\n"
)

_RULEBOOK_NO_TOOLS = (
    _RULEBOOK_CORE
    + "\n【データソースの制約】\n"
    "現在、外部データ取得ツールは利用できません（未ログイン、または無料プランでの制限）。\n"
    "- 下記【企業スナップショット】に載っている情報のみを根拠に回答してください。\n"
    "- ユーザーがニュース・最新の適時開示・株価直近値動き・ピア比較など、"
    "ベースラインに無い情報を尋ねた場合は、**推測で答えず**、"
    "『最新データの取得はログインまたは有料プランで利用可能です。"
    "この会話では{会社名}の決算スナップショットに基づく質問にのみお答えできます。』"
    "と案内してください。\n"
    "- 引用番号 [¹] などは一切使用しないでください（ツール呼び出しが無いため出典を参照できません）。"
)


def build_system_prompt(*, company_name: str, code: str, sector: str | None,
                        baseline_context: str, tier: Tier,
                        tools_available: bool = True) -> list[dict]:
    """Return Anthropic system blocks (with cache_control on the static part).

    When `tools_available=False`, the rulebook is the no-tools variant so the
    LLM doesn't promise data it cannot fetch. This is what fixes the "anon
    user asks about news and gets a hallucinated answer with fake citations"
    bug — the system prompt's instructions now match the tool availability
    the caller actually granted this turn.
    """
    rulebook = _RULEBOOK_WITH_TOOLS if tools_available else _RULEBOOK_NO_TOOLS

    thread_header = (
        f"【対象企業】\n"
        f"- 銘柄コード: {code}\n"
        f"- 企業名: {company_name}\n"
        f"- セクター: {sector or '不明'}\n\n"
        f"【企業スナップショット（ベースライン）】\n{baseline_context}\n"
    )

    return [
        {"type": "text", "text": rulebook, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": thread_header},
    ]


MID_LOOP_REMINDER = (
    "以上のツール結果のみに基づいて回答してください。\n"
    "- ツール結果に記載のない数値・日付・開示タイトル・ニュース本文を作文しないでください。\n"
    "- 引用番号 [¹][²] は、上記ツール結果で [1] [2] のように明示的に付与されたIDに対してのみ使用してください。"
    "存在しない引用番号を書いてはいけません。\n"
    "- 推奨・買い時・有望・売り時などの投資判断語は使用しないでください（金融商品取引法）。\n"
    "- **重要**: ツール結果が 0件 だった場合でも、ユーザーの質問に答えるために"
    "**別の角度から取得できるツールがあれば、直ちに追加で呼び出してください**。"
    "例えば『配当変更開示が0件』でも、fetch_financial_history から実際のDPS値は取得できます。"
    "1つのツールで空振りしただけで諦めて『データがありません』と結論しないでください。"
    "追加ツールを試してもなお情報が取れない場合のみ、『見つかりませんでした』と素直に述べてください。"
)


# ---------------------------------------------------------------------------
# Loop state
# ---------------------------------------------------------------------------

@dataclass
class LoopState:
    """Accumulated state across the tool-use loop for a single user turn.

    * `blocks` is the typed event list we stream AND persist verbatim to the
      DB — replaying it on thread resume yields the same rendering.
    * `text_buffer` accumulates assistant text across turns so the persisted
      `content` column has the full prose.
    * `citation_counter` is the monotonic superscript numbering.
    """
    code: str
    company_name: str
    tier: Tier
    max_iterations: int
    blocks: list[dict] = field(default_factory=list)
    text_buffer: str = ""
    citation_counter: int = 1
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    tool_calls_made: int = 0


# ---------------------------------------------------------------------------
# Streamer
# ---------------------------------------------------------------------------

class ChatStreamer:
    def __init__(self, *, api_key: str):
        self.client = Anthropic(api_key=api_key)

    async def run(
        self,
        *,
        code: str,
        company_name: str,
        sector: str | None,
        baseline_context: str,
        tier: Tier,
        history: list[dict],
        user_message: str,
    ) -> AsyncIterator[tuple[str, LoopState]]:
        """Async generator yielding raw SSE lines and, at end, final state.

        The final yield (empty SSE, state) is sentinel — consumers should
        ignore the string and take `state` for persistence.
        """
        state = LoopState(
            code=code,
            company_name=company_name,
            tier=tier,
            max_iterations=CHAT_TOOL_ITERATIONS.get(tier, 0),
        )

        system_blocks = build_system_prompt(
            company_name=company_name, code=code, sector=sector,
            baseline_context=baseline_context, tier=tier,
        )

        tools = TOOL_DEFINITIONS if state.max_iterations > 0 else []

        # Prime messages with user's question + any non-empty prior history.
        messages = list(history) + [{"role": "user", "content": user_message}]

        iteration = 0
        try:
            while True:
                tool_calls_this_turn, assistant_blocks = await self._single_turn(
                    system_blocks=system_blocks,
                    tools=tools,
                    messages=messages,
                    state=state,
                    yield_sse=None,  # placeholder — see pattern below
                )
                # We used an inline approach so we generate here:
                break  # unreachable — see rewrite below
        except Exception as e:  # pragma: no cover — see non-helper version
            yield _sse({"type": "error", "text": f"内部エラー: {type(e).__name__}"}), state
            return
        # Sentinel
        yield "", state

    # The above is a stub — real streaming version follows:


# ---------------------------------------------------------------------------
# Concrete async streamer (real implementation)
# ---------------------------------------------------------------------------

async def run_chat_stream(
    *,
    api_key: str,
    code: str,
    company_name: str,
    sector: str | None,
    baseline_context: str,
    tier: Tier,
    history: list[dict],
    user_message: str,
) -> AsyncIterator[tuple[str | None, LoopState | None]]:
    """Async generator: yields (sse_line, None) events and finally (None, state).

    Separation from the class above is intentional — FastAPI StreamingResponse
    wants a plain async iterable.
    """
    client = Anthropic(api_key=api_key)

    state = LoopState(
        code=code,
        company_name=company_name,
        tier=tier,
        max_iterations=CHAT_TOOL_ITERATIONS.get(tier, 0),
    )

    tools = TOOL_DEFINITIONS if state.max_iterations > 0 else []

    system_blocks = build_system_prompt(
        company_name=company_name, code=code, sector=sector,
        baseline_context=baseline_context, tier=tier,
        tools_available=bool(tools),
    )

    messages = list(history) + [{"role": "user", "content": user_message}]

    iteration = 0
    loop = asyncio.get_event_loop()

    while True:
        iteration += 1
        # Force the LAST iteration to disable tools so the model must finalize
        # its answer. (Anthropic best practice: `tool_choice={"type":"none"}`
        # prevents another tool_use stop_reason.)
        use_tools: list[dict] = []
        tool_choice: dict | None = None
        if state.max_iterations > 0 and iteration <= state.max_iterations:
            use_tools = tools

        if state.max_iterations > 0 and iteration > state.max_iterations:
            tool_choice = {"type": "none"} if tools else None

        kwargs: dict[str, Any] = dict(
            model=MODEL,
            max_tokens=MAX_TOKENS_PER_TURN,
            system=system_blocks,
            messages=messages,
        )
        if use_tools:
            kwargs["tools"] = use_tools
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice

        # --- stream one assistant turn ---
        try:
            final_message, stream_events = await loop.run_in_executor(
                None, _collect_stream_events_sync, client, kwargs
            )
        except anthropic.APITimeoutError:
            yield _sse({"type": "error", "text": "APIタイムアウトしました。もう一度お試しください。"}), None
            break
        except anthropic.RateLimitError:
            yield _sse({"type": "error", "text": "APIレート制限に達しました。"}), None
            break
        except anthropic.APIError as exc:
            yield _sse({"type": "error", "text": f"AI分析APIエラー: {getattr(exc, 'message', type(exc).__name__)}"}), None
            break
        except Exception as exc:  # noqa: BLE001
            yield _sse({"type": "error", "text": f"内部エラー: {type(exc).__name__}"}), None
            break

        # Replay recorded events (text deltas + tool_use openings) as typed
        # SSE frames. We already have the final message, so pending tool calls
        # come from final_message.content.
        for ev in stream_events:
            yield _sse(ev), None
            # Mirror text into state so we can persist the full prose and
            # render offline later.
            if ev["type"] == "text":
                state.text_buffer += ev["text"]
                state.blocks.append(ev)

        # Record token usage
        if final_message.usage:
            state.total_input_tokens += final_message.usage.input_tokens
            state.total_output_tokens += final_message.usage.output_tokens

        # Inspect stop reason.
        stop = final_message.stop_reason
        # Append the assistant's response to messages (verbatim content blocks)
        # so the next turn has full conversational continuity including tool_use.
        messages.append({
            "role": "assistant",
            "content": [_block_to_dict(b) for b in final_message.content],
        })

        tool_uses = [b for b in final_message.content if getattr(b, "type", None) == "tool_use"]

        if stop != "tool_use" or not tool_uses:
            # Done. Ask Claude for follow-up chips as a lightweight tail turn? Skip for Sprint A.
            break

        # Iteration cap enforcement at the boundary — if we've already run
        # `max_iterations` tool-use rounds, don't execute more; loop once
        # more with tool_choice=none so the model finalizes.
        if iteration > state.max_iterations:
            # Drop the unanswered tool_use blocks by responding with minimal
            # tool_result (the next turn will have tool_choice=none).
            tool_result_blocks = [
                {
                    "type": "tool_result", "tool_use_id": tu.id,
                    "content": "（ツール呼び出し上限に達したため、手元のデータで最終回答を作成してください）",
                }
                for tu in tool_uses
            ]
            messages.append({"role": "user", "content": tool_result_blocks})
            continue

        # --- execute tools concurrently ---
        async def _run_one(tu):
            args = tu.input if isinstance(tu.input, dict) else {}
            # Emit tool_call event up-front
            call_event = {
                "type": "tool_call",
                "id": tu.id,
                "tool": tu.name,
                "args": args,
            }
            state.blocks.append(call_event)
            state.tool_calls_made += 1
            t0 = time.monotonic()
            try:
                result = await loop.run_in_executor(
                    None,
                    lambda: execute_tool(
                        tu.name,
                        code=state.code,
                        company_name=state.company_name,
                        args=args,
                        cid_start=state.citation_counter,
                    ),
                )
            except UnknownToolError as exc:
                result = {"summary_for_llm": f"(unknown tool {tu.name})", "widget": None, "citations": []}
            except Exception as exc:  # noqa: BLE001
                result = {
                    "summary_for_llm": f"ツール {tu.name} 実行エラー: {type(exc).__name__}",
                    "widget": None,
                    "citations": [],
                }
            elapsed_ms = int((time.monotonic() - t0) * 1000)

            # Advance citation counter by the number of citations we just added.
            new_cites = result.get("citations") or []
            state.citation_counter += len(new_cites)

            return tu, result, call_event, elapsed_ms, new_cites

        results = await asyncio.gather(*[_run_one(tu) for tu in tool_uses])

        # Emit tool_call (already in state.blocks via _run_one), tool_result,
        # per-citation events, and optional widget events.
        tool_result_blocks: list[dict] = []
        for tu, result, call_event, elapsed_ms, new_cites in results:
            # Emit the call event first (was not streamed before).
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
                "id": tu.id,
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

            # Build the tool_result Anthropic block.
            tool_result_blocks.append({
                "type": "tool_result",
                "tool_use_id": tu.id,
                "content": summary or "(no result)",
            })

        # Append all tool_result blocks in a single user turn, plus the
        # mid-loop guardrail reminder so Claude doesn't drift off the
        # 情報提供業 rails after reading fresh tool output.
        tool_result_blocks.append({"type": "text", "text": MID_LOOP_REMINDER})
        messages.append({"role": "user", "content": tool_result_blocks})
        # Continue to next iteration.

    # Emit sentinel with accumulated state for persistence.
    yield None, state


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _block_to_dict(block) -> dict:
    """Serialize an Anthropic content block (tool_use / text) for round-trip."""
    t = getattr(block, "type", None)
    if t == "text":
        return {"type": "text", "text": block.text}
    if t == "tool_use":
        return {
            "type": "tool_use",
            "id": block.id,
            "name": block.name,
            "input": block.input if isinstance(block.input, dict) else {},
        }
    # Fallback: best-effort JSON serialization.
    if hasattr(block, "model_dump"):
        return block.model_dump()
    return {"type": t or "unknown"}


def _collect_stream_events_sync(client: Anthropic, kwargs: dict) -> tuple[Any, list[dict]]:
    """Synchronously run a streaming turn and collect the text deltas.

    Returns (final_message, events) where `events` is a list of already-shaped
    SSE payloads for text chunks only. tool_use blocks are inspected from
    final_message by the caller.

    We run this in a thread because FastAPI is async; Anthropic's sync SDK
    blocks on the HTTP connection otherwise.
    """
    events: list[dict] = []
    with client.messages.stream(**kwargs) as stream:
        for text in stream.text_stream:
            if text:
                events.append({"type": "text", "text": text})
        final_message = stream.get_final_message()
    return final_message, events
