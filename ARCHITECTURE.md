# Nikkei225 AI — Chat Agent Architecture

Dexter-style agent adapted for the Japanese equity research domain. The
agent runs DeepSeek as the LLM, queries a local SQLite database first,
falls back to Exa web search for context our DB doesn't cover, and
streams typed SSE events to the React frontend.

```mermaid
flowchart LR
    User([User])

    subgraph Loop["Agent Loop · chat/agent/"]
        direction LR
        LLM["LLM<br/>DeepSeek<br/>(deepseek-chat)"]
        Tools["Tools / Routers /<br/>Sub-agents"]
        Pad["Scratchpad<br/>+ Microcompact<br/>+ Memory"]

        LLM -->|calls| Tools
        Tools -->|results| Pad
        Pad -->|prompt + context| LLM
    end

    subgraph Sources["Data Sources"]
        direction TB
        SQLite[("SQLite DB<br/>financial_data<br/>documents (kessan/有報/開示)<br/>stock_prices<br/>earnings_calendar<br/>agent_memos")]
        Exa[("Exa<br/>(web search)")]
        RSS[("Google News /<br/>Yahoo Finance JP /<br/>日系 RSS")]
    end

    User -->|query| LLM
    LLM -->|final answer| User
    Tools -->|fetches| Sources

    Loop --> Eval["Evaluation Layer<br/>chat/agent/evals/<br/>30 JP-equity Q&A · DeepSeek-as-judge"]

    classDef agent fill:#F4B89D,stroke:#A65A35,color:#000
    classDef pad fill:#F2DDA0,stroke:#A6862F,color:#000
    classDef src fill:#A8C0DC,stroke:#3D5A80,color:#000
    classDef eval fill:#A8C99D,stroke:#3F6B2E,color:#000
    class LLM,Tools agent
    class Pad pad
    class SQLite,Exa,RSS src
    class Eval eval
```

## Layer-by-layer

### Agent Loop (`chat/agent/`)

| Component | File | Role |
|---|---|---|
| `agent.py` | run() async generator | Streaming loop — sends messages to DeepSeek, dispatches tool calls, accumulates events |
| `llm_client.py` | DeepSeek wrapper | `AsyncOpenAI` pointed at `https://api.deepseek.com/v1` (OpenAI-compatible function calling + streaming) |
| `tool_executor.py` | concurrent partition | `concurrency_safe=True` tools run in parallel via `asyncio.gather`; unsafe ones run solo |
| `scratchpad.py` | tool tracking | Jaccard similarity (threshold 0.7) detects retry loops; warns but never blocks |
| `microcompact.py` | per-turn cleanup | Trims old `tool` messages past `KEEP_RECENT=4` once accumulated tool messages exceed `COUNT_TRIGGER=8` |
| `memory.py` / `memory_flush.py` | session memory | Recall: BM25 over `agent_memos` table at session start. Flush: extract durable user facts at session end |
| `event_translator.py` | wire-format adapter | `AgentEvent` → existing SSE block format (`status` / `tool_call` / `tool_result` / `citation` / `widget` / `text`) |

### Tools (`chat/agent/tools/`) — 5 top-level

| Tool | Type | Source | Notes |
|---|---|---|---|
| `get_market_data` | **router** | inner DeepSeek call | Routes to `news` / `stock_price` sub-tools in parallel |
| `get_financials` | **router** | inner DeepSeek call | Routes to `financial_history` / `earnings_calendar` / `disclosures` sub-tools |
| `read_filing` | leaf, slow | EDINET 有報 PDF text | `concurrency_safe=False` (multi-MB substring scan) |
| `web_search` | leaf | Exa API | Only external API call retained |
| `memory_search` | leaf | `agent_memos` (BM25) | Past chat sessions / agent memos for the company |

### Data Sources

- **SQLite** — `nikkei225-ai/data/nikkei225ai.db` — 258 companies, 13K+ documents, 500K+ price rows, financial_data parsed from 決算短信 PDFs
- **Exa** — web search for context not in our DB (analyst views, foreign press, industry trends)
- **RSS** — Google News + Yahoo Finance JP + 日系 RSS, fetched on-demand by `pipeline.news` (30-min in-process cache)

### Evaluation Layer (`chat/agent/evals/`)

- `dataset.json` — 30 hand-curated Japanese-equity Q&A pairs across 15 Nikkei 225 names
- `judge.py` — DeepSeek-as-judge using rubric of `expected_facts` + `must_not_say` (forbidden phrases like 買い時/推奨)
- `run.py` — CLI runner: full / `--sample N` / `--id ID`, outputs CSV under `results/`
- Tool-trace assertions verify `must_call_tool` was actually invoked (catches "agent answered from internal knowledge without using DB")

## Stream Wire Format

The agent emits typed events (`AgentEvent`) which the translator converts into the SSE block format the React frontend already understands:

```
status         "思考中…", "過去メモを3件参照"
tool_call      {id, tool, args}
tool_result    {id, summary, row_count, ms}
citation       {id, source_type, title, url, pdf_url, date}
widget         {kind, data}    ← news_list, pl_table, sparkline, etc.
text           streamed delta tokens
error          { text }
```

Same wire format as the legacy implementation — all React components in `web/src/components/chat/` (MessageList, ThinkingPanel, InlineWidget, CitationFootnotes, Collapsible) work unchanged.

## Differences vs Dexter Reference

| Dexter | Nikkei225 AI |
|---|---|
| Anthropic / OpenAI / Ollama via LangChain | DeepSeek native via raw OpenAI SDK |
| Financial Datasets API (US equities) | SQLite locally (Japanese equities, parsed from EDINET + TDnet) |
| Memory: vector embeddings + MMR + chunker | `agent_memos` table + BM25 only (no embeddings dependency) |
| LangSmith eval tracking | Local CSV + DeepSeek-as-judge |
| 18 finance sub-tools exposed flat | 5 top-level (2 routers hide 5 sub-tools); `web_search`, `read_filing`, `memory_search` direct |
| CLI TUI | Web SPA with SSE streaming |
| Filesystem / browser / cron tools | Skipped (no use case in chat) |
