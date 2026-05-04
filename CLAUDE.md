# CLAUDE.md — nikkei225_data_tools

## Project Overview

Nikkei225 AI — AI-powered Japanese equity research platform. Two layers, both built and running:

1. **Web service** — FastAPI (`server.py`) + React/Vite SPA (`web/`) + data pipeline (`pipeline/`). Earnings feed, stock pages, charts, chat, IR disclosures, index drill-down, sector heatmap, market intelligence, premium reports.
2. **Agent system** (`agents/`) — FinAgent-inspired dual-track research engine. Rapid rating (~20s) + Deep research (~3-5min), both exposed via CLI and `/api/agents/*` HTTP endpoints.

## Running locally

```bash
# Backend
source .venv/bin/activate && python server.py          # http://127.0.0.1:8000

# Frontend
cd web && npm run dev                                   # http://localhost:5173

# Agent CLI (local testing)
python -m agents.cli rapid-rating --code 9984
python -m agents.cli deep-research --code 9984 --query "OpenAI投資の持続性"

# Data sync (master orchestrator)
python sync_all.py                                      # full sync
python sync_all.py --step edinet --resume               # single step
```

## Tech stack

- **Backend**: Python 3.14 + FastAPI + SQLite (WAL mode) + Claude CLI subprocess
- **Frontend**: React 19 + Tailwind 4 + Vite + TypeScript (SPA, not Next.js)
- **Data**: `yfinance` for prices, EDINET for 有報, TDnet for 適時開示, JPX for flows, Google/Yahoo/JP RSS for news
- **LLM access**: Claude CLI only (`claude -p --output-format text`), wrapped via `agents/shared/llm_client.py`

## Data layer

### SQLite DB path (important — easy to get wrong)

```
nikkei225-ai/data/nikkei225ai.db      # real DB, ~500MB
data/nikkei225.db                     # vestigial empty file, ignore
```

`config.py` exports `DB_PATH` pointing to the real location. Always import from there:

```python
from config import DB_PATH
from pipeline.db import get_connection
```

### Current DB stats (as of 2026-04-18)

| Table | Rows | Notes |
|---|---|---|
| companies | 258 | Nikkei 225 + a few ETFs/delisted stragglers |
| stock_prices | 501,656 | OHLCV daily bars |
| financial_data | 291 | Latest financials per company (JSON blob) |
| documents | 13,479 | EDINET 有報 + TDnet 決算短信/適時開示 (unified) |
| reports | 712 | Premium analyst reports + AI summaries |
| earnings_calendar | 517 | Upcoming + recent earnings dates |
| agent_memos | 19 | Memo store for agent cross-feed |
| agent_runs | 16 | Audit log of agent runs (rapid_rating / deep_research) |
| watchlist | 1 | Single-user local tool, watchlist for one user |
| premium_reports | 3 | Gated premium content |
| premium_purchases | 2 | Unlock records |
| ai_summary_usage | 5 | Rate-limiting for free AI summaries |
| users | 0 | Table exists, not actively used (single-user local tool) |

IR disclosures (TDnet 適時開示) live inside `documents` with a `doc_type` column — there is no separate `ir_disclosures` table.

### Sync scripts

Data sync is split across two tiers:

**Root-level orchestrator:**
- `sync_all.py` — master sync, chains all steps with `--step <name>` + `--resume`
- `fetch_edinet.py` — EDINET 有報 fetcher (used by sync_all)
- `fetch_tdnet.py` — TDnet 決算短信/適時開示 fetcher
- `fetch_stock_prices.py` — yfinance daily OHLCV
- `fetch_macro.py` — macro indicators
- `tdnet_kessan_scraper.py` — TDnet earnings scraper
- `nikkei225_list.py` — Nikkei 225 constituent list
- `post_premium_report.py` — premium report upload tool

**scripts/ (standalone utilities):**
- `sync_jpx_flows.py` — JPX weekly 投資部門別売買状況 → `data/jpx_flows.json` (13-week window, idempotent). Schedulable via cron/launchd.

**data/ (cache files):**
- `jpx_flows.json` — weekly foreign investor flows
- `market_caps.json` — yfinance market cap snapshot (used by treemap)
- `edinet/`, `macro/`, `stock_prices/`, `tdnet/` — raw fetch staging

## Agent system (`agents/`)

Fully built. Two tracks share `agents/shared/` (types, llm_client, config) and `agents/data_layer/` (catalog, memo_store, tools).

**Track 1 — Rapid Rating** (linear, ~20s):
```
Financial Analyzer → Business Analyzer → Conclusion Deriver → Memo Writeback
```

**Track 2 — Deep Research (AutoFAS)** (iterative, ~3-5 min):
```
Macro-Agent (THINK→ASSIGN→CHECK) → Analysis Units → Report Planner → Section Writers → Editor
```

### Folder structure

```
agents/
├── shared/           # Pydantic types (single source of truth), LLM client, config
├── data_layer/       # Document catalog, memo store (SQLite + BM25), typed tool registry
├── financial/        # Stage 1: Financial Analyzer (metrics.py = pure Python math, no LLM)
├── business/         # Stage 2: Business Analyzer (6-section outline)
├── conclusion/       # Stage 3: Conclusion Deriver (POSITIVE/NEGATIVE rating)
├── rapid_rating/     # Pipeline orchestrator (chains 1→2→3→memo writeback)
├── research/         # AutoFAS: macro_agent, analysis_unit, icl_engine, memo_generator
├── report/           # Planner, section writer, editor, renderer (visual aids)
└── cli.py            # Local testing entry point
```

### Critical rules for agent code

1. **All types in `agents/shared/types.py`** — single source of truth. Import from there, never redefine.
2. **All LLM calls through `agents/shared/llm_client.py`** — wraps Claude CLI subprocess. Never call `subprocess.run(["claude"...])` directly.
3. **Agents are stateless functions**: `async def run(input, llm, config) -> output`. No class state between calls.
4. **Tools fetch data, LLM analyzes it**: call `tools.get_latest_financials(code)` and inject data into prompt. Never ask the LLM to "look up" data.
5. **Memo writeback is mandatory**: After Rapid Rating Stage 3, pipeline MUST save a `MemoNode` to `agent_memos`. This is the cross-feed that makes Deep Research smarter.
6. **Token budget**: keep prompts under 100K tokens. Inject catalog index (~50KB max), not full documents.
7. **Prompt templates**: each agent has prompts in `{module}/prompts/*.md`. Load from file, don't hardcode.
8. **Japanese output**: agent analysis output is in Japanese (丁寧語). Code identifiers and docstrings in English.
9. **No investment advice language**: 割安/買い時/有望/推奨/売り時 — never use these in agent output.
10. **Reports must include visual data** — never wall-of-text. See renderer pattern below.

### Report visual aids — the renderer pattern

Reports MUST contain tables, charts, and structured data alongside prose. Separation of concerns:

- **LLM agents** write prose with `{{DATA_MARKER}}` placeholders
- **Renderer** (`agents/report/renderer.py`) replaces markers with real data tables/charts from DB. Pure Python — no LLM calls.

Markers supported: `{{KEY_METRICS}}`, `{{STOCK_CHART:<code>:<timeframe>}}`, `{{PL_TABLE:<code>:<periods>}}`, `{{PROFIT_CHART:<code>}}`, `{{BS_TABLE:<code>}}`, `{{PEER_TABLE:<code>}}`, `{{RISK_MATRIX}}`, `{{DISCLOSURE_TABLE:<code>:<limit>}}`, `{{NEWS_TABLE:<code>:<limit>}}`.

Two output modes: Markdown (react-markdown, pipe tables) and HTML (PDF export, CSS + inline SVG).

### Infra substitutions (vs FinAgent reference spec)

| FinAgent spec | Our substitute |
|---|---|
| Neo4j graph | SQLite `agent_memos` table + BM25 search |
| pgvector embeddings | BM25 lexical search (`rank_bm25` library) |
| Anthropic API | Claude CLI (`claude -p --output-format text`) |
| Redis task queue | FastAPI `BackgroundTasks` |
| SQLAlchemy ORM | `pipeline/db.py` raw SQL |

FinAgent reference docs live at `/Users/apple/Downloads/finagent/` (`docs/ARCHITECTURE.md`, `INTERFACES.md`, `AGENT_PROMPTS.md`, `DATA_MODELS.md`, `BUILD_PHASES.md`). Only needed when extending the agent system with new stages/models.

## Web service

### Key backend endpoints (`server.py`, ~35 routes)

| Path | Purpose |
|---|---|
| `/api/search` | Company ticker/name search |
| `/api/market`, `/api/market/treemap` | Live indices, cap-weighted 225 treemap |
| `/api/index/{symbol}` | Index detail + bars |
| `/api/index/^N225/breadth` | 騰落レシオ, A/D, 52w highs/lows, Top-10 concentration |
| `/api/index/^N225/flows` | JPX weekly foreign-investor flows (reads `data/jpx_flows.json`) |
| `/api/index/{symbol}/insights` | Top movers + sector sentiment + upcoming earnings |
| `/api/earnings`, `/api/calendar` | Earnings feed + calendar grid |
| `/api/news/{code}`, `/api/disclosures` | News + IR disclosures |
| `/api/report/{code}`, `/api/chat/{code}` | Per-stock research + interactive chat |
| `/api/agents/rapid-rating/{code}` (POST/GET) | Kick off + poll rapid rating |
| `/api/agents/deep-research/{code}` (POST/GET) | Kick off + poll deep research |
| `/api/agents/deep-research/{code}/exists` | Existence probe (replaces HEAD, which FastAPI doesn't auto-handle) |
| `/api/agents/report/{code}/html` | Rendered HTML report |
| `/api/watchlist` (GET/POST/DELETE) | Local-user watchlist |
| `/api/premium/*` | Premium report upload + unlock |

### Frontend components (`web/src/components/`)

Recent additions, all rendered on the index detail page (`/index/^N225`):

- **`SectorTreemap.tsx`** — Finviz-style cap-weighted treemap. 3 color modes (株価変動/AI判定/決算サプライズ), period toggle (1d/1w/1m), 7-bucket discrete price scale with zero-band gray, color bar + badge legend (✓ AI強気, ✗ AI弱気, 📅 earnings-this-week, ⚡ YoY surprise). Fullscreen toggle via React Portal.
- **`MarketIntelligence.tsx`** — 2-card row: Market Breadth (騰落レシオ gauge + A/D + new highs/lows + Top-10 contribution) and Foreign Investor Flows (latest week + 13-week history bar chart + streak detection). Hover tooltips on every metric via `InfoTip`.
- **`IndexDetailPage.tsx`** — Hero + 8 period tabs + candles/line chart switch at 150-bar threshold + AI insights + embedded MarketIntelligence + SectorTreemap.

Agent-output components:
- **`RapidRatingCard.tsx`** — renders `ConclusionOutput`: rating badge + confidence bar, 4 metric boxes, weighted factor bars, collapsible detail sections.
- **`DeepResearchReport.tsx`** — renders `ResearchReport`: exec summary, key metrics, candlestick, markdown sections with data tables, bull/bear split, risks, citations.
- **`AgentReport.tsx`** — shell that fetches rapid+deep states in parallel and picks the right card.

Both agent cards are pure presentational — they receive structured data from `/api/agents/*` endpoints, no direct LLM calls.

### Design system

Read `DESIGN.md` before UI changes. Japanese conventions:

- **赤 = 上昇 (positive), 青 = 下降 (negative)** — inverted from Western red/green
- Noto Sans JP for body, monospace for numbers
- Kabutan-style sector abbreviations (電機/非鉄/情通/etc.) in tight spaces

## Root-level docs worth knowing

- `AGENT_BUILD_PLAN.md` — original design doc for agent system
- `AGENT_SYSTEM.md` — current agent workflow reference
- `FRONTEND_REDESIGN.md` — UI redesign spec
- `PRD.md` — product requirements
- `DESIGN.md` — design system + Japanese conventions

## gstack

Use the `/browse` skill from gstack for **all web browsing**. Never use `mcp__claude-in-chrome__*` tools.

### Available Skills

`/office-hours`, `/plan-ceo-review`, `/plan-eng-review`, `/plan-design-review`, `/design-consultation`, `/design-shotgun`, `/design-html`, `/review`, `/ship`, `/land-and-deploy`, `/canary`, `/benchmark`, `/browse`, `/connect-chrome`, `/qa`, `/qa-only`, `/design-review`, `/setup-browser-cookies`, `/setup-deploy`, `/retro`, `/investigate`, `/document-release`, `/codex`, `/cso`, `/autoplan`, `/plan-devex-review`, `/devex-review`, `/careful`, `/freeze`, `/guard`, `/unfreeze`, `/gstack-upgrade`, `/learn`

## Skill routing

When the user's request matches an available skill, ALWAYS invoke it using the Skill tool as your FIRST action. Do NOT answer directly, do NOT use other tools first.

Key routing rules:
- Product ideas, "is this worth building", brainstorming → invoke office-hours
- Bugs, errors, "why is this broken", 500 errors → invoke investigate
- Ship, deploy, push, create PR → invoke ship
- QA, test the site, find bugs → invoke qa
- Code review, check my diff → invoke review
- Update docs after shipping → invoke document-release
- Weekly retro → invoke retro
- Design system, brand → invoke design-consultation
- Visual audit, design polish → invoke design-review
- Architecture review → invoke plan-eng-review
- Save progress, checkpoint, resume → invoke checkpoint
- Code quality, health check → invoke health
