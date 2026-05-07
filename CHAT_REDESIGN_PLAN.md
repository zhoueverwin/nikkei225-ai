# Chat System — Wholesale Port of Dexter Architecture (Python + SQLite)

## Context

Replace the current chat backend (`chat/stream.py` + `chat/tools.py`) with a Python port of the dexter agent system from `/Users/apple/dexter`. Dexter is TypeScript/Bun + LangChain; we port its architecture to Python while keeping our existing FastAPI service, SSE protocol, and React frontend unchanged. Every dexter tool that calls the Financial Datasets API or other external services is replaced with a SQLite query against `nikkei225-ai/data/nikkei225ai.db`.

This is a wholesale architectural port — agent loop, tool registry, scratchpad with retry detection, microcompact, full LLM compaction, multi-channel prompts, structured event stream, all of it. Not selective adoption.

### Honest scope

Dexter is **6,575 lines of TypeScript** across `agent/` (1,855), `tools/finance/` (1,910), and `memory/` (1,820), plus other tool subsystems we won't port (filesystem, browser, web-search, crypto). Realistic Python port:

| Subsystem | Dexter LOC | Python target | Action |
|---|---|---|---|
| Agent core (loop/executor/scratchpad/microcompact/compact/prompts) | 1,855 | ~1,500 | **Port wholesale** |
| Finance tools (router + 14 endpoints) | 1,910 | ~1,200 | **Adapt to SQLite** |
| Memory subsystem (embeddings/MMR/chunker/store) | 1,820 | ~150 | **Skip; reuse agent_memos table + BM25** |
| Filesystem / browser / web-fetch / search-providers | ~2,000 | 0 | **Skip — no use case in chat** |
| Provider abstraction (OpenAI/Anthropic/Ollama) | ~300 | ~100 | **Anthropic-only initially; abstraction layer for later** |
| FastAPI/SSE integration adapter | — | ~250 | **New** |
| Total | ~6,575+ | **~3,200 lines new Python** | |

**Defaults baked into this plan (push back if wrong):**
- **Memory:** reuse our existing `agent_memos` table + BM25 (already battle-tested). Skip the embedding/MMR/chunker stack — that requires OpenAI embeddings API, which contradicts "without their api use."
- **LLM provider: DeepSeek** (`deepseek-chat` model, OpenAI-compatible API at `https://api.deepseek.com/v1`). Key in `config.py:DEEPSEEK_API_KEY` (env-overridable, git-ignored). DeepSeek supports OpenAI-style function calling, streaming, and is far cheaper than Anthropic. Provider abstraction is in place so we can swap to Anthropic/OpenAI/Ollama later by editing `providers.py`. **Note:** DeepSeek has automatic prompt caching (no explicit `cache_control` header — Anthropic-style ephemeral cache directives are dropped); use `deepseek-chat` (not `deepseek-reasoner` — R1 doesn't reliably support tool calls).
- **Tools with no data:** stub them rather than port (analyst estimates, insider trades, segments, crypto). They return "data not available" so the agent's tool-routing logic still works coherently.
- **Filesystem / browser / cron / heartbeat tools:** skip entirely. Chat agents shouldn't write files or open browsers.
- **Web search: KEEP via Exa.** This is the one external API we retain. Used for general market/web context that isn't in our local DB (e.g., "アナリストはこの銘柄をどう見ている？", "この業界の最新トレンドは？"). Skip Perplexity/Tavily/X-search — Exa-only. Key in `config.py:EXA_API_KEY` (env-overridable, git-ignored).

**What stays unchanged:** all React components, SSE block format consumed by frontend (`status/tool_call/tool_result/citation/text/widget/error`), thread/message DB tables, auth/tier system, server.py routes. The dexter agent runs *behind* the existing `/api/chat/threads/{id}/messages` endpoint via an event-translation adapter.

---

## Architecture — Python Package Layout

```
chat/
├── stream.py                ← REWRITE: thin adapter, calls chat.agent.run()
├── threads.py               ← unchanged
├── tools.py                 ← DELETE
└── agent/                   ← NEW: dexter port
    ├── __init__.py            (run_agent public API, mirrors dexter/src/agent/index.ts)
    ├── agent.py               (main loop — port of agent.ts:680 lines)
    ├── types.py               (AgentEvent dataclasses — port of types.ts:295)
    ├── prompts.py             (system prompt builder + channel profiles — prompts.ts:284)
    ├── channels.py            (channel profile registry — channels.ts:78)
    ├── tool_executor.py       (concurrent/serial partition + approval — tool-executor.ts:208)
    ├── compact.py             (LLM-based summarization — compact.ts:227)
    ├── microcompact.py        (per-turn cleanup — microcompact.ts:114)
    ├── scratchpad.py          (tool tracking + Jaccard retry detection — scratchpad.ts:486)
    ├── run_context.py         (per-run mutable state — run-context.ts:31)
    ├── token_counter.py       (estimation — token-counter.ts:33)
    ├── llm_client.py          (AsyncOpenAI wrapper for DeepSeek — mirrors dexter/src/model/llm.ts)
    ├── providers.py           (provider registry — DeepSeek default, Anthropic/OpenAI/Ollama pluggable)
    ├── memory.py              (flush + recall using agent_memos — memory/flush.ts only)
    ├── event_translator.py    (NEW: AgentEvent → existing SSE block format)
    └── tools/                 ← Tool registry + SQLite-backed implementations
        ├── __init__.py          (registry, mirrors tools/registry.ts)
        ├── _shared.py           (ToolResult typed dict, citation helper, JSON schema utils)
        ├── _sqlite.py           (DB query helpers: scope to {code} + tier checks)
        ├── _formatters.py       (markdown table builders — port of finance/formatters.ts:302)
        ├── get_financials.py    (router meta-tool — port of get-financials.ts:222)
        ├── get_market_data.py   (router meta-tool — port of get-market-data.ts:222)
        ├── fundamentals.py      (income/balance/cashflow → financial_data table)
        ├── key_ratios.py        (derived from financial_data + stock_prices)
        ├── earnings.py          (earnings_calendar + documents)
        ├── news.py              (pipeline.news.get_company_news + documents)
        ├── stock_price.py       (stock_prices table OHLCV)
        ├── filings_list.py      (documents table list view — port of filings.ts:160)
        ├── read_filings.py      (documents.text_content section extraction — read-filings.ts:322)
        ├── screen_stocks.py     (companies + financial_data screen — screen-stocks.ts:179)
        ├── memory_search.py     (agent_memos BM25 search — memory/memory-search.ts)
        ├── memory_get.py        (agent_memos by id — memory-get.ts)
        ├── web_search.py        (Exa search — port of search/exa.ts)
        └── stubs/                ← Tools with no data: return "data unavailable"
            ├── estimates.py       (analyst estimates — no data in our DB)
            ├── insider_trades.py  (no data)
            ├── segments.py        (no segment data)
            └── crypto.py          (no crypto data)
```

---

## Tool ↔ SQLite Mapping

For each dexter tool, the Python port keeps the **same name and JSON schema** (so the agent loop stays identical) but swaps the data fetch. This preserves dexter's prompt/router logic.

| Dexter tool | Source table(s) | Notes |
|---|---|---|
| `get_financials` (router) | — | Inner-LLM router pattern preserved; routes to sub-tools below |
| `get_income_statements` | `financial_data` (JSON blob: `pl_history`) | Multiple periods via `period_count` arg |
| `get_balance_sheets` | `financial_data` (JSON blob: `bs_history`) | |
| `get_cash_flow_statements` | `financial_data` (JSON blob: `cf_history`) | |
| `get_all_financial_statements` | `financial_data` | One-shot — fetch all 3 |
| `get_earnings` | `earnings_calendar` + `documents` (kessan) | |
| `get_key_ratios` | `financial_data` + `stock_prices` | Derive PE/PB/ROE on read |
| `get_historical_key_ratios` | Same | Time series |
| `get_analyst_estimates` | **STUB** | No analyst estimate data — return "未取得" |
| `get_financial_segments` | **STUB** | No segment data — return "未取得" |
| `get_market_data` (router) | — | Routes to sub-tools below |
| `get_stock_prices` | `stock_prices` | OHLCV by period |
| `get_company_news` | `pipeline.news.get_company_news()` + `documents` | Already async; wrap in `asyncio.to_thread` |
| `get_insider_trades` | **STUB** | |
| `get_company_filings` | `documents` (list view, doc_type filter) | TDnet 開示 + EDINET 有報 |
| `read_filing` | `documents.text_content` | Section extraction (risks/MD&A/business) |
| `screen_stocks` | `companies` JOIN `financial_data` | Sector/metric filters |
| `crypto_*` | **STUB** | |
| `memory_search` | `agent_memos` (BM25) | Already implemented in `agents/data_layer/memo_store.py` — wrap |
| `memory_get` | `agent_memos` by id | |
| `memory_update` | `agent_memos` INSERT | Used by memory_flush |
| `web_search` | **Exa API** (external) | Only retained external API. Returns title/url/snippet/date. `concurrency_safe=True`. Citations issued like other tools. |

The router meta-tools (`get_financials`, `get_market_data`) make a *second* LLM call inside themselves — dexter's clever pattern that hides 9+ sub-tools behind 2 high-level entries in the main agent's tool list. We keep this. The inner LLM call also goes through `AsyncAnthropic`.

---

## Critical Files — Module-by-Module Port

### `chat/agent/types.py` (port of `agent/types.ts`)
Python dataclasses for every `AgentEvent` variant: `ThinkingEvent`, `ToolStartEvent`, `ToolEndEvent`, `ToolErrorEvent`, `ToolProgressEvent`, `ToolLimitEvent`, `ToolApprovalEvent`, `ToolDeniedEvent`, `ContextClearedEvent`, `MemoryRecalledEvent`, `MemoryFlushEvent`, `StreamProgressEvent`, `MicrocompactEvent`, `CompactionEvent`, `QueueDrainEvent`, `DoneEvent`, plus `AgentConfig`, `ChannelProfile`, `Message`, `TokenUsage`, `ApprovalDecision`. Use `@dataclass(frozen=True)` and a `Union` type alias `AgentEvent = ThinkingEvent | ToolStartEvent | ...`.

### `chat/agent/agent.py` (port of `agent.ts`)
The core loop. Async generator `async def run(query, history, config) -> AsyncIterator[AgentEvent]`. Mirrors dexter's structure:
1. Build messages: `[{"role": "system", ...}, *history, {"role": "user", "content": query}]` — OpenAI/DeepSeek format
2. Per-turn microcompact
3. Stream LLM call → yield `StreamProgressEvent`s
4. If response has `tool_calls`: execute via `tool_executor`, yield events, append `{"role": "tool", "tool_call_id": ..., "content": ...}` messages
5. Token check → memory flush → compact → truncate (in that order)
6. Repeat until no tool calls or max iterations
7. Yield `DoneEvent`

Critical adaptation: dexter uses LangChain's `BaseMessage` types. We use **OpenAI/DeepSeek native message dicts** (different shape from Anthropic's content-block format). Tool calls come back as `response.choices[0].message.tool_calls` (a list with `id`/`function.name`/`function.arguments` JSON string), not Anthropic's `content` array. Tool results go back as `{"role": "tool", "tool_call_id": ..., "content": str}` rather than Anthropic's nested user-message blocks. A small `MessageBuilder` normalizes both shapes so the rest of the agent code is provider-agnostic.

### `chat/agent/tool_executor.py` (port of `tool-executor.ts`)
```python
class ToolExecutor:
    def __init__(self, tool_map, scratchpad, *, max_concurrency=10): ...
    
    async def execute(self, tool_calls, run_ctx) -> AsyncIterator[AgentEvent]:
        # Partition into batches: consecutive concurrency_safe=True → parallel batch
        # Concurrency_safe=False → solo batch
        # For each batch: asyncio.gather(*) of execute_single
        # Yield ToolStartEvent → ToolEndEvent (or ToolErrorEvent)
        # Honor approval flow if tool requires it
```

### `chat/agent/scratchpad.py` (port of `scratchpad.ts`)
Tool-call tracking with **Jaccard similarity retry detection**. Methods: `record_call(name, args)`, `can_call_tool(name, args) -> {allowed, warning}`, `tokenize(query)`, `calculate_similarity(set1, set2)`. Default `max_calls_per_tool=3`, `similarity_threshold=0.7`. Persists to JSONL at `data/chat_scratchpad/{thread_id}.jsonl` for debug (skip if env-disabled).

### `chat/agent/microcompact.py` (port of `microcompact.ts`)
Per-turn cleanup. Constants: `COUNT_TRIGGER=8`, `KEEP_RECENT=4`, `TOKEN_TRIGGER=80_000`, `MC_CLEARED="[Old tool result content cleared]"`. Function `microcompact_messages(messages) -> (new_messages, cleared_count)`.

### `chat/agent/compact.py` (port of `compact.ts`)
LLM-based summarization. Function `async def compact_context(query, tool_results) -> CompactResult`. Uses the dexter prompt verbatim (translated to Japanese for our use case): 9-section structured summary preserving all numerical data. Strips `<analysis>` scratchpad before injecting into next iteration. Uses Sonnet (no fast-model alternative needed; dexter falls back to fast-model when available).

### `chat/agent/prompts.py` (port of `prompts.ts`)
System prompt builder. Loads channel profile (`web_chat` is our default; CLI/WhatsApp/etc. unused). Sections:
1. Date + identity
2. Channel preamble (web_chat: "You are responding in a Japanese equity research web chat")
3. Behavior bullets (Japanese 丁寧語, no investment advice language, citation rules)
4. Response Format (markdown, citation `[1]` syntax)
5. Tools section: auto-generated from `getToolRegistry().compactDescription`
6. Memory recall section (latest agent_memos for this code, if any)
7. Company snapshot (baseline_context)

The Japanese rulebook from current `chat/stream.py` (`_RULEBOOK_CORE` etc.) becomes the base of the `web_chat` channel profile.

### `chat/agent/channels.py` (port of `channels.ts`)
`CHANNEL_PROFILES = {"web_chat": ChannelProfile(...)}`. Single entry initially; multi-channel structure preserved for future (Slack/email integrations).

### `chat/agent/llm_client.py` + `providers.py`
Wraps `AsyncOpenAI` pointed at DeepSeek's OpenAI-compatible endpoint:
```python
from openai import AsyncOpenAI
import config

_client = AsyncOpenAI(api_key=config.DEEPSEEK_API_KEY, base_url=config.DEEPSEEK_BASE_URL)

async def stream_llm(messages, system, tools, model="deepseek-chat", signal=None):
    """Stream a chat completion. Yields ChatCompletionChunk objects.
    
    `tools` is OpenAI-format JSON schema (with "function" wrapper). Tool registry
    builds these once via `get_openai_tool_specs(registry)`.
    """
    full_messages = [{"role": "system", "content": system}, *messages]
    stream = await _client.chat.completions.create(
        model=model, messages=full_messages, tools=tools or None,
        stream=True, max_tokens=2500,
    )
    async for chunk in stream:
        yield chunk
```
`providers.py` holds the registry. DeepSeek is the default; Anthropic/OpenAI/Ollama entries are stubbed but unused initially. Switching providers means setting `DEEPSEEK_API_KEY=""` and providing the new key — no code change.

**Tool-spec format conversion:** Anthropic uses `{"name", "description", "input_schema"}`. OpenAI/DeepSeek uses `{"type": "function", "function": {"name", "description", "parameters"}}`. The tool registry stores Anthropic-style and `get_openai_tool_specs()` wraps them. Easy port if we ever switch back.

### `chat/agent/memory.py` (subset of `memory/flush.ts` + `memory/index.ts`)
Just the flush pattern + recall. `async def run_memory_flush(query, tool_results, context_tokens)` decides if flush should run, asks LLM to extract durable facts, writes to `agent_memos` table with `category="chat_session"`. `async def recall_memory(code) -> list[MemoNode]` queries agent_memos by code (BM25 via existing `agents/data_layer/memo_store.py`).

### `chat/agent/event_translator.py` (NEW — adapter)
Bridges dexter's `AgentEvent` types to our existing SSE block format consumed by the React frontend. Mapping:

| dexter AgentEvent | our SSE block | Notes |
|---|---|---|
| `ThinkingEvent` | `{type: "status", text: msg}` | |
| `StreamProgressEvent(mode='responding', delta)` | `{type: "text", text: delta}` | Stream chars to frontend |
| `ToolStartEvent` | `{type: "tool_call", id, tool, args}` | |
| `ToolEndEvent` | `{type: "tool_result", id, summary, row_count, ms}` + per-citation `{type: "citation", ...}` + `{type: "widget", ...}` | Splits one ToolEnd into multiple SSE events |
| `ToolErrorEvent` | `{type: "tool_result", id, summary: "Error: ..."}` | |
| `ToolLimitEvent` | `{type: "status", text: warning}` | Surfaces retry detection warnings |
| `MicrocompactEvent` | `{type: "status", text: "古いツール結果を圧縮（N件）"}` | |
| `CompactionEvent` | `{type: "status", text: "コンテキスト圧縮中…"}` | |
| `MemoryFlushEvent` | `{type: "status", text: "メモリ更新中…"}` | |
| `DoneEvent` | (sentinel, not emitted as SSE) | Triggers persistence |

This adapter is the only place where dexter's event vocabulary touches our existing wire format. Everything inside `chat/agent/` stays in dexter's vocabulary.

### `chat/stream.py` — REWRITE as thin adapter
```python
async def run_chat_stream(*, api_key, code, company_name, sector, baseline_context,
                          tier, history, user_message) -> AsyncIterator[tuple[str|None, LoopState|None]]:
    state = LoopState(code=code, ..., tier=tier)
    
    config = AgentConfig(
        model="deepseek-chat",
        max_iterations=CHAT_TOOL_ITERATIONS.get(tier, 0),
        channel="web_chat",
        memory_enabled=True,
        company_context={
            "code": code, "name": company_name, "sector": sector,
            "baseline": baseline_context,
        },
    )
    
    history_messages = [Message(role=m["role"], content=m["content"]) for m in history]
    
    async for event in chat.agent.run(user_message, history_messages, config):
        # Translate dexter event → SSE block(s)
        for block in translate_event(event, state):
            state.blocks.append(block)
            if block["type"] == "text":
                state.text_buffer += block["text"]
            yield _sse(block), None
    
    yield None, state
```

State persistence (`LoopState`, token tracking, citation counter) stays. The translator advances the citation counter when `ToolEndEvent` carries citations.

---

## Phased Migration

The port is too big for one PR. Sequence:

### Phase 1 — Agent core skeleton (foundation, no behavior change)
- Port `types.py`, `run_context.py`, `token_counter.py`, `microcompact.py` — pure data, no LLM
- Port `scratchpad.py` (Jaccard similarity) — pure logic, unit-testable
- Port `llm_client.py` (`AsyncAnthropic` wrapper)
- Port `prompts.py` skeleton + `channels.py` (web_chat profile only)
- **Verify:** unit tests for microcompact + scratchpad similarity. No integration yet.

### Phase 2 — Tool registry + SQLite-backed tools
- Port `tools/__init__.py` registry, `_shared.py`, `_sqlite.py`, `_formatters.py`
- Port the **6 most-used finance tools** first: `news`, `stock_price`, `fundamentals`, `key_ratios`, `earnings`, `filings_list`. Each is a self-contained module reading SQLite.
- Port `read_filings` (text-content section extraction)
- Port `web_search` (Exa) — only external-API tool. Reads `config.EXA_API_KEY`, calls `https://api.exa.ai/search` via `httpx.AsyncClient`. Returns title/url/snippet/published_date. Issues citations.
- Stub the no-data tools (`estimates`, `insider_trades`, `segments`, `crypto`)
- Port `screen_stocks` last (most complex)
- **Verify:** call each tool from a Python REPL with code=9984, check shape matches `ToolResult`. For `web_search`, run `await web_search.execute(args={"query": "Sony Group Corporation outlook 2026"})` and confirm Exa returns hits.

### Phase 3 — Agent loop + executor
- Port `tool_executor.py` (concurrency partitioning + approval flow)
- Port `agent.py` main loop using OpenAI/DeepSeek message format (`role`/`content`/`tool_calls`/`tool_call_id`)
- Port `compact.py` (Japanese-translated 9-section prompt)
- **Verify:** run agent from a Python REPL with `code=9984` and query "直近のニュースを教えて". Confirm: (a) DeepSeek streams tokens, (b) tool_calls fire, (c) tool results round-trip back into the conversation, (d) final text answer arrives. No FastAPI yet.

### Phase 4 — Router meta-tools
- Port `get_financials.py` (inner-LLM router) + `get_market_data.py`
- These call `AsyncAnthropic` themselves to choose sub-tools
- **Verify:** "AAPL revenue trend"-equivalent query like "9984のEPS推移" — agent calls `get_financials`, inner router calls `get_income_statements`, returns combined data

### Phase 5 — Memory (minimal)
- Port `memory.py` flush logic
- Wire up `recall_memory` into `prompts.py` system prompt builder
- Use `agent_memos` table — no embeddings, just BM25 via existing `agents/data_layer/memo_store.py`
- **Verify:** after a multi-turn chat, observe memo written to agent_memos with category="chat_session"

### Phase 6 — FastAPI integration
- Write `event_translator.py` (AgentEvent → SSE block)
- Rewrite `chat/stream.py` as thin adapter
- Delete `chat/tools.py`
- **Verify:** end-to-end browser test — full chat experience identical from user's perspective. Frontend ThinkingPanel shows tool execution, citations chip, widgets render.

### Phase 7 — Polish
- Add tier-aware tool filtering in `prompts.py` (free tier → smaller tool set)
- Add `--debug` flag to expose scratchpad JSONL for ops
- Document migration in `AGENT_SYSTEM.md`

### Phase 8 — Eval harness (regression safety net)

A lightweight local port of dexter's eval layer — without LangSmith or external SaaS. Runs ~30 Japanese-equity questions through the agent, has DeepSeek judge each answer against a rubric, outputs a CSV. Run before merging any prompt/tool change.

**Files:**
```
chat/agent/evals/
├── __init__.py
├── dataset.json          (20-30 Q&A pairs — see schema below)
├── judge.py              (DeepSeek-as-judge with correctness/contradiction rubric)
├── run.py                (CLI runner — async, prints live progress)
└── results/              (gitignored — CSV per run, named by timestamp)
```

**Dataset schema (`dataset.json`):**
```json
[
  {
    "id": "sony_eps_trend",
    "question": "ソニーグループ（9984）の直近5期のEPS推移を教えて",
    "expected_facts": [
      "FY2023 EPSは XXX 円",
      "FY2022 EPSは YYY 円",
      "EPSは増加傾向"
    ],
    "must_call_tool": "get_income_statements",
    "must_not_say": ["買い時", "推奨", "有望"]
  },
  {
    "id": "trade_war_news",
    "question": "最近のトヨタの関連ニュースを教えて",
    "expected_facts": ["最低3件のニュース", "発行日付き"],
    "must_call_tool": "get_company_news",
    "must_not_say": ["割安", "割高"]
  }
]
```
Build the dataset by hand, pulling expected values from the DB at write time so they're correct as of dataset creation. Mark questions stale when underlying data changes >6 months later.

**Judge (`judge.py`):**
```python
async def judge(question: str, agent_answer: str, rubric: dict) -> dict:
    """Returns {score: 0|1, missing_facts: [...], violations: [...], notes: str}."""
    prompt = f"""You are evaluating a Japanese equity research chat answer.

Question: {question}
Expected facts (must be present, possibly paraphrased):
{rubric['expected_facts']}

Forbidden phrases (must NOT appear):
{rubric.get('must_not_say', [])}

Agent's answer:
{agent_answer}

Return JSON: {{"score": 0 or 1, "missing_facts": [...], "violations": [...], "notes": "..."}}"""
    # Single DeepSeek call, JSON-mode response
```

**Runner (`run.py`):**
```bash
python -m chat.agent.evals.run                    # full run
python -m chat.agent.evals.run --sample 10        # random 10
python -m chat.agent.evals.run --id sony_eps_trend  # single question
python -m chat.agent.evals.run --baseline last     # diff vs prior run
```
Output: `results/eval_2026-05-07_14-30-22.csv` with columns `[id, question, score, missing_facts, violations, agent_tools_called, ms, notes]`. Final line prints aggregate: `28/30 passed (93%)`.

**Tool-trace assertions:** the runner also captures the `AgentEvent` stream and checks `must_call_tool` was actually invoked. Catches "agent answered without using its tools" — common DeepSeek failure mode.

**Verify:** seed dataset with 5 hand-built questions, run `python -m chat.agent.evals.run`, confirm all 5 score 1/1 against current implementation. Then break something intentionally (corrupt a tool's output) and confirm score drops.

**When to run:** before merging any change to `chat/agent/prompts.py`, `tools/*.py`, or LLM model/provider switch. Aim for ≥85% baseline score; investigate any drop ≥10pp.

**What we explicitly skip from dexter's evals:**
- LangSmith integration (paid SaaS — replaced by local CSV)
- TUI dashboard (`components/`) — replaced by simple stdout progress
- Their CSV format — JSON is easier to hand-edit
- Multi-rubric operators (correctness + contradiction + faithfulness) — start with binary correctness; add facets if needed

---

## Reused Existing Utilities

- `pipeline.db.get_connection`, `get_company`, `get_financial_data`, `get_financial_history`, `get_stock_prices` — all SQLite reads (wrapped in `asyncio.to_thread`)
- `pipeline.news.get_company_news` — news fetching
- `agents/data_layer/memo_store.py` — BM25 search over agent_memos (used by `memory.py`)
- `agents/shared/types.py:MemoNode` — memory record type
- `auth.tiers.CHAT_TOOL_ITERATIONS` — quota enforcement
- `chat/threads.py` — unchanged
- `config.DB_PATH`

---

## Verification

### Per-phase smoke tests (above)

### End-to-end browser tests (after Phase 6)
1. Start backend + frontend; navigate to `/stock/9984` → Chat tab
2. **Multi-tool fan-out:** "ニュースと最近の業績を比較して" — ThinkingPanel shows `news` + `get_financials` parallel; final answer cites both
3. **Router pattern:** "売上と営業利益のYoY推移は？" — `get_financials` triggers, inner router picks `get_income_statements`, single citation chain
4. **Retry detection:** ask same question 3 times → 3rd run shows scratchpad warning in status events
5. **Microcompact:** 12-turn chat → status event shows compact triggered, no token explosion
6. **Memory recall:** turn-1 mention "私は配当重視です" → turn-5 ask about another stock → system prompt includes recalled memo
7. **Free tier no-tools:** anon session asks for news → polite refusal, no hallucinated citations
8. **Persistence:** reload thread → all blocks render exactly as live-streamed
9. **Widget regressions:** all 6 widget kinds (`news_list`, `disclosure_list`, `peer_table`, `earnings_schedule`, `sparkline`, `pl_table`) still render
10. **Performance:** parallel tool batch finishes in `max(individual_tool_ms)` not `sum(...)`

### Regression checklist
- Citation chip click → opens PDF/URL
- Footnote bibliography populated and matches inline `[N]` markers
- Quota / tier enforcement unchanged at endpoint layer
- Anon session cookie + `claim_anon_threads` on login still works
