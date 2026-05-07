# Nikkei225 AI — Agent Architecture

Two distinct agent systems live in this repo:

1. **Chat Agent** (`chat/agent/`) — dexter-style streaming agent for
   real-time Q&A in the web UI. Single conversational turn, ~10–30s.
2. **Deep Research Agent** (`agents/`) — AutoFAS-style multi-phase
   research engine that produces full analyst reports. Iterative,
   ~3–5 min per run.

Both share the same SQLite DB and `agent_memos` cross-feed.

---

# 1. Chat Agent

Dexter-style streaming agent adapted for the Japanese equity research
domain. DeepSeek as the LLM, SQLite-first data fetch, Exa web search
fallback, typed SSE events to the React frontend.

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

---

# 2. Deep Research Agent (AutoFAS)

Multi-phase research pipeline that produces an analyst-grade report from
a free-form query. Iterative macro-agent reasoning + parallel sub-agent
execution + structured report composition.

```mermaid
flowchart LR
    User([User / API])

    subgraph P1["Phase 1 · Macro-Agent Loop · agents/research/"]
        direction LR
        Macro["Macro-Agent<br/>THINK → ASSIGN → CHECK"]
        Units["Analysis Units<br/>(parallel asyncio.gather)"]
        ICL["ICL Engine<br/>(institutional knowledge)"]

        Macro -->|tasks| Units
        Units -->|findings + themes| Macro
        ICL -->|past memos| Macro
    end

    subgraph P2["Phase 2 · Report Pipeline · agents/report/"]
        direction LR
        Planner["Planner<br/>(section outline)"]
        Writers["Section Writers<br/>(parallel per section)"]
        Editor["Editor<br/>(compose + polish)"]
        Renderer["Renderer<br/>(MD/HTML + widgets)"]

        Planner -->|section plans| Writers
        Writers -->|drafts| Editor
        Editor -->|ResearchReport| Renderer
    end

    subgraph Sources2["Data Sources"]
        direction TB
        SQLite2[("SQLite DB<br/>financial_data<br/>documents (有報/開示/kessan)<br/>stock_prices<br/>earnings_calendar")]
        Memos[("agent_memos<br/>(BM25 + cross-feed)")]
    end

    User -->|ResearchQuery| Macro
    Renderer -->|markdown / HTML| User

    Macro --> Memo["Memo Writeback<br/>generate_memo + save_research_memo"]
    Memo --> Memos
    Memos --> ICL

    Units -.->|fetches| SQLite2
    Units -.->|fetches| Memos
    Writers -.->|cite documents| SQLite2

    P1 --> P2

    classDef agent fill:#F4B89D,stroke:#A65A35,color:#000
    classDef pipe fill:#E8C5E8,stroke:#7A4A7A,color:#000
    classDef src fill:#A8C0DC,stroke:#3D5A80,color:#000
    classDef memo fill:#F2DDA0,stroke:#A6862F,color:#000
    class Macro,Units agent
    class Planner,Writers,Editor,Renderer pipe
    class SQLite2,Memos src
    class ICL,Memo memo
```

## Phase 1 — Macro-Agent Loop (`agents/research/`)

| Component | File | Role |
|---|---|---|
| Macro-Agent | `macro_agent.py:run()` | THINK→ASSIGN→CHECK loop (max iterations); decides what gaps to fill, when to stop |
| Analysis Unit | `analysis_unit.py:run()` | One LLM call per assigned `AnalysisTask`; returns findings + themes + referenced doc IDs + confidence |
| ICL Engine | `icl_engine.py:get_institutional_knowledge()` | Pulls relevant past memos for the company from `agent_memos` (BM25), formats them into the THINK prompt as prior context |
| Memo Generator | `memo_generator.py` | After loop completes, distills findings into a `MemoNode` and writes back to `agent_memos` for future runs to consume |

**Loop behavior:**
- `THINK` reads accumulated findings + identified themes + ICL → produces a directive
- If directive contains `SUFFICIENT` / `COMPLETE`, loop exits
- Otherwise `parse_assigned_tasks()` extracts up to N `AnalysisTask` objects
- All tasks run in parallel via `asyncio.gather([analysis_unit.run(t) for t in tasks])`
- Iteration N+1's THINK reads iteration N's findings — only across-iteration dependency

**Cross-feed loop (the AutoFAS insight):**
- Each completed run **writes back** its memo
- Next run's ICL **reads back** prior memos
- Knowledge accumulates per-company over time

## Phase 2 — Report Pipeline (`agents/report/`)

| Component | File | Role |
|---|---|---|
| Planner | `planner.py:plan_report()` | Takes findings + query → produces a list of `SectionPlan` (title, scope, focus_findings) |
| Section Writer | `writer.py:write_section()` | One LLM call per section; runs in parallel via `asyncio.gather`; reads only the relevant subset of findings + can cite document IDs |
| Editor | `editor.py:edit_report()` | Composes the executive summary, harmonizes tone across sections, fills metadata fields |
| Renderer | `renderer.py` | Pure-Python (no LLM) post-processor: replaces `{{KEY_METRICS}}`, `{{STOCK_CHART:9984:1y}}`, `{{PL_TABLE:9984:8}}` etc. markers in section bodies with real DB tables/charts. Outputs Markdown (for SPA) or HTML (for PDF export) |

**Why this split exists:**
- LLMs hallucinate when asked to write tabular data in prose. Solution: writers write prose with markers, renderer fills in real numbers from SQLite.
- Sections are independent → trivially parallelizable. 5 sections × 30s serial → ~30s parallel.
- Editor stays cheap because it sees compact section drafts, not raw findings.

## Data Layer (`agents/data_layer/`)

| Component | File | Role |
|---|---|---|
| Catalog | `catalog.py` | Document index — companies, doc_types, dates; injected into prompts so LLMs know what's available without paying for full text |
| Memo Store | `memo_store.py` | CRUD + BM25 search over `agent_memos` (SQLite-native FTS-equivalent via `rank_bm25`) |
| Tools | `tools.py` | Typed registry of data fetchers (financials, prices, news, disclosures, segments) — same primitives chat agent uses, but consumed differently |

## Substitutions vs the FinAgent Reference Spec

| FinAgent spec | What we use | Why |
|---|---|---|
| Neo4j knowledge graph | SQLite `agent_memos` + BM25 | No graph deployment overhead; BM25 is sufficient for memo recall |
| pgvector embeddings | BM25 (`rank_bm25`) | Memos are short, lexical match is fine |
| Anthropic API | Claude CLI subprocess (`agents/shared/llm_client.py`) | Reuses existing developer login; agents can swap to DeepSeek/OpenAI by editing one client |
| Redis task queue | FastAPI `BackgroundTasks` | Single-host deployment; no broker |
| SQLAlchemy ORM | `pipeline/db.py` raw SQL | Keeps the schema legible and the queries explicit |

## Trigger Surface

- **CLI:** `python -m agents.cli deep-research --code 9984 --query "OpenAI投資の持続性"`
- **HTTP:** `POST /api/agents/deep-research/{code}/generate` (server.py:3115) — runs in `BackgroundTasks`, status polled via `/status/{run_id}`, final report retrieved via `/api/agents/report/{code}/html` (rendered) or DB
- **Run audit:** every run logged to `agent_runs` table for observability

## Comparing the two agents

| | Chat Agent | Deep Research Agent |
|---|---|---|
| **Latency budget** | 10–30s (real-time UX) | 3–5 min (background job) |
| **Pattern** | Tool-use loop (LLM picks 1–N tools per turn) | THINK→ASSIGN→CHECK macro loop + parallel sub-agents |
| **Output** | Streaming SSE blocks (text + widgets + citations) | Structured `ResearchReport` (sections + metrics + citations) |
| **Iterations** | 1–5 per turn (tier-capped) | Up to ~5 macro iterations × N sub-agents |
| **Memory write** | Optional flush at end of session | **Mandatory** memo writeback for cross-feed |
| **Memory read** | At session start (recall) | Loop start via ICL engine |
| **Concurrency** | `asyncio.gather` of safe tools | `asyncio.gather` of analysis units & section writers |
| **LLM** | DeepSeek (OpenAI-compatible streaming) | Claude CLI (developer login) |
