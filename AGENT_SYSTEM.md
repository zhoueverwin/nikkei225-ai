# Agent System — Nikkei225 AI

AI-powered equity research pipeline for Japanese stocks. FinAgent-inspired dual-track architecture adapted to run on Claude CLI subprocess + SQLite + BM25.

---

## 1. Overview

Two independent tracks serve different user needs:

| Track | Latency | Purpose | Output |
|---|---|---|---|
| **Rapid Rating** | ~2 min (3 LLM calls) | Earnings-day speed · binary rating | POSITIVE / NEGATIVE with weighted factor breakdown |
| **Deep Research (AutoFAS)** | ~5–8 min (10–20 LLM calls) | Multi-question institutional-grade analysis | Multi-section HTML report with executive summary, bull/bear cases, data tables |

Both tracks share:
- Claude CLI as the LLM backend (no API key required)
- SQLite `agent_memos` table as cross-track knowledge store (replaces Neo4j in FinAgent spec)
- BM25 lexical retrieval (replaces pgvector in FinAgent spec)
- FastAPI BackgroundTasks (replaces Redis queue)

---

## 2. File Structure

```
agents/
├── __init__.py
├── cli.py                       ← local CLI for testing: python -m agents.cli rapid-rating --code 9984
│
├── shared/                      ← Single source of truth
│   ├── types.py                 ← ALL Pydantic models
│   ├── config.py                ← model name, token limits, timeouts
│   └── llm_client.py            ← Claude CLI subprocess wrapper
│
├── data_layer/                  ← Database access (read-only for agents)
│   ├── tools.py                 ← Typed tool registry (get_latest_financials, get_news, get_edinet_data, …)
│   ├── catalog.py               ← Document catalog CRUD
│   └── memo_store.py            ← Memo save + BM25 retrieval
│
├── financial/                   ← ═══════ Rapid Rating STAGE 1 ═══════
│   ├── analyzer.py              ← Pre-compute metrics → LLM interprets
│   ├── metrics.py               ← Pure Python: calc_yoy, calc_margin, calc_progress_rate, detect_flags
│   └── prompts/
│       ├── system.md
│       └── user.md
│
├── business/                    ← ═══════ Rapid Rating STAGE 2 ═══════
│   ├── analyzer.py              ← 6-section narrative analysis
│   └── prompts/
│       ├── system.md            ← 6-section template + POSITIVE_FACTORS/NEGATIVE_FACTORS output
│       └── user.md
│
├── conclusion/                  ← ═══════ Rapid Rating STAGE 3 ═══════
│   ├── deriver.py               ← Weights factors → POSITIVE or NEGATIVE with confidence
│   └── prompts/
│       ├── system.md            ← 3-axis weighting rules, critical-negative override
│       └── user.md
│
├── rapid_rating/                ← ═══════ Rapid Rating ORCHESTRATOR ═══════
│   └── pipeline.py              ← Chains Financial → Business → Conclusion → Memo Writeback
│
├── research/                    ← ═══════ Deep Research (AutoFAS) ═══════
│   ├── macro_agent.py           ← THINK → ASSIGN → CHECK loop (max 6 iterations)
│   ├── analysis_unit.py         ← SELECT → ANALYZE → RETURN sub-agent
│   ├── icl_engine.py            ← In-Context Learning: BM25 over past memos
│   ├── memo_generator.py        ← Converts findings → MemoNode → saved
│   └── prompts/
│       ├── think.md
│       └── analysis_unit.md
│
├── report/                      ← ═══════ Deep Research: Report Assembly ═══════
│   ├── planner.py               ← Outline 3–6 report sections
│   ├── writer.py                ← Writes one section at a time
│   ├── editor.py                ← Final polish + title + exec summary + bull/bear/risk + data markers
│   ├── renderer.py              ← Replaces {{DATA_MARKER}}s with real tables/charts (no LLM)
│   └── prompts/
│       ├── planner.md
│       ├── writer.md
│       └── editor.md
│
├── html_report.py               ← Rapid Rating HTML (+ 3-tier profit SVG chart)
└── pdf_report.py                ← Rapid Rating PDF (fallback, less maintained)
```

---

## 3. Rapid Rating — End-to-End

### 3.1 Orchestrator

**File:** `agents/rapid_rating/pipeline.py`

```
Stage 1: Financial Analyzer  →  Stage 2: Business Analyzer  →  Stage 3: Conclusion Deriver  →  Stage 4: Memo Writeback
(deterministic math + LLM)       (LLM narrative)                  (LLM decision)                   (save to agent_memos)
```

### 3.2 Stage 1 — Financial Analyzer

**Design principle:** LLM never does arithmetic. All math is pre-computed in pure Python (`agents/financial/metrics.py`), then handed to the LLM as structured JSON for interpretation.

**Pre-computed metrics** (from `_compute_metrics()`):
- **YoY growth**: 売上高 · 営業利益 · 純利益 · EPS
- **Margins**: 営業利益率 current vs prior
- **Dividend**: DPS current vs prior
- **Guidance progress rate** (uniquely Japanese): `actual ÷ full-year forecast` vs expected (Q1=25%, Q2=50%, Q3=75%, Q4=100%)

**Auto-detected flags** (from `detect_flags()`):

| Flag | Trigger |
|---|---|
| `guidance_beat` | 進捗率かい離 > +5pp |
| `guidance_miss` | 進捗率かい離 < −5pp |
| `revenue_acceleration` | revenue YoY > 0 |
| `margin_expansion` | operating margin up vs last year |
| `dividend_increase` | DPS up vs last year |
| `large_profit_swing` | \|net income YoY\| > 50% |

**Prompt — `agents/financial/prompts/system.md`:**

```markdown
You are a financial analyst specializing in Japanese equities.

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
```

**Prompt — `agents/financial/prompts/user.md`:**

```markdown
会社: {company_name} ({company_ticker})
決算期: {fiscal_period}

【Pre-computed Metrics】
{metrics_json}

【Flags Detected】
{flags_list}

【Raw Financial Data】
Current period: {current_period_json}
Same quarter last year: {yoy_comparison_json}

Please interpret these results and provide your analysis.
```

**Output:** `FinancialAnalyzerOutput` — typed Pydantic model with `metrics` dict + `flags` list + `raw_analysis` text.

### 3.3 Stage 2 — Business Analyzer

**Input:** Stage 1's financial analysis + qualitative text (EDINET `事業の内容` + `事業等のリスク`) + recent news headlines.

**Prompt — `agents/business/prompts/system.md`:**

```markdown
あなたは日本株専門のビジネスアナリストです。

定量分析（計算済み財務指標・フラグ）と定性テキスト（決算短信・ニュース）の2つを受け取ります。
あなたの仕事は、数字を定性情報で「説明」することです。指標を繰り返すだけでなく、解釈してください。
なぜ売上が伸びたのか？ 利益率の悪化は一時的か構造的か？ 経営者は何を強調したか？

以下の6セクション構成で分析を記述してください。各セクションは見出し行で始めてください。

## 1. 決算概要
損益計算書の主要変動を要約する。増収増益か、減収減益か、その規模感を示す。

## 2. セグメント分析
事業セグメント別の業績を分析する。情報がない場合は「セグメント情報なし」と記載。

## 3. 変動要因
利益変動の要因を分析する。一時的要因と構造的要因を区別する。

## 4. 経営環境
業界トレンド、競争環境、マクロ経済要因を分析する。

## 5. 経営者コメント
決算テキストやニュースから経営陣の重要な発言・方針を抽出する。情報がない場合は「経営者コメントなし」と記載。

## 6. 見通し評価
今後のポジティブ・ネガティブ要因を評価する。

---

6セクションの後に、以下の形式でファクターを列挙してください：

POSITIVE_FACTORS:
- ファクター1
- ファクター2

NEGATIVE_FACTORS:
- ファクター1
- ファクター2

ルール:
- 投資判断（買い時/売り時/有望/推奨/割安）は絶対に使わない
- 日本語（丁寧語）で回答
- 具体的な数値を参照して議論する
```

**Key design choice:** the **6-section output is machine-parsable via heading regex**, and the `POSITIVE_FACTORS`/`NEGATIVE_FACTORS` tails are extracted deterministically into structured lists for Stage 3.

**Output:** `BusinessAnalyzerOutput` — list of `ReportSection`s + `positive_factors` + `negative_factors` + `raw_analysis`.

### 3.4 Stage 3 — Conclusion Deriver (the scoring engine)

This is where **POSITIVE/NEGATIVE is decided**.

**Prompt — `agents/conclusion/prompts/system.md`:**

```markdown
あなたは日本株の決算評価を行うアナリストです。

Business Analyzerの6セクション分析を受け取り、総合評価を導出します。

### 評価基準

Business Analyzerの分析から全てのポジティブ・ネガティブ要因を抽出し、
各要因を以下の3軸で重み付けしてください：
(a) インパクトの大きさ（magnitude）
(b) 持続性の見込み（likelihood of persistence）
(c) 織り込み済みか新材料か（priced-in or surprising）

### 評価ルール
- POSITIVE: 重み付き要因の過半がポジティブ かつ 致命的ネガティブ要因（不正、規制措置、継続企業の疑義等）がない場合
- NEGATIVE: 重み付き要因の過半がネガティブ または 致命的ネガティブ要因が存在する場合
- 判断が微妙な場合: 変化の方向に寄せる（改善傾向ならPOSITIVE）

### 出力形式

以下のJSON形式で回答してください。JSONのみを出力し、他のテキストは含めないでください。

```json
{
  "rating": "POSITIVE or NEGATIVE",
  "rating_explanation": "評価理由を2-3文で説明",
  "positive_factors": [
    {"factor": "要因の説明", "weight": 0.0-1.0, "evidence": "根拠となるデータや事実"}
  ],
  "negative_factors": [
    {"factor": "要因の説明", "weight": 0.0-1.0, "evidence": "根拠となるデータや事実"}
  ],
  "confidence": 0.0-1.0
}
```

ルール:
- 投資判断（買い時/売り時/有望/推奨/割安）は絶対に使わない
- 日本語で回答
- weightは0.0〜1.0の範囲（1.0が最も重要）
- confidenceは評価の確信度（データが十分なら高く、不足なら低く）
```

#### Scoring principle (plain English)

Every factor (positive or negative) is weighted 0.0–1.0 on **three axes combined**:

1. **インパクト (magnitude)** — How much does this move earnings / valuation?
2. **持続性 (likelihood of persistence)** — Structural vs one-off?
3. **織り込み度 (priced-in vs surprising)** — New info vs already known?

A factor with all three strong → ~0.8–0.9 weight. Tiny + one-off + priced-in → ~0.1–0.2.

**Decision rule:**

```
POSITIVE  if  Σ(positive weights)  >  Σ(negative weights)   AND no fatal negative exists
NEGATIVE  if  Σ(negative weights)  ≥  Σ(positive weights)   OR  fatal negative exists

Fatal negatives include: 不正 (fraud), 規制措置 (regulatory action), 継続企業の疑義 (going-concern doubt)
Tie-breaker: direction of change wins (改善傾向 → POSITIVE)
```

**Only two buckets (no HOLD)** — intentional: forces a directional call rather than fence-sitting. Confidence (0.0–1.0) captures the uncertainty separately.

### 3.5 Stage 4 — Memo Writeback

After the rating is derived, the pipeline saves a `MemoNode` to the SQLite `agent_memos` table with:
- `executive_summary` — 2–3 sentence rating explanation
- `key_findings` — positive + negative factor texts
- `themes` — the 6 section types
- `raw_text` — full Business Analyzer 6-section output (for later BM25 retrieval)

**This is the cross-feed to Deep Research.** When a future Deep Research query runs on the same company or theme, its ICL engine retrieves relevant past memos via BM25 and prepends them to the THINK prompt — so the 10th research call is smarter than the 1st.

### 3.6 Storage

Each completed run persists to two places:

| Table | Purpose |
|---|---|
| `agent_runs` | One row per generation attempt. `result` column holds full JSON: rating, confidence, explanation, fiscal_period, positive_factors[], negative_factors[], sections[]. Status in {running, completed, failed}. |
| `agent_memos` | Append-only memo log. Read by ICL engine via BM25 lexical search. |

---

## 4. Deep Research (AutoFAS) — End-to-End

**File:** `server.py` `/api/agents/deep-research/{code}/generate` endpoint.

```
Macro-Agent (THINK → ASSIGN → CHECK loop, max 6 iters)
       │
       ↓  each iter spawns 1–3 Analysis Units
Analysis Unit (SELECT → ANALYZE → RETURN)
       │
       ↓  accumulates findings
Report Planner  (outline 3–6 sections)
       │
       ↓
Section Writers (one LLM call per section)
       │
       ↓
Editor  (title + exec summary + bull/bear/risk + data marker placement)
       │
       ↓
Renderer (deterministic — no LLM — replaces {{DATA_MARKER}}s with tables/charts)
       │
       ↓
HTML Report
```

### 4.1 Macro-Agent — THINK phase

**Prompt — `agents/research/prompts/think.md`:**

```markdown
You are conducting deep research on Japanese equities.

Research question: {query}

Iteration: {iteration} of maximum allowed

## Accumulated findings so far:
{findings_so_far}

## Themes identified: {themes}

{institutional_knowledge}

## Your task in this THINK phase:
1. Review what has been analyzed so far
2. Identify gaps -- what aspects haven't been explored?
3. Consider cross-company comparisons not yet made
4. Look for contradictions or tensions in the findings
5. Decide: is the research question adequately covered?

If the research is NOT adequately covered, specify 1-3 new analysis tasks:
TASK: [task description]
COMPANY: [company code or "all"]
FOCUS: [comma-separated focus areas]

If the research IS adequately covered, respond with: SUFFICIENT
```

**Key:** `{institutional_knowledge}` is injected by the ICL engine — it's a formatted summary of past memos retrieved via BM25 matching the query. This is how Deep Research benefits from prior Rapid Ratings.

### 4.2 Analysis Unit — worker agents

**Prompt — `agents/research/prompts/analysis_unit.md`:**

```markdown
You are a research analyst investigating a specific sub-topic about Japanese equities.

Available documents (select by index number):
{catalog_listing}

Your task: {task_description}
Focus areas: {focus_areas}

Instructions:
1. Select 2-5 relevant documents from the catalog above
2. Analyze them in the context of your task
3. Extract key findings, data points, and themes
4. Return your analysis in this format:

FINDINGS:
[Your detailed findings here]

REFERENCED_DOCS: [comma-separated doc index numbers, e.g., 1, 3, 5]

THEMES: [comma-separated theme names]

CONFIDENCE: [0.0-1.0 how confident you are in these findings]
```

**Token budget management:** each Analysis Unit receives the compact catalog listing (~50KB, not full document text). It selects 2–5 docs by index, and **only then** does the Analysis Unit loader pull in their text. This prevents context blowup on multi-document research.

### 4.3 Report Assembly

Three small LLM roles:

**Planner (`agents/report/prompts/planner.md`)** → produces section outline (3–6 sections).

**Writer (`agents/report/prompts/writer.md`)** → writes one section per call. Isolated so token costs scale linearly, not multiplicatively.

**Editor (`agents/report/prompts/editor.md`)** → final pass:
- Writes title (max 40 chars)
- 3–5 sentence executive summary
- 2–3 BULL_CASE bullets
- 2–3 BEAR_CASE bullets
- 2–3 KEY_RISKS bullets
- **Inserts data markers** at appropriate locations

**Available markers** (replaced by the Renderer without LLM involvement):

| Marker | Becomes | Data source |
|---|---|---|
| `{{KEY_METRICS}}` | Metrics box (株価, PER, PBR, 自己資本比率) | tools.get_latest_financials + prices |
| `{{STOCK_CHART:<code>:<timeframe>}}` | Stock price SVG chart | tools.get_prices |
| `{{PL_TABLE:<code>:<periods>}}` | Multi-period P&L comparison | tools.get_financial_history |
| `{{PROFIT_CHART:<code>}}` | Revenue/profit trend chart | tools.get_financial_history |
| `{{BS_TABLE:<code>}}` | Balance sheet snapshot | tools.get_latest_financials |
| `{{PEER_TABLE:<code>}}` | Sector peer comparison | same-sector companies |
| `{{RISK_MATRIX}}` | Likelihood × Impact grid | parsed from LLM risk text |
| `{{DISCLOSURE_TABLE:<code>:<limit>}}` | Recent IR disclosures | tools.get_disclosures |
| `{{NEWS_TABLE:<code>:<limit>}}` | Recent news headlines | tools.get_news |

**Why the marker pattern?** Two failure modes solved at once:
1. LLMs hallucinate numbers → we never ask them to emit tables, only placeholders
2. LLMs waste tokens rendering tables → we never pay for that output

---

## 5. Shared Infrastructure

### 5.1 Types — `agents/shared/types.py`

All Pydantic models in one file. Single source of truth. Some key ones:

```python
class CalculatedMetric(BaseModel):
    name: str
    value: float
    unit: str  # "percent", "yen", "times", …
    interpretation: str = ""

class FinancialAnalyzerOutput(BaseModel):
    company_ticker: str
    fiscal_period: str
    metrics: dict[str, CalculatedMetric]
    flags: list[str]
    raw_analysis: str

class ReportSection(BaseModel):
    section_type: str  # earnings_overview / segment_analysis / …
    title: str
    content: str

class BusinessAnalyzerOutput(BaseModel):
    company_ticker: str
    sections: list[ReportSection]
    positive_factors: list[str]
    negative_factors: list[str]
    raw_analysis: str

class WeightedFactor(BaseModel):
    factor: str
    weight: float  # 0.0–1.0
    evidence: str

class ConclusionOutput(BaseModel):
    fiscal_period: str
    rating: str  # POSITIVE | NEGATIVE
    rating_explanation: str
    positive_factors: list[WeightedFactor]
    negative_factors: list[WeightedFactor]
    confidence: float  # 0.0–1.0

class MemoNode(BaseModel):
    id: str
    memo_type: str  # rapid_rating | deep_research
    company_ticker: str
    fiscal_period: str
    content: MemoContent
    generated_at: datetime
    agent_id: str
```

### 5.2 LLM Client — `agents/shared/llm_client.py`

Wraps `claude -p --output-format text` subprocess. **Never** uses the Anthropic SDK directly — this keeps deployment free of API-key management.

```python
result = subprocess.run(
    ["claude", "-p", "--output-format", "text"],
    input=full_prompt,
    capture_output=True,
    text=True,
    timeout=cfg.timeout_seconds,
)
```

Logs per call: `[LLM] {latency_ms} | ~{in_tokens} in | ~{out_tokens} out`.

### 5.3 Data Layer — `agents/data_layer/tools.py`

Typed tool registry. All agents receive `Tools()` instance and call these to fetch data:

```python
tools.get_company(code) -> dict
tools.get_latest_financials(code) -> FinancialAnalyzerInput
tools.get_financial_history(code, limit=5) -> list[PeriodMetrics]
tools.get_prices(code, days=60) -> list[dict]
tools.get_disclosures(code, limit=20) -> list[dict]
tools.get_news(code, limit=15) -> list[dict]
tools.get_edinet_data(code) -> dict | None
tools.get_existing_report(code) -> dict | None
```

**Rule:** tools fetch, LLMs analyze. Agents never ask the LLM to "look up" data.

---

## 6. HTTP API Endpoints

```
POST /api/agents/rapid-rating/{code}/generate
   → kicks off background task, returns {run_id}

GET  /api/agents/rapid-rating/{code}/status/{run_id}
   → {status: running|completed|failed, result: {...}}

GET  /api/agents/report/{code}            ← JSON summary (memo content)
GET  /api/agents/report/{code}/html       ← Full HTML report

POST /api/agents/deep-research/{code}/generate
GET  /api/agents/deep-research/{code}/status/{run_id}
GET  /api/agents/deep-research/{code}/html

GET  /api/agents/runs/{code}/active       ← list in-flight runs
```

Background tasks run via FastAPI `BackgroundTasks` (instead of Redis/Celery). Status polled via `agent_runs` table.

---

## 7. How to Run Locally

**Prerequisite:** Claude CLI installed and configured (`which claude` returns a path).

```bash
# Prerequisites
cd /Users/apple/Desktop/nikkei225_data_tools
source .venv/bin/activate

# One-shot test via CLI
python -m agents.cli rapid-rating --code 9984
python -m agents.cli rapid-rating --code 6861
python -m agents.cli deep-research --code 7203 --query "EV戦略の競争力"

# Or via the web UI
python server.py      # backend on :8000
cd web && npm run dev # frontend on :5173
# Visit http://localhost:5173/stock/9984 → click "Rapid Rating"
```

Typical runtimes:
- Rapid Rating: 60–120 s (3 LLM calls sequential)
- Deep Research: 5–10 min (10–20 LLM calls, mostly sequential)

---

## 8. Key Design Principles

1. **Separation of concerns**: math in Python (exact, fast, reproducible), interpretation in LLM (nuance, synthesis). The LLM never does arithmetic.

2. **Typed contracts between stages**: every agent input/output is a Pydantic model. Pipeline breakage is caught at validation, not at runtime downstream.

3. **Japanese GAAP awareness**: 経常利益, 進捗率, 業績予想 built-in as first-class concepts. 赤=positive, 青=negative color convention preserved through the renderer.

4. **Critical-negative override in scoring**: prevents one good headline from masking fraud/compliance issues.

5. **Binary rating (no HOLD)**: forces the AI to commit. Confidence handles "fence-sitting" separately.

6. **Compliance-safe prompts**: `投資判断（買い時/売り時/有望/推奨/割安）は絶対に使わない` repeated in every system prompt. No investment-advice framing.

7. **Cross-feed via memos**: every Rapid Rating saves a MemoNode. Every Deep Research THINK phase reads relevant memos via BM25. Intelligence compounds across sessions.

8. **Data markers for reports**: LLMs emit placeholders; deterministic renderer injects real tables. Eliminates hallucinated numbers + saves output tokens.

9. **Token budget discipline**: Analysis Units receive compact catalog index (~50KB), not full documents. They select 2–5 docs by index; only then is text loaded.

10. **No API-key dependency**: Claude CLI subprocess means no `ANTHROPIC_API_KEY` in any env. Same deployment runs offline-capable (on the Claude Max user's machine).

---

## 9. Known Limitations & Future Work

- **Cash flow in 決算短信 parser is sparse** (~1% coverage). Deep Research has to supplement from EDINET 有報 CF aggregates.
- **Segment data extraction** is still manual-heavy. The Business Analyzer often marks "セグメント情報なし".
- **Only 225 companies** (Nikkei 225). Expanding to TOPIX 500 requires proportional EDINET data work.
- **Binary rating** is a product decision, not a technical limit. A 5-level scale could be added by adjusting the Conclusion Deriver prompt.
- **Deep Research max 6 iterations** — deliberate ceiling to bound cost. Could be raised if a "premium" tier is desired.

---

## 10. File Quick-Reference

| What you want to change | File to edit |
|---|---|
| Add a new financial flag | `agents/financial/metrics.py` (`detect_flags()`) |
| Change the 6-section structure | `agents/business/prompts/system.md` |
| Change POSITIVE/NEGATIVE rules | `agents/conclusion/prompts/system.md` |
| Add a new data marker | `agents/report/renderer.py` + document in `agents/report/prompts/editor.md` |
| Change Rapid Rating output shape | `agents/shared/types.py` (`ConclusionOutput`) + `server.py` save-path |
| Change Claude CLI flags | `agents/shared/llm_client.py` |
| Add a new tool for agents | `agents/data_layer/tools.py` |

---

Last updated: 2026-04-18
