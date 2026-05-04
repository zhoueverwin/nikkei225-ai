# FinAgent Build Plan — Claude Teams Execution

## Overview

Build the FinAgent dual-track system (Rapid Rating + Deep Research) using Claude Code teams. Each team member works on an isolated module with clear inputs/outputs.

**Working directory:** `/Users/apple/Desktop/nikkei225_data_tools/`
**Existing code to reuse:** `pipeline/db.py`, `pipeline/news.py`, `pipeline/ratios.py`, `pipeline/models.py`
**LLM backend:** Claude CLI (`claude -p --output-format text`)
**Reference spec:** `/Users/apple/Downloads/finagent/` (read the docs/ folder for architecture details)

### Key design principle: LLM writes prose, renderer injects data

Reports must NOT be wall-of-text. The LLM writes analysis sections with `{{DATA_MARKER}}` placeholders.
A post-processing renderer (`agents/report/renderer.py`) replaces markers with real tables/charts from the DB.
This produces reports with: key metrics boxes, P&L comparison tables, stock charts, peer tables, risk matrices.
See Team Member 6 PART C2 for full renderer spec.

---

## Step 1: Create the folder skeleton first

Before launching any team member, run this in your terminal:

```bash
mkdir -p agents/shared agents/data_layer agents/financial/prompts agents/business/prompts agents/conclusion/prompts agents/rapid_rating agents/research/prompts agents/report/prompts

touch agents/__init__.py agents/shared/__init__.py agents/data_layer/__init__.py agents/financial/__init__.py agents/business/__init__.py agents/conclusion/__init__.py agents/rapid_rating/__init__.py agents/research/__init__.py agents/report/__init__.py
```

Also add the DB tables needed:

```bash
cd /Users/apple/Desktop/nikkei225_data_tools
source .venv/bin/activate
python3 -c "
from pipeline.db import get_connection
conn = get_connection()
conn.executescript('''
CREATE TABLE IF NOT EXISTS agent_memos (
    id              TEXT PRIMARY KEY,
    memo_type       TEXT NOT NULL,
    company_id      TEXT,
    fiscal_period   TEXT,
    content         TEXT NOT NULL,
    parent_memo_id  TEXT,
    agent_id        TEXT NOT NULL,
    created_at      TEXT DEFAULT (datetime(\"now\"))
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id              TEXT PRIMARY KEY,
    run_type        TEXT NOT NULL,
    company_id      TEXT,
    query           TEXT,
    status          TEXT DEFAULT \"running\",
    result          TEXT,
    steps_log       TEXT,
    started_at      TEXT DEFAULT (datetime(\"now\")),
    completed_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_memos_company ON agent_memos(company_id);
CREATE INDEX IF NOT EXISTS idx_agent_memos_type ON agent_memos(memo_type);
''')
conn.close()
print('Agent tables created')
"
```

Also install BM25:
```bash
pip install rank_bm25
```

---

## Step 2: Launch Team Member 1 — `agents/shared/`

**This must complete before all others.**

### Prompt for Team Member 1:

```
You are building the shared foundation for a financial research agent system.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Reference architecture: /Users/apple/Downloads/finagent/docs/INTERFACES.md

Create these 3 files:

### File 1: agents/shared/types.py

ALL Pydantic models the agent system needs. This is the SINGLE SOURCE OF TRUTH for types.
Read /Users/apple/Downloads/finagent/docs/INTERFACES.md for the exact model definitions.

Required models (follow FinAgent naming exactly):
- DocType (enum: KESSAN_TANSHIN, YUHO, CHUKI_KEIKAKU, NEWS, IR_PRESENTATION)
- PeriodMetrics (fiscal_period, revenue, operating_profit, ordinary_profit, net_income, eps, dps)
- CompanyGuidance (fiscal_year, revenue_forecast, operating_profit_forecast, net_income_forecast)
- CalculatedMetric (name, value, unit, interpretation)
- FinancialAnalyzerInput (company_ticker, company_name, current_period, previous_quarter, same_quarter_last_year, company_guidance)
- FinancialAnalyzerOutput (company_ticker, fiscal_period, metrics dict, flags list, raw_analysis)
- ReportSection (title, content, section_type)
- BusinessAnalyzerInput (financial_output, qualitative_text, recent_news)
- BusinessAnalyzerOutput (company_ticker, fiscal_period, sections, positive_factors, negative_factors, raw_analysis)
- WeightedFactor (factor, weight, evidence)
- ConclusionInput (business_output)
- ConclusionOutput (company_ticker, fiscal_period, rating POSITIVE|NEGATIVE, rating_explanation, positive_factors, negative_factors, confidence)
- MemoContent (executive_summary, key_findings list, themes list, open_questions list, raw_text)
- MemoNode (id, memo_type, company_ticker, fiscal_period, content: MemoContent, generated_at, agent_id, parent_memo_id)
- AnalysisTask (task_id, description, target_company, required_doc_types, focus_areas)
- AnalysisUnitOutput (task_id, findings, referenced_doc_ids, themes_identified, confidence)
- MacroAgentState (query, iteration, accumulated_findings, identified_themes, coverage_assessment, status)
- ResearchQuery (query_text, target_companies, target_sectors, depth)
- ResearchReport (query, title, executive_summary, sections, memos_used, generated_at)
- LLMCallConfig (model, max_input_tokens, max_output_tokens, temperature, timeout_seconds)
- LLMResponse (content, input_tokens, output_tokens, model, latency_ms)

Use Pydantic v2 BaseModel. Type hints on everything. Default values where sensible.

### File 2: agents/shared/config.py

Simple config dataclass:
- DEFAULT_MODEL = "claude-sonnet-4-20250514"
- MAX_INPUT_TOKENS = 100_000
- MAX_OUTPUT_TOKENS = 8_192
- TEMPERATURE = 0.3
- CLI_TIMEOUT = 30
- MAX_MACRO_ITERATIONS = 6
- ICL_TOP_K = 8
- ANALYSIS_UNIT_MAX_DOCS = 5

### File 3: agents/shared/llm_client.py

Claude CLI wrapper. NOT Anthropic SDK.

class LLMClient:
    async def call(self, prompt: str, system_prompt: str = "", config: LLMCallConfig = None) -> LLMResponse:
        - Runs: subprocess.run(["claude", "-p", "--output-format", "text"], input=full_prompt, timeout=config.timeout_seconds)
        - full_prompt = system_prompt + "\n\n" + prompt (if system_prompt provided)
        - Estimates tokens: len(prompt) / 3.5 for input, len(response) / 3.5 for output
        - Measures latency in ms
        - Logs to stdout: [LLM] {latency}ms | ~{input_tokens} in | ~{output_tokens} out
        - Returns LLMResponse

Also provide a sync version:
    def call_sync(self, prompt, system_prompt="", config=None) -> LLMResponse:
        (same but without async)

Test by running: python -c "from agents.shared.llm_client import LLMClient; c = LLMClient(); print(c.call_sync('Say hello in Japanese'))"
```

---

## Step 3: Launch Team Members 2, 3, 4 (parallel, after Step 2 completes)

### Prompt for Team Member 2 — `agents/data_layer/`

```
You are building the data access layer for a financial research agent system.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Types file (already created): agents/shared/types.py — import all types from there.
Existing DB layer: pipeline/db.py — read this file first to understand available functions.
Existing news: pipeline/news.py — has get_company_news()
Existing ratios: pipeline/ratios.py — has build_metrics(), build_pl_table()

Create these 3 files:

### File 1: agents/data_layer/catalog.py

Wraps pipeline/db.py document queries into typed CatalogEntry objects.

Functions:
- get_catalog_for_company(code: str, doc_types: list[str] = None) -> list[dict]
    Queries documents table for all docs matching company + optional type filter.
    Returns list of {index_number (sequential), company_id, doc_type, title, filing_date, summary (first 100 chars of title)}.

- get_document_content(doc_id: str) -> dict | None
    Returns full document row from documents table.

- format_catalog_listing(entries: list[dict]) -> str
    Formats as:
    "#1 | トヨタ自動車 | 2026年3月期 Q2 | 決算短信 | Summary: ..."
    "#2 | トヨタ自動車 | 2025年3月期 | 有価証券報告書 | Summary: ..."
    One line per entry. ~100 bytes each. For injection into agent prompts.

### File 2: agents/data_layer/memo_store.py

SQLite-backed memo store. Uses the agent_memos table (already created).

Functions:
- save_memo(memo: MemoNode) -> str
    Insert into agent_memos. content field = JSON serialization of memo.content (MemoContent).
    Returns memo id.

- get_memos_for_company(code: str, memo_type: str = None, limit: int = 20) -> list[MemoNode]
    Query by company_id, optional memo_type filter, ordered by created_at DESC.

- search_memos(query: str, company: str = None, k: int = 5) -> list[MemoNode]
    BM25 search over memo content text.
    Install: pip install rank_bm25
    Usage:
      from rank_bm25 import BM25Okapi
      - Tokenize all memos' raw_text by splitting on whitespace
      - Build BM25 index
      - Query with tokenized query string
      - Return top-k results as MemoNode objects
    Filter by company if provided.

Import MemoNode, MemoContent from agents.shared.types.
Import get_connection from pipeline.db.

### File 3: agents/data_layer/tools.py

Typed tool registry that wraps pipeline/ functions into clean interfaces for agents.

class Tools:
    def __init__(self):
        pass  # stateless, creates DB connections per call

    def get_company(self, code: str) -> dict | None:
        # wraps pipeline.db.get_company

    def get_latest_financials(self, code: str) -> FinancialAnalyzerInput:
        # Queries pipeline.db.get_financial_data + get_financial_history
        # Builds FinancialAnalyzerInput with current_period, previous_quarter (if available), same_quarter_last_year (if available)
        # Maps raw JSON from DB into PeriodMetrics objects

    def get_financial_history(self, code: str, limit: int = 8) -> list[PeriodMetrics]:
        # wraps pipeline.db.get_financial_history, converts each row's data JSON to PeriodMetrics

    def get_prices(self, code: str, days: int = 60) -> list[dict]:
        # wraps pipeline.db.get_stock_prices

    def get_disclosures(self, code: str, types: list[str] = None, limit: int = 20) -> list[dict]:
        # Queries documents table for non-kessan_tanshin doc_types (業績修正, 自社株買い etc.)

    def get_news(self, code: str, limit: int = 15) -> list[dict]:
        # wraps pipeline.news.get_company_news

    def get_edinet_data(self, code: str) -> dict | None:
        # Queries documents table for doc_type='yuho', returns parsed metadata JSON

    def get_existing_report(self, code: str) -> dict | None:
        # Queries reports table for latest free-tier report

Import types from agents.shared.types.
Import DB functions from pipeline.db.
Import news from pipeline.news.
```

### Prompt for Team Member 3 — `agents/financial/`

```
You are building the Financial Analyzer agent — Stage 1 of the Rapid Rating pipeline.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Types: agents/shared/types.py (import FinancialAnalyzerInput, FinancialAnalyzerOutput, CalculatedMetric, LLMCallConfig)
LLM: agents/shared/llm_client.py (import LLMClient)
Reference: /Users/apple/Downloads/finagent/docs/AGENT_PROMPTS.md — read the Financial Analyzer section for expert guidance.

Create these files:

### File 1: agents/financial/metrics.py

Pure Python calculation functions. NO LLM calls. These produce deterministic numbers.

Functions:
- calc_yoy(current: float, prior: float) -> float | None
    (current - prior) / abs(prior) * 100. Returns None if prior is 0 or None.

- calc_qoq(current: float, prev_quarter: float) -> float | None
    Same formula as YoY but for quarter-over-quarter.

- calc_progress_rate(actual_cumulative: float, full_year_forecast: float, quarter: int) -> dict
    Returns {rate: float, expected: float, deviation: float}
    Expected: Q1=25%, Q2=50%, Q3=75%, Q4=100%
    Deviation = rate - expected (positive = ahead of plan)

- calc_margin(profit: float, revenue: float) -> float | None
    profit / revenue * 100

- detect_flags(metrics: dict[str, CalculatedMetric]) -> list[str]
    Check conditions and return flag strings:
    - "guidance_beat" if progress rate > expected + 5%
    - "guidance_miss" if progress rate < expected - 5%
    - "revenue_acceleration" if revenue YoY > 0 (growing)
    - "margin_expansion" if current op_margin > prior op_margin
    - "dividend_increase" if current DPS > prior DPS
    - "large_profit_swing" if |net_income YoY| > 50%

### File 2: agents/financial/analyzer.py

The Financial Analyzer agent function.

async def run(input_data: FinancialAnalyzerInput, llm: LLMClient, config: LLMCallConfig = None) -> FinancialAnalyzerOutput:
    1. Pre-compute all metrics using metrics.py (deterministic, no LLM needed for math)
       - YoY for: revenue, operating_profit, net_income, eps
       - Margins: operating_margin current vs prior
       - Progress rate if guidance available
    2. Detect flags
    3. Build prompt from system.md template + computed metrics + raw input data
    4. Call LLM to generate interpretation (what the numbers mean, not the numbers themselves)
    5. Parse LLM response + merge with pre-computed metrics
    6. Return FinancialAnalyzerOutput

### File 3: agents/financial/prompts/system.md

Expert guidance prompt. Content:

"You are a financial analyst specializing in Japanese equities.

You receive pre-computed financial metrics for a company. Your job is to INTERPRET the numbers, not recalculate them.

For each metric, provide a 1-sentence interpretation explaining:
- Whether the number is good or bad in context
- What might be driving it
- How it compares to the company's recent trend

Also identify the 2-3 most important takeaways from this earnings release.

RULES:
- Use the pre-computed numbers exactly. Do not recalculate.
- Reference specific numbers in your interpretations.
- 投資判断（買い時/売り時/有望/推奨）は使わない
- 日本語で回答
- Output as JSON matching the FinancialAnalyzerOutput schema."

### File 4: agents/financial/prompts/user.md

Template for user prompt (will be filled with actual data):

"会社: {company_name} ({company_ticker})
決算期: {fiscal_period}

【Pre-computed Metrics】
{metrics_json}

【Flags Detected】
{flags_list}

【Raw Financial Data】
Current period: {current_period_json}
Same quarter last year: {yoy_comparison_json}

Please interpret these results."

Test: python -c "from agents.financial.analyzer import run; import asyncio; asyncio.run(run(...))"
```

### Prompt for Team Member 4 — `agents/business/` + `agents/conclusion/`

```
You are building two agents: the Business Analyzer (Stage 2) and the Conclusion Deriver (Stage 3) of the Rapid Rating pipeline.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Types: agents/shared/types.py (import all needed types)
LLM: agents/shared/llm_client.py (import LLMClient)
Reference: /Users/apple/Downloads/finagent/docs/AGENT_PROMPTS.md — read Business Analyzer and Conclusion Deriver sections.

### PART A: agents/business/analyzer.py

async def run(input_data: BusinessAnalyzerInput, llm: LLMClient, config: LLMCallConfig = None) -> BusinessAnalyzerOutput:

Prompt must follow the 6-section outline from FinAgent:
1. 決算概要 (Earnings overview) — summarize key P&L changes
2. セグメント分析 (Segment analysis) — break down by business segment
3. 変動要因 (Change drivers) — why did profits change? One-time vs structural
4. 経営環境 (Business environment) — industry trends, macro factors
5. 経営者コメント (Management commentary) — key statements
6. 見通し評価 (Outlook assessment) — forward-looking positive and negative factors

Input: FinancialAnalyzerOutput (the numbers) + qualitative_text (from EDINET/earnings release) + recent_news
Output: BusinessAnalyzerOutput with 6 sections + positive_factors + negative_factors

Create: agents/business/prompts/system.md with the 6-section template and merging instructions:
"You receive quantitative analysis AND qualitative text. Your job is to EXPLAIN the numbers using the qualitative context. Don't just restate metrics — interpret them."

### PART B: agents/conclusion/deriver.py

async def run(input_data: ConclusionInput, llm: LLMClient, config: LLMCallConfig = None) -> ConclusionOutput:

Prompt must follow FinAgent's rating criteria:
- Extract every positive and negative factor from BusinessAnalyzerOutput
- Weight each factor by: (a) magnitude, (b) likelihood of persistence, (c) priced-in or surprising
- POSITIVE if: majority weighted factors positive AND no critical negatives
- NEGATIVE if: majority negative OR critical negative exists
- When borderline: lean toward direction of change

Output: ConclusionOutput with rating (POSITIVE|NEGATIVE), explanation, weighted factors, confidence (0.0-1.0)

Create: agents/conclusion/prompts/system.md with the exact rating criteria above.

Test both by chaining: FinancialAnalyzerOutput → BusinessAnalyzer → ConclusionDeriver
```

---

## Step 4: Launch Team Member 5 — `agents/research/` (after Step 2 + 3 complete)

### Prompt for Team Member 5:

```
You are building the Deep Research (AutoFAS) track of the agent system.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Types: agents/shared/types.py
LLM: agents/shared/llm_client.py
Data layer: agents/data_layer/ (catalog.py, memo_store.py, tools.py)
Reference: /Users/apple/Downloads/finagent/docs/ARCHITECTURE.md — read the "Deep Research Track" section carefully.

Create these files:

### File 1: agents/research/icl_engine.py

In-Context Learning engine. Retrieves relevant past memos for prompt injection.

def get_institutional_knowledge(query: str, company: str = None, k: int = 8) -> str:
    1. Call memo_store.search_memos(query, company, k)
    2. Format as "Institutional Knowledge" section:
       "## Institutional Knowledge\n\n"
       For each memo:
       "### Memo: {created_at} — {memo_type}\n"
       "Company: {company_ticker} | Period: {fiscal_period}\n"
       "{content.executive_summary}\n"
       "Key findings: {content.key_findings}\n"
       "Themes: {content.themes}\n\n"
    3. Return the formatted string (empty string if no memos found)

### File 2: agents/research/analysis_unit.py

Focused sub-agent: SELECT docs → ANALYZE → RETURN findings.

async def run(task: AnalysisTask, catalog, llm: LLMClient, config: LLMCallConfig = None) -> AnalysisUnitOutput:
    1. Get catalog listing for target company: catalog.get_catalog_for_company(task.target_company)
    2. Format catalog as compact index for prompt
    3. Build prompt: task description + catalog listing + focus areas
    4. Call LLM — it selects relevant doc IDs and analyzes them
    5. Parse response into AnalysisUnitOutput
    6. CRITICAL: do NOT inject full document text. Only catalog summaries. This manages token budget.

Create: agents/research/prompts/analysis_unit.md

### File 3: agents/research/macro_agent.py

THINK → ASSIGN → CHECK orchestrator loop.

async def run(query: ResearchQuery, tools, memo_store, llm: LLMClient, config: LLMCallConfig = None) -> list[AnalysisUnitOutput]:
    state = MacroAgentState(query=query, iteration=0, accumulated_findings=[], ...)

    # Get institutional knowledge
    icl = icl_engine.get_institutional_knowledge(query.query_text, company=query.target_companies[0] if query.target_companies else None)

    for i in range(config.max_iterations or 6):
        state.iteration = i
        state.status = "thinking"

        # THINK: review findings, identify gaps
        think_prompt = THINK_TEMPLATE.format(
            query=query.query_text,
            findings_so_far=format_findings(state.accumulated_findings),
            themes=state.identified_themes,
            institutional_knowledge=icl,
            iteration=i,
        )
        think_result = await llm.call(think_prompt)

        # CHECK: if response contains "SUFFICIENT", break
        if "SUFFICIENT" in think_result.content.upper():
            state.status = "complete"
            break

        # ASSIGN: parse tasks from think result
        tasks = parse_assigned_tasks(think_result.content)
        state.status = "assigning"

        # Execute each analysis unit
        for task in tasks:
            catalog = data_layer.catalog
            finding = await analysis_unit.run(task, catalog, llm, config)
            state.accumulated_findings.append(finding)
            # Update themes
            for theme in finding.themes_identified:
                if theme not in state.identified_themes:
                    state.identified_themes.append(theme)

    return state.accumulated_findings

Create: agents/research/prompts/think.md — the THINK phase prompt template.

### File 4: agents/research/memo_generator.py

Converts accumulated findings into a MemoNode for storage.

def generate_memo(company: str, fiscal_period: str, findings: list[AnalysisUnitOutput], query: str) -> MemoNode:
    1. Aggregate all findings into executive_summary (combine top findings)
    2. Collect all key_findings from each AnalysisUnitOutput
    3. Collect all themes
    4. Generate open_questions (gaps not covered)
    5. Return MemoNode with memo_type="deep_research"

def save_research_memo(memo: MemoNode, memo_store) -> str:
    Check for existing memo for same company — if exists, set parent_memo_id (append-only pattern)
    Save via memo_store.save_memo()
```

---

## Step 5: Launch Team Member 6 — `agents/report/` + `agents/rapid_rating/` + `agents/cli.py`

### Prompt for Team Member 6:

```
You are building the report generation layer, the rapid rating pipeline orchestrator, and the CLI testing tool.

Working directory: /Users/apple/Desktop/nikkei225_data_tools/
Types: agents/shared/types.py
LLM: agents/shared/llm_client.py
All agents already built: agents/financial/, agents/business/, agents/conclusion/, agents/research/

### PART A: agents/report/planner.py

async def plan_report(query: ResearchQuery, findings: list[AnalysisUnitOutput], llm: LLMClient) -> list[dict]:
    Takes research query + accumulated findings
    Returns a report outline: list of {title: str, brief: str, relevant_findings: list[int]}
    The LLM decides optimal section structure based on what was found.

### PART B: agents/report/writer.py

async def write_section(section_plan: dict, findings: list[AnalysisUnitOutput], llm: LLMClient) -> ReportSection:
    Writes one section of the report based on the plan and relevant findings.
    Output in Japanese, professional tone (丁寧語), with data citations.

### PART C: agents/report/editor.py

async def edit_report(sections: list[ReportSection], query: ResearchQuery, llm: LLMClient) -> ResearchReport:
    1. Assembles sections into full report
    2. Writes executive summary
    3. Adds bull case / bear case
    4. Adds key risks
    5. Polishes Japanese writing style
    6. Adds disclaimer: "本レポートは公開情報の機械的な整理・分析であり、投資助言ではありません。"
    Returns complete ResearchReport.

    CRITICAL: The editor must insert DATA MARKERS into the report where visual aids belong.
    These markers get replaced by the renderer (see PART C2 below) with real data tables/charts.

    The editor inserts these markers at appropriate locations in the report:
    - {{KEY_METRICS}} — after executive summary
    - {{STOCK_CHART:<code>:<timeframe>}} — e.g. {{STOCK_CHART:9984:6M}} after the overview section
    - {{PL_TABLE:<code>:<periods>}} — e.g. {{PL_TABLE:9984:4}} in the financial analysis section
    - {{PROFIT_CHART:<code>}} — after the P&L table
    - {{BS_TABLE:<code>}} — in the financial health section
    - {{PEER_TABLE:<code>}} — in the competitive analysis section
    - {{RISK_MATRIX}} — in the risk section
    - {{DISCLOSURE_TABLE:<code>:<limit>}} — recent IR disclosures (業績修正, 自社株買い etc.)
    - {{NEWS_TABLE:<code>:<limit>}} — recent news headlines

    The LLM writes the prose AROUND these markers. The renderer fills them with real data.

### PART C2: agents/report/renderer.py — VISUAL AIDS RENDERER (NEW)

This is the key file that transforms a text-only report into a data-rich report with tables and charts.

class ReportRenderer:
    """Replaces {{DATA_MARKERS}} in the report text with real data from the DB.

    Two output modes:
    1. Markdown mode (for web display via react-markdown) — tables as markdown, charts as descriptions
    2. HTML mode (for PDF export) — full HTML with inline CSS + SVG charts
    """

    def __init__(self, tools: Tools):
        self.tools = tools

    def render(self, report: ResearchReport, mode: str = "markdown") -> str:
        """Process the report text, replacing all {{MARKERS}} with data."""
        text = report.executive_summary + "\n\n"
        for section in report.sections:
            text += f"## {section.title}\n\n{section.content}\n\n"

        # Replace each marker type
        text = self._render_key_metrics(text)
        text = self._render_stock_charts(text, mode)
        text = self._render_pl_tables(text)
        text = self._render_profit_charts(text, mode)
        text = self._render_bs_tables(text)
        text = self._render_peer_tables(text)
        text = self._render_risk_matrix(text)
        text = self._render_disclosure_tables(text)
        text = self._render_news_tables(text)
        return text

    def _render_key_metrics(self, text: str) -> str:
        """Replace {{KEY_METRICS}} with a formatted metrics box.

        Example output (markdown):
        | 指標 | 値 |
        |---|---|
        | 株価 | ¥9,247 |
        | PER | 23.1倍 |
        | PBR | 2.8倍 |
        | 自己資本比率 | 12.4% |
        | 時価総額 | 13.5兆円 |
        | EPS | 1,558円 |
        | 配当利回り | 0.55% |
        | 直近60日変動 | +5.9% |
        """
        # Use regex to find {{KEY_METRICS}} or {{KEY_METRICS:<code>}}
        # Pull data from tools.get_latest_financials() + tools.get_prices()
        # Format as markdown table or HTML box
        ...

    def _render_stock_charts(self, text: str, mode: str) -> str:
        """Replace {{STOCK_CHART:9984:6M}} with chart data.

        Markdown mode: formatted text summary
          "直近6ヶ月の株価推移: 高値 ¥9,800 / 安値 ¥3,400 / 終値 ¥9,247 (+172%)"

        HTML mode: inline SVG candlestick chart (reuse CandlestickChart logic from web/src/components/)
        """
        ...

    def _render_pl_tables(self, text: str) -> str:
        """Replace {{PL_TABLE:9984:4}} with a multi-period P&L comparison table.

        Example output:
        | 項目 | 2024/3 Q2 | 2025/3 Q2 | 2026/3 Q2 | YoY |
        |---|---|---|---|---|
        | 売上高 | 3.10兆円 | 3.47兆円 | 3.74兆円 | +7.7% |
        | 営業利益 | 1,569億円 | 2,284億円 | 3,577億円 | +56.6% |
        | 最終利益 | -9,312億円 | 1.01兆円 | 2.92兆円 | +190.9% |
        | EPS | -635円 | 687円 | 1,558円 | +126.8% |
        """
        # Pull from tools.get_financial_history(code, limit=N)
        # Format as markdown table with yen formatting
        ...

    def _render_profit_charts(self, text: str, mode: str) -> str:
        """Replace {{PROFIT_CHART:9984}} with profit trend data.

        Markdown mode: bar-chart-as-text showing trend
        HTML mode: inline SVG bar chart
        """
        ...

    def _render_bs_tables(self, text: str) -> str:
        """Replace {{BS_TABLE:9984}} with balance sheet snapshot.

        | 項目 | 当期 | 前期 |
        |---|---|---|
        | 総資産 | 46.2兆円 | 44.5兆円 |
        | 自己資本 | 5.7兆円 | 4.9兆円 |
        | 自己資本比率 | 12.4% | 11.0% |
        """
        ...

    def _render_peer_tables(self, text: str) -> str:
        """Replace {{PEER_TABLE:9984}} with sector peer comparison.

        | 会社 | 株価 | PER | 営業利益率 | 最終利益YoY |
        |---|---|---|---|---|
        | ソフトバンクG | ¥9,247 | 23.1x | 8.4% | +190.9% |
        | KDDI | ¥4,850 | 14.2x | 18.7% | +2.0% |
        | NTT | ¥188 | 12.8x | 15.9% | +2.1% |
        """
        # Use tools.get_sector_peers(code) or query same-sector companies
        ...

    def _render_risk_matrix(self, text: str) -> str:
        """Replace {{RISK_MATRIX}} with a likelihood × impact grid.

        | リスク要因 | 可能性 | 影響度 | 総合 |
        |---|---|---|---|
        | OpenAI評価損 | 中 | 高 | ⚠️ 高 |
        | Arm株価下落 | 中 | 高 | ⚠️ 高 |
        | 規制強化 | 低 | 中 | 中 |
        """
        # Parse risk factors from the LLM text, format as matrix
        ...

    def _render_disclosure_tables(self, text: str) -> str:
        """Replace {{DISCLOSURE_TABLE:9984:10}} with recent IR disclosures.

        | 日付 | 種別 | タイトル |
        |---|---|---|
        | 2026-03-31 | 業績修正 | 通期業績予想の修正に関するお知らせ |
        | 2026-03-15 | 自社株買い | 自己株式取得に係る事項の決定 |
        """
        ...

    def _render_news_tables(self, text: str) -> str:
        """Replace {{NEWS_TABLE:9984:5}} with recent news headlines.

        | 日付 | 出典 | タイトル |
        |---|---|---|
        | 4/15 | 日経 | ソフトバンクG、OpenAI追加出資を検討 |
        | 4/14 | ロイター | AI投資競争激化、日本勢の動向 |
        """
        ...

IMPORTANT: The renderer is NOT an LLM agent. It's pure Python that queries the DB and formats tables.
No Claude CLI calls. This makes it fast (milliseconds) and deterministic.

For HTML mode, reuse the charting logic from:
- web/src/components/CandlestickChart.tsx (convert to Python SVG generation)
- web/src/components/FinancialCharts.tsx (convert to Python SVG generation)
- Or use a Python charting library (matplotlib with Japanese font support)

For markdown mode, just output markdown tables. Our React frontend already renders
markdown tables with Kabutan-density styling via react-markdown + custom component overrides.

### PART D: agents/rapid_rating/pipeline.py

The Rapid Rating orchestrator. Chains Stage 1 → 2 → 3 → memo writeback.

async def run_rapid_rating(code: str) -> ConclusionOutput:
    from agents.data_layer.tools import Tools
    from agents.data_layer.memo_store import save_memo
    from agents.financial.analyzer import run as run_financial
    from agents.business.analyzer import run as run_business
    from agents.conclusion.deriver import run as run_conclusion
    from agents.shared.llm_client import LLMClient
    from agents.shared.types import BusinessAnalyzerInput, ConclusionInput

    tools = Tools()
    llm = LLMClient()

    print(f"[Rapid Rating] Starting for {code}...")

    # Stage 1
    print("[Stage 1] Financial Analyzer...")
    fin_input = tools.get_latest_financials(code)
    fin_output = await run_financial(fin_input, llm)
    print(f"  Flags: {fin_output.flags}")

    # Stage 2
    print("[Stage 2] Business Analyzer...")
    edinet = tools.get_edinet_data(code)
    news = tools.get_news(code, limit=5)
    biz_input = BusinessAnalyzerInput(
        financial_output=fin_output,
        qualitative_text=edinet.get("description", "") if edinet else "",
        recent_news=[n["title"] for n in news] if news else [],
    )
    biz_output = await run_business(biz_input, llm)
    print(f"  Positive: {len(biz_output.positive_factors)}, Negative: {len(biz_output.negative_factors)}")

    # Stage 3
    print("[Stage 3] Conclusion Deriver...")
    conclusion = await run_conclusion(ConclusionInput(business_output=biz_output), llm)
    print(f"  Rating: {conclusion.rating} (confidence: {conclusion.confidence})")

    # Stage 4: Memo Writeback (CRITICAL)
    print("[Stage 4] Memo Writeback...")
    from agents.shared.types import MemoNode, MemoContent
    from datetime import datetime
    from uuid import uuid4
    memo = MemoNode(
        id=str(uuid4()),
        memo_type="rapid_rating",
        company_ticker=code,
        fiscal_period=conclusion.fiscal_period,
        content=MemoContent(
            executive_summary=f"Rating: {conclusion.rating}. {conclusion.rating_explanation}",
            key_findings=[f.factor for f in conclusion.positive_factors + conclusion.negative_factors],
            themes=[s.section_type for s in biz_output.sections],
            open_questions=[],
            raw_text=biz_output.raw_analysis,
        ),
        generated_at=datetime.utcnow(),
        agent_id="rapid_rating_pipeline",
    )
    save_memo(memo)
    print(f"  Memo saved: {memo.id}")

    return conclusion

### PART E: agents/cli.py

CLI entry point for local testing.

import argparse, asyncio

def main():
    parser = argparse.ArgumentParser(description="FinAgent CLI")
    sub = parser.add_subparsers(dest="command")

    # Rapid Rating
    rr = sub.add_parser("rapid-rating")
    rr.add_argument("--code", required=True)

    # Deep Research
    dr = sub.add_parser("deep-research")
    dr.add_argument("--code", required=True)
    dr.add_argument("--query", required=True)

    args = parser.parse_args()

    if args.command == "rapid-rating":
        from agents.rapid_rating.pipeline import run_rapid_rating
        result = asyncio.run(run_rapid_rating(args.code))
        print("\n" + "="*60)
        print(f"RATING: {result.rating}")
        print(f"CONFIDENCE: {result.confidence}")
        print(f"EXPLANATION: {result.rating_explanation}")
        print("="*60)

    elif args.command == "deep-research":
        from agents.research.macro_agent import run as run_research
        from agents.report.planner import plan_report
        from agents.report.writer import write_section
        from agents.report.editor import edit_report
        from agents.shared.types import ResearchQuery
        from agents.shared.llm_client import LLMClient
        from agents.data_layer.tools import Tools
        from agents.data_layer.memo_store import MemoStoreSQLite

        query = ResearchQuery(query_text=args.query, target_companies=[args.code])
        tools = Tools()
        memo_store = MemoStoreSQLite()
        llm = LLMClient()

        print(f"[Deep Research] {args.query} for {args.code}")
        findings = asyncio.run(run_research(query, tools, memo_store, llm))
        print(f"  Findings: {len(findings)}")

        plan = asyncio.run(plan_report(query, findings, llm))
        print(f"  Report sections: {len(plan)}")

        sections = []
        for p in plan:
            s = asyncio.run(write_section(p, findings, llm))
            sections.append(s)

        report = asyncio.run(edit_report(sections, query, llm))
        print("\n" + "="*60)
        print(report.title)
        print("="*60)
        print(report.executive_summary)
        for s in report.sections:
            print(f"\n## {s.title}")
            print(s.content)

if __name__ == "__main__":
    main()

Test commands:
  python -m agents.cli rapid-rating --code 9984
  python -m agents.cli rapid-rating --code 8058
  python -m agents.cli deep-research --code 9984 --query "OpenAI投資の持続性"
```

---

## Execution order

```
Step 1: Create folder skeleton (manual, 1 min)
Step 2: Team Member 1 → agents/shared/ (must finish first)
Step 3: Team Members 2, 3, 4 in PARALLEL:
        - TM2 → agents/data_layer/
        - TM3 → agents/financial/
        - TM4 → agents/business/ + agents/conclusion/
Step 4: Team Member 5 → agents/research/ (needs data_layer)
Step 5: Team Member 6 → agents/report/ + pipeline + cli (needs everything)
```

---

## Step 6: Web Components for Report Display (Team Member 6 or separate task)

The agent system produces structured Pydantic outputs (`ConclusionOutput`, `ResearchReport`). These need web-friendly display components, not just text dumps.

### Rapid Rating Web Component: `web/src/components/RapidRatingCard.tsx`

The rapid rating pipeline outputs `ConclusionOutput` which has structured data. Render it as a visual card:

```tsx
type RapidRatingProps = {
  companyName: string;
  code: string;
  fiscalPeriod: string;
  rating: "POSITIVE" | "NEGATIVE";
  confidence: number;  // 0.0-1.0
  ratingExplanation: string;
  metrics: { name: string; value: string; change: string }[];
  flags: string[];
  positiveFactors: { factor: string; weight: number; evidence: string }[];
  negativeFactors: { factor: string; weight: number; evidence: string }[];
  sections: { title: string; content: string }[];  // collapsible detail sections
};
```

**Layout (top to bottom):**

1. **Header bar**: company name + code + fiscal period + date

2. **Rating badge + metrics row** (side by side):
   - Left: big POSITIVE/NEGATIVE badge with confidence bar (55% → half-filled bar)
     - POSITIVE = green/red badge (Japanese: green for positive here, NOT stock color convention)
     - NEGATIVE = red badge
   - Right: 4 metric boxes (売上高, 営業利益, 純利益, EPS) each with value + YoY change

3. **Flags row**: small colored pills for each flag (revenue_acceleration, large_profit_swing etc.)

4. **Weighted factors section** (two columns or stacked):
   - ポジティブ要因: horizontal bar chart per factor, bar length = weight (0-1), green tint background
   - ネガティブ要因: same layout, red tint background
   - Each factor: weight bar + 1-line summary + evidence (expandable)

5. **Detail sections** (collapsible accordion):
   - 決算概要 / セグメント分析 / 変動要因 / 経営環境 / 経営者コメント / 見通し評価
   - Collapsed by default, click to expand
   - Content rendered via react-markdown

6. **Footer**: disclaimer + "Generated by FinAgent Pipeline" + timestamp

**Integration points:**
- API: `GET /api/agents/rapid-rating/{code}` returns the structured data
- Stock page: new tab or section showing the rapid rating card (alongside existing report sections)
- AI研究レポート tab: rapid ratings could appear as free previews

### Deep Research Web Component: `web/src/components/DeepResearchReport.tsx`

Renders the `ResearchReport` output (after renderer.py processes {{MARKERS}}):

```tsx
type DeepResearchProps = {
  title: string;
  executiveSummary: string;
  sections: { title: string; content: string }[];  // markdown with rendered tables
  bullCase: string;
  bearCase: string;
  keyRisks: string[];
  dataCitations: string[];
  generatedAt: string;
};
```

**Layout:**

1. **Cover**: title + date + "NIKKEI225 AI Deep Research" branding

2. **Executive Summary**: highlighted box with key takeaways

3. **Key Metrics Box**: auto-generated from {{KEY_METRICS}} marker (company snapshot)

4. **Stock Chart**: interactive candlestick (reuse existing CandlestickChart component)

5. **Sections**: each rendered with react-markdown
   - Tables render as Kabutan-density styled tables (existing custom components)
   - {{PL_TABLE}}, {{PEER_TABLE}} etc. already replaced by renderer.py before reaching frontend

6. **Bull/Bear split card**: two columns, green-tinted (bull) vs red-tinted (bear)

7. **Risk factors**: bullet list with severity indicators

8. **Data citations**: footer with source references

9. **Disclaimer**: standard legal text

**Both components are pure presentational.** They receive pre-processed data from the API and render it. No LLM calls from the frontend.

---

## Verification

After all team members finish:

```bash
# Test rapid rating
python -m agents.cli rapid-rating --code 9984
# Expected: POSITIVE (SoftBank massive profit growth)

python -m agents.cli rapid-rating --code 8058
# Expected: NEGATIVE (Mitsubishi declining profits)

# Test deep research
python -m agents.cli deep-research --code 9984 --query "OpenAI投資の持続性を評価"
# Expected: Multi-section report with bull/bear cases

# Verify memo cross-feed
python -m agents.cli deep-research --code 9984 --query "今後の成長ドライバー"
# Expected: THINK phase should reference the rapid rating memo from the first run
```
