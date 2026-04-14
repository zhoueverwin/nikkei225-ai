# PRD: Nikkei225 AI — 日本株AIアナリスト

**FinChat for Japanese Stocks — 決算短信の文脈を持つ会話型AIアナリスト**

| Field | Detail |
|---|---|
| Status | APPROVED |
| Version | 2.0 |
| Last Updated | 2026-04-14 |
| Target Launch | 3 weeks from kickoff |
| Design Doc | `~/.gstack/projects/nikkei225_data_tools/apple-unknown-design-20260414-214832.md` |

---

## Revision History

| Version | Date | Changes |
|---|---|---|
| 1.0 | 2026-04-12 | Initial draft — downloadable Tauri desktop tool |
| 1.1 | 2026-04-12 | Restructured with user stories, MoSCoW, risk register |
| **2.0** | **2026-04-14** | **Major pivot: desktop → web. Reports → conversational AI. BYOK → managed API. Informed by /office-hours session, competitive analysis (Fiscal.ai, BridgeWise, Yahoo Finance AI), and adversarial design review (8/10).** |

---

## 1. Executive Summary

Nikkei225 AI is a **web-delivered conversational AI analyst for Japanese equities.** It combines automated data extraction from 決算短信 PDFs (100% regex accuracy) with AI-powered interpretation via Claude — and lets users ask follow-up questions with all financial data pre-loaded as context.

**The core insight:** The report is the opening move. The conversation is the product. Data is context, not output.

**Positioning:** FinChat (Fiscal.ai) for Japanese stocks. Fiscal.ai covers 100K+ global equities but has shallow Japan data — no 決算短信 parsing, no Japanese-language AI, no TDnet monitoring. We own the Japanese equity depth.

**What changed from v1:** Originally designed as a downloadable Tauri desktop app with BYOK API keys. Office hours revealed: (1) BYOK is developer friction imposed on traders, (2) local-first isn't a differentiator — depth of analysis is, (3) the real product is the AI conversation, not the PDF report.

---

## 2. Problem Statement

Japanese retail traders juggle **5+ disconnected tools** (Kabutan, IRBANK, Buffett Code, EDINET, TradingView) to analyze a single stock. Each stock takes 30-60 minutes. During earnings season, 50+ 決算短信 drop in one afternoon — the task is physically impossible at human speed.

Existing AI tools provide surface-level summaries (Yahoo Finance: 3 sentences. MINKABU: headline numbers. BridgeWise: broker-locked one-way reports). **Nobody provides a conversational AI analyst with real 決算短信 data as context for Japanese equities.**

---

## 3. Target Users

**Primary:** Active individual investor (個人投資家) trading 20-50 Japanese equities. Uses Kabutan daily, watches TradingView charts, spends 1-2 hours on stock research. Earnings season is their busiest period.

**Anti-persona:** Day traders (need tick data, not fundamentals), passive index holders (don't analyze individual stocks), institutional desks (have Bloomberg).

---

## 4. Product Principles

1. **Conversation over reports.** The AI analyst you can talk to, not another PDF generator.
2. **Real data, not hallucinations.** Every AI response is grounded in regex-extracted financial numbers from actual 決算短信. Users can verify every claim.
3. **Earnings-day speed.** If a report isn't ready within 2 minutes of TDnet publication, we've failed.
4. **Japanese-first design.** Not a translated American product. Color conventions (赤=上昇, 青=下降), date formats (年月日), currency formatting (¥3,736,843百万), and information density match Japanese user expectations.
5. **Zero friction.** No installer, no API key, no setup. Just a URL.

---

## 5. Feature Specifications

### 5.1 Earnings Feed (決算速報フィード)

Real-time feed of today's 決算短信 with AI analysis auto-generated on detection.

| Sub-feature | Description |
|---|---|
| TDnet自動監視 | Polls TDnet every 5 min during 14:00-17:00 JST. Detects new 決算短信 for Nikkei 225 stocks. |
| 即時レポート生成 | On detection: download PDF → regex extract → Claude analysis → publish to feed. Target: <2 min. |
| フィード表示 | Reverse-chronological cards. Each shows: time, company, AI signal, key metrics (売上/利益 YoY), progress bar. |
| サプライズ検出 | Flag stocks with |operating profit YoY| > 20%. Red/blue badge for instant triage. |

### 5.2 AI Chat (会話型AIアナリスト) — THE CORE PRODUCT

Per-company conversational AI with all financial data pre-loaded as context.

**How it works:**
1. User clicks a company from the feed (or searches by code/name)
2. System loads the compressed report (5 sections: signal, summary, P&L table, risk flags, stock reaction)
3. User reads the report, then asks follow-up questions in natural language:
   - "自己資本比率が下がってるけど大丈夫？"
   - "OpenAI投資のリスクをもっと詳しく"
   - "前年同期と比べてセグメント別でどこが一番変わった？"
4. AI responds with specific numbers, context, and interpretation — grounded in the extracted data

**Context budget per turn (~3,500 tokens):**
- Company metadata (name, sector, code)
- Latest extracted financial data (P&L, BS, EPS, forecasts) from `financial_data` table
- Latest AI report summary from `reports` table
- Stock price (latest close, 1M change) from `stock_prices` table

**Context window management:** Server-side sliding window. When conversation history exceeds ~3,000 tokens (leaving ~500 for system context), oldest user/assistant message pairs are truncated. Client receives a flag in the SSE stream: `{"type": "context_note", "text": "古いメッセージはコンテキストから外れました"}`. UI shows a subtle divider in chat history with this text. Messages remain visible in the UI but are grayed with a tooltip "AIはこのメッセージを参照できません".

**Chat rendering:** Use `react-markdown` (or equivalent safe renderer) for AI messages. Do NOT use `dangerouslySetInnerHTML`. Sanitize all HTML output via DOMPurify if custom rendering is needed.

**Model:** Claude Sonnet. Streaming via SSE. Use proper EventSource/SSE parser that handles chunk boundaries correctly (buffer incomplete lines across `read()` calls).

### 5.3 Report (圧縮レポート — 5 sections)

The "icebreaker" that opens the conversation. Not the 14-section deep-dive from the old PRD — compressed for speed and readability.

| # | Section | Source |
|---|---|---|
| 1 | AIシグナル + 3 key metrics | Claude + regex extraction |
| 2 | サマリー (3-4文の解釈) | Claude analysis |
| 3 | 損益計算書テーブル (前年比較) | Regex extraction (deterministic) |
| 4 | リスクフラグ (1-3 bullets) | Claude analysis |
| 5 | 株価反応 | yfinance |

### 5.4 Search & Navigation

- `⌘K` / search bar: fuzzy search by stock code or company name
- Company pages: report + chat + basic price chart
- Dashboard: earnings feed + market overview (日経225, TOPIX, USD/JPY)

---

## 6. UI/UX Specification — Japanese Taste

### 6.1 Design Philosophy: Fiscal.ai Meets Japanese Conventions

Reference: [Fiscal.ai](https://fiscal.ai/) for the conversational AI + financial data platform pattern. Adapt to Japanese market conventions.

**What to borrow from Fiscal.ai:**
- Copilot-style chat panel alongside financial data (not a separate page)
- Dashboard as "投資ホーム画面" with customizable watchlist
- Citation-backed AI responses (every number links to source)
- Natural language screener (v2)
- Excel-like tab navigation at bottom of company pages

**What to change for Japanese users:**

| Aspect | Fiscal.ai (US) | Nikkei225 AI (Japan) |
|---|---|---|
| Color convention | Green = up, Red = down | **赤 = 上昇, 青 = 下降** (Japanese standard) |
| Typography | Inter, system sans | **Noto Sans JP** (primary), monospace for numbers |
| Information density | Moderate (Western preference for whitespace) | **High** — Japanese users expect dense data (Kabutan-level) |
| Number format | $1,234.56M | **3,736,843百万円** or **3.74兆円** |
| Date format | MM/DD/YYYY | **YYYY年MM月DD日** or **YYYY/MM/DD** |
| Fiscal year | Calendar year | **3月期** (ends March — the dominant Japanese pattern) |
| Language | English only | **Japanese primary** (UI, prompts, AI responses all in Japanese) |
| Chat tone | Professional English analyst | **丁寧語** — polite but direct Japanese. Not keigo-heavy. |
| Disclosure labels | "SEC filing", "10-K" | **決算短信, 有価証券報告書, 適時開示** |
| Accounting standards | US GAAP default | **IFRS/JP-GAAP/US-GAAP** detection per company |

### 6.2 Layout: Chat-Beside-Data (Fiscal.ai Pattern)

```
┌──────────────────────────────────────────────────────────────────────┐
│  Nikkei225 AI    [🔍 銘柄コード・企業名で検索...]                    │
├──────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ┌─ 決算速報フィード ──────────────────┐  ┌─ AIチャット ──────────┐ │
│  │                                      │  │                       │ │
│  │  15:00  9984 SBG         🔴 +190.9%  │  │  📊 レポート          │ │
│  │  15:30  8058 三菱商事     🔵 -42.4%  │  │                       │ │
│  │  16:00  7203 トヨタ       ⚪ +3.2%   │  │  売上高: 3.74兆円     │ │
│  │                                      │  │  (+7.7%)              │ │
│  │  ┌──────────────────────────────┐   │  │  税引前: 3.69兆円     │ │
│  │  │ 9984 ソフトバンクグループ     │   │  │  (+152.3%)            │ │
│  │  │                              │   │  │  最終利益: 2.92兆円   │ │
│  │  │  売上高    前期    当期  変化  │   │  │  (+190.9%)            │ │
│  │  │  ──────  ──────  ──── ─────  │   │  │                       │ │
│  │  │  売上高  34,699  37,368 +7.7% │   │  │  利益の75%はOpenAI等  │ │
│  │  │  税引前  14,611  36,864 +152% │   │  │  の未実現評価益...    │ │
│  │  │  最終    10,053  29,241 +191% │   │  │                       │ │
│  │  │                              │   │  │ ────────────────────  │ │
│  │  │  ⚠ リスク: OpenAI集中       │   │  │                       │ │
│  │  │  ⚠ 未実現評価益75%          │   │  │  💬 ここに質問...     │ │
│  │  └──────────────────────────────┘   │  │                       │ │
│  │                                      │  │  「セグメント別で     │ │
│  │                                      │  │   一番変わったのは？」│ │
│  │                                      │  │                       │ │
│  │                                      │  │  SVF事業が最大の変動  │ │
│  │                                      │  │  要因です。前年同期の │ │
│  │                                      │  │  5,998億円から...     │ │
│  └──────────────────────────────────────┘  └───────────────────────┘ │
│                                                                      │
├──────────────────────────────────────────────────────────────────────┤
│  データ: TDnet/EDINET │ AI: Claude Sonnet │ 本レポートは投資助言で │
│  はありません                                                        │
└──────────────────────────────────────────────────────────────────────┘
```

**Key layout decisions:**
- **Chat-beside-data** (Fiscal.ai pattern): Report on the left, chat on the right. Not a separate chat page.
- **Feed-first home**: Dashboard shows earnings feed with market context bar (日経225, TOPIX, USD/JPY with change %) above the feed. Traders open this during 15:00-16:00 JST.
- **Market overview bar**: Compact 1-row bar (~48px) above the earnings feed. Shows Nikkei 225, TOPIX, USD/JPY with real-time change percentages. Same color conventions (赤=上昇, 青=下降). Monospace numbers. Data from `/api/market` endpoint.
- **Dense tables**: Kabutan-style dense number tables. No excessive whitespace. Japanese investors are used to high-density data.
- **Full-page navigation**: Clicking an earnings card navigates to the full stock page (report + chat). Stock-to-stock navigation available via search bar and prev/next arrows. Back button returns to feed with scroll position preserved.

### 6.3 Design System

| Property | Value |
|---|---|
| Theme | **Light default** (Japanese financial sites are predominantly light: Kabutan, Yahoo Finance Japan, 日経). Dark mode toggle available. |
| Background | White `#FFFFFF`, surface `#F7F8FA` |
| Text | Primary `#1A1A2E`, secondary `#6B7280`, muted `#9CA3AF` |
| Positive (上昇) | **赤 `#DC2626`** (Japanese convention) |
| Negative (下降) | **青 `#2563EB`** (Japanese convention) |
| Neutral | Gray `#6B7280` |
| Accent | Cyan `#0891B2` (brand, links, interactive elements) |
| Font | `Noto Sans JP` 400/500/600/700, monospace for numbers |
| Border radius | 8px cards, 4px buttons (subtle, not bubbly) |
| Information density | High — match Kabutan, not Notion |
| **Typography scale** | **h1: 18px/600, h2: 14px/600, body: 13px/400, caption: 11px/400, label: 10px/500 uppercase tracking-wider** |
| **Spacing base** | **4px grid. Cell padding: 4-6px (Kabutan density). Card padding: 12-16px. Section gaps: 16px.** |
| **Table density** | **`py-1` (4px) cell padding, 12px font, 1.3 line-height. NOT Tailwind default `py-2`. Match Kabutan's visual density.** |
| **Dark mode** | **Defined in v2. Add CSS vars: `--color-bg-dark: #0F0F1A`, `--color-surface-dark: #1A1A2E`. Toggle via `prefers-color-scheme` + manual toggle.** |

### 6.4 Japanese UX Patterns (from Goodpatch/ajike research)

1. **パーソナライズ**: "これは自分のためのサービスだ" — personalized dashboard showing user's watchlist stocks, not generic market overview
2. **段階的開示**: Progressive disclosure — show summary first, expand for detail. Don't overwhelm on first view.
3. **信頼性の可視化**: Make data sources visible. Every number shows "出典: TDnet 決算短信" or "出典: EDINET". Japanese users value trustworthiness.
4. **一覧性**: The ability to see everything at a glance. Kabutan's strength is one-page-per-company with all data visible. Don't split across tabs unnecessarily.
5. **速報性**: Speed of delivery. Kabutan's decision speed reports are the benchmark. AI analysis must feel instant, not "processing..."

### 6.5 Cold-Start Experience (No Live Earnings)

When no live earnings are available (weekends, holidays, before 15:00 JST):
- **Feed shows last earnings season's data** as demo/historical reference, clearly labeled "前回の決算発表" with date
- **Product explanation tagline** above the feed: "決算短信をAIが即時分析。質問もできます。" — 1 line, not a landing page
- **Next earnings indicator**: "次の決算発表は{date} 15:00頃です" with countdown or date
- **One demo stock is clickable** with full report + chat functional, so the visitor can experience the core product loop immediately
- Feed scroll position preserved when returning from stock page

### 6.6 Chat Persistence (Client-Side)

- Chat history per stock code persisted in `sessionStorage`
- Navigating between stocks preserves each stock's conversation within the browser session
- Closing the tab/browser clears history (no server persistence for v1)
- Maximum 50 messages per stock in sessionStorage (FIFO eviction of oldest pairs)

### 6.7 Mobile & Responsive

Responsive web, not native app. Japanese investors heavily use mobile (SBI, 楽天, マネックス all mobile-first).

**Breakpoints:**
| Viewport | Layout |
|---|---|
| **Desktop (≥1024px)** | Feed: centered max-w-3xl. Stock page: report (left, flex-1) + chat (right, w-96). Chat-beside-data. |
| **Tablet (768-1023px)** | Feed: full-width with padding. Stock page: report full-width + chat full-width, tab-based toggle. |
| **Mobile (<768px)** | Feed: full-width, compact cards. Stock page: tab-based toggle between "レポート" and "チャット" tabs. |

**Mobile stock page — tab-based layout:**
- Two tabs at top: "レポート" (report) and "チャット" (chat with unread badge if AI responds while on report tab)
- Default tab: "チャット" (the core product — chat-first on mobile)
- Chat input pinned to bottom (LINE/iMessage pattern)
- Report tab scrollable independently
- Tab state preserved when switching between stocks

**Feed on mobile:**
- Cards stack vertically, full-width
- Metrics row wraps to 2 lines if needed
- Signal dot + company name + change % visible without truncation
- Touch targets: minimum 44px for all interactive elements

### 6.8 Accessibility

**ARIA & semantics:**
- `<main>` landmark for feed and stock page content
- `<nav>` for header navigation
- `<aside>` for chat panel (desktop)
- Search input: `role="combobox"` + `aria-expanded` + `aria-activedescendant` for keyboard nav
- Chat messages: `role="log"` + `aria-live="polite"` for screen reader announcements
- Chat input: `aria-label="AIアナリストへの質問"`

**Keyboard navigation:**
- `Tab` moves between header, search, feed cards / report sections, chat input
- `Enter` / `Space` activates cards, buttons, search results
- `Escape` closes search dropdown, dismisses modals
- `↑↓` navigates search results dropdown
- Focus visible ring (2px accent color) on all interactive elements

**Color independence:**
- Signal dots include text label alongside color: 🔴 +190.9% (ポジティブ) / 🔵 -42.4% (ネガティブ) / ⚪ +3.2% (ニュートラル)
- Change percentages always include +/- prefix (redundant with color)
- Minimum contrast ratio: 4.5:1 for body text, 3:1 for large text (WCAG AA)

**Focus management:**
- Navigating to stock page: focus moves to company header
- Closing search dropdown: focus returns to search input
- New chat message: focus stays on chat input (not auto-scrolled away)

---

## 7. System Architecture

```
┌──────────────────────────────────────────────────┐
│                  Web Frontend                     │
│   Vite + React + Tailwind                        │
│   - Earnings feed (reverse-chronological)        │
│   - Per-company chat (Claude SSE streaming)      │
│   - Report cards (compressed 5-section)          │
│   - Search (⌘K / fuzzy by code+name)            │
└─────────────────────┬────────────────────────────┘
                      │ API calls
┌─────────────────────▼────────────────────────────┐
│               FastAPI Backend                     │
│                                                  │
│   GET  /api/earnings          Today's filings    │
│   GET  /api/report/{code}     Get/generate report│
│   POST /api/chat/{code}       Streaming AI chat  │
│   GET  /api/search?q=         Fuzzy stock search │
│   GET  /api/market            Index prices       │
│                                                  │
│   Background: TDnet poller (every 5 min,         │
│   14:00-17:00 JST weekdays)                      │
└─────────────────────┬────────────────────────────┘
                      │ reuses
┌─────────────────────▼────────────────────────────┐
│          Existing Python Pipeline                 │
│   - kessan_parser.py (regex, 100% accuracy)      │
│   - extract.py (orchestrator)                    │
│   - generate_report.py (Claude report gen)       │
│   - sync_stock_prices.py (yfinance)              │
│   - SQLite database (shared)                     │
└──────────────────────────────────────────────────┘
                      │
              Deploy: Railway
              (persistent volume for SQLite)
```

### Chat Specification

**Endpoint:** `POST /api/chat/{code}` → SSE stream

**Request:** `{"message": "string", "history": [{"role": "user"|"assistant", "content": "string"}]}`

Client sends conversation history per turn (no server-side persistence for v1).

**System context (~3,500 tokens):** Company metadata + extracted financials + report summary + stock price. System prompt enforces: factual analysis only, no directional language (割安/買い時/有望), Japanese language, cite data sources.

**Streaming:** `anthropic` Python SDK async streaming + FastAPI `StreamingResponse`.

### Interaction State Table

Every feature has 5 states. Each state specifies **what the user sees**, not backend behavior.

| Feature | Loading | Empty | Error | Success | Partial |
|---|---|---|---|---|---|
| **Earnings feed** | Skeleton cards (3 gray pulsing card outlines). No text. | "本日の決算発表はまだありません。次の発表は翌営業日15:00頃です。" + last-updated timestamp + link to view historical data | "データの取得に失敗しました。再読み込みしてください。" + retry button | Reverse-chronological cards render | Some cards load, others show skeleton. Progressive loading. |
| **Market overview bar** | 3 skeleton number blocks, pulsing gray | N/A (always has data from last close) | Show last known values with "遅延データ" badge in amber | Live numbers with change % | Some indices load, others show "--" |
| **Report page** | Full-page skeleton: header block + 3 metric blocks + text lines + table rows. Shown immediately on card click. | N/A (only reachable if stock exists) | "レポートの生成に失敗しました。" + "データのみ表示" fallback showing raw extracted numbers without AI analysis | Full 5-section report | Report renders with available sections. Missing sections show "生成中..." placeholder |
| **AI Chat (idle)** | N/A | System greeting: "{会社名}の{期}決算短信を分析済みです。何でも聞いてください。" + 3 suggested question buttons (auto-send on click) | N/A | N/A | N/A |
| **AI Chat (streaming)** | Typing indicator (3 pulsing dots in assistant bubble) appears immediately. Text replaces dots as first token arrives. Input disabled + "AI回答中..." placeholder | N/A | Rate limit: "本日の利用上限に達しました（20回/時間）。しばらくお待ちください。" / API error: "AIサービスに接続できません。しばらくしてからお試しください。" / Network: "ネットワークエラー。接続を確認してください。" | Message streams with smooth text appearance | If stream breaks mid-response, show partial text + "（回答が途中で切れました。もう一度お試しください。）" |
| **Search** | Debounced 200ms, then dropdown with "検索中..." | "該当する銘柄が見つかりません" in dropdown | Silent fallback (dropdown doesn't appear) | Dropdown with code + name results | N/A |
| **Stale data** | N/A | N/A | Amber banner below header: "⚠ データが古い可能性があります（最終更新: {timestamp}）" persists until fresh data arrives | Banner hidden | N/A |

### Error Handling (Backend)

| Failure | Behavior |
|---|---|
| TDnet unreachable | Exponential backoff (5s, 15s, 45s). Trigger stale data banner. Serve cached reports. |
| Claude API down | Chat shows API error state. Report data (extracted numbers, P&L table) still renders. AI sections show "AI分析は現在利用できません" |
| PDF extraction fails | Fall back to Claude Haiku extraction ($0.002). If both fail, mark as `extraction_failed`, show "データ抽出に失敗しました" on report card |
| Rate limiting (no auth) | IP-based: 20 chat messages/hour, 100 report views/hour via `slowapi`. Return `429` with `{"error": "rate_limited", "message": "...", "retry_after_seconds": N}` |
| SQLite on Railway | Persistent volume. WAL mode. `busy_timeout=5000`. Single instance. |

---

## 8. Technical Stack

| Layer | Technology |
|---|---|
| Frontend | Vite + React 19 + TypeScript + Tailwind CSS 4 |
| Backend | FastAPI (Python 3.10+) |
| AI | Claude Sonnet via Anthropic SDK (managed, not BYOK) |
| Database | SQLite (persistent volume on Railway) |
| Data extraction | PyMuPDF + regex (existing pipeline) |
| Deploy | Railway ($5/mo hobby tier) |

### AI Cost Estimates

| Operation | Model | Cost |
|---|---|---|
| Report generation | Sonnet | ~$0.02/report |
| Chat turn | Sonnet | ~$0.01-0.03/turn |
| Segment extraction | Haiku | ~$0.002/doc |
| **Full Nikkei 225 batch** | | **~$5** |
| **100 chat turns/day** | | **~$2/day** |

---

## 9. Distribution & Pricing

### Distribution
- Web app on Railway — just a URL, no installer
- Share in Japanese stock communities (Twitter/X, 5ch, Discord)
- SEO: "決算 AI 分析", "決算短信 自動分析"

### Pricing (v1)
- **Free**: Earnings feed + 5 reports/day + 10 chat messages/day
- Rate-limited by IP (no auth for v1)

### Pricing (v2, after validation)
- **Free**: 3 reports/day, 5 chat messages
- **Pro (¥1,480/mo)**: Unlimited reports + chat, watchlist, conversation history
- **Pro+ (¥4,980/mo)**: Everything + batch analysis, Opus-powered deep reports, push notifications

---

## 10. Competitive Positioning

| Competitor | Coverage | Chat? | Japanese 決算短信? | Price |
|---|---|---|---|---|
| **Fiscal.ai (FinChat)** | 100K+ global | Yes | No (shallow JP data) | $29-79/mo |
| **Yahoo Finance AI** | Japan | No | 3-sentence summary | Free |
| **MINKABU AI** | Japan | No | Headline numbers | Free |
| **BridgeWise + Rakuten** | Japan + US | No | One-way reports | Free (Rakuten locked) |
| **大和証券 株talk** | Japan | Yes (limited) | No 決算短信 depth | Free (大和 locked) |
| **xenoFlash** | Japan | No | 1-min summaries | Enterprise |
| **Nikkei225 AI (us)** | **Nikkei 225** | **Yes** | **100% accuracy extraction** | **Free / ¥1,480** |

**Our moat:**
1. Regex extraction pipeline (100% accuracy on 決算短信 PDFs — hard to replicate)
2. Japanese-language conversational AI with real financial context (nobody else does this)
3. Real-time TDnet monitoring (not delayed, not broker-locked)

---

## 11. Success Metrics

### Launch (Week 1-4)
- Ship v1 within 3 weeks
- 10 unique users outside the founder
- 3+ users have multi-turn conversations
- 1 person says "I'd pay for this" unprompted

### Growth (Month 2-3)
- 50+ users in a single earnings window
- 5+ users return in a second earnings window
- 3+ users request watchlists or chat history

### Graduation to v2
When growth metrics are hit, invest in auth, billing, watchlists, chat history.

---

## 12. Legal & Compliance

**Mandatory on every page:**
```
本サービスは公開情報の機械的な整理・分析であり、投資助言・投資勧誘を目的とするものではありません。
投資判断はご自身の責任において行ってください。
データ出典: TDnet / EDINET / Yahoo Finance
AI分析: Anthropic Claude
```

**AI output safety:** System prompt enforces no directional language. Post-processing filter blocks: 割安, 買い時, 有望, 推奨, 売り時.

---

## 13. Implementation Roadmap

### Week 1: FastAPI + Chat Backend
- FastAPI server wrapping existing pipeline
- Chat endpoint with SSE streaming
- TDnet poller (background worker)
- Report generation endpoint

### Week 2: React Frontend
- Earnings feed (reverse-chronological cards)
- Chat UI (LINE/iMessage-style, beside data)
- Report view (5-section compressed)
- Search bar (fuzzy by code + name)
- Responsive mobile layout

### Week 3: Deploy + Polish
- Deploy to Railway
- Rate limiting
- Error handling
- Performance optimization
- Share in trading communities

---

## 14. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| **Claude API cost exposure** (no auth = anyone can chat) | IP rate limiting. Free tier: 10 chat/day. Monitor daily spend. Kill switch if cost > $50/day. |
| **TDnet scraping breaks during earnings season** | Exponential backoff + Yanoshin API as backup. Cache aggressively. |
| **Users don't want to chat, just read reports** | Chat is additive. Reports work standalone. Track chat adoption rate separately. |
| **Fiscal.ai adds Japanese coverage** | Our 決算短信 extraction pipeline is the moat. They'd need to build it from scratch. |
| **Legal: AI chat crosses into investment advice** | System prompt + post-processing filter. Disclaimer on every page. Legal review before launch. |

---

## 15. Decision Log

| # | Decision | Date | Rationale |
|---|---|---|---|
| D1 | **Web app, not desktop** | 2026-04-14 | BYOK + installer = developer friction for trader audience. Zero-friction URL wins. |
| D2 | **Managed API, not BYOK** | 2026-04-14 | Target user can't manage Anthropic API keys. We eat the cost initially. |
| D3 | **Light theme default** | 2026-04-14 | Japanese financial sites (Kabutan, Yahoo Finance JP) are light. Match convention. Dark toggle available. |
| D4 | **Chat-beside-data layout** | 2026-04-14 | Fiscal.ai pattern adapted for Japanese market. Report on left, chat on right. |
| D5 | **赤=上昇, 青=下降** | 2026-04-14 | Japanese color convention. Opposite of Western (green/red). Non-negotiable. |
| D6 | **Compressed 5-section report** | 2026-04-14 | Speed over depth for v1. Old 14-section report was too slow to generate and too long to read before chatting. |
| D7 | **Railway deployment** | 2026-04-14 | Simpler than Fly.io for SQLite persistent volume. $5/mo. Single instance acceptable for <100 users. |
| D8 | **Full-page navigation (not inline expand)** | 2026-04-15 | PRD originally specified inline card expansion. Changed to full-page nav for simplicity + mobile compatibility. Design review decision. |
| D9 | **Market overview bar on feed** | 2026-04-15 | Compact 1-row bar with N225, TOPIX, USD/JPY above earnings feed. Frames individual reports with market context. |
| D10 | **Tab-based mobile layout** | 2026-04-15 | Mobile stock page uses "レポート"/"チャット" tab toggle instead of vertical stacking. Chat-first (default tab). |
| D11 | **sessionStorage chat persistence** | 2026-04-15 | Chat history persists per stock code in sessionStorage. Lost on tab close. Max 50 messages per stock. |
| D12 | **Cold-start with sample data** | 2026-04-15 | Show historical earnings data when no live data available. One demo stock fully functional. |
| D13 | **Sliding window context management** | 2026-04-15 | Server truncates oldest messages when context budget reached. UI shows which messages AI can no longer reference. |
| D14 | **react-markdown for chat rendering** | 2026-04-15 | Replace dangerouslySetInnerHTML to prevent XSS. Safe markdown rendering required. |

---

## 16. Open Questions

| # | Question | Status |
|---|---|---|
| 1 | How to prevent API cost abuse without auth? | IP rate limiting for v1. Auth in v2. |
| 2 | Should chat history persist across sessions? | No for v1 (client-side). Yes for v2 (server-side with auth). |
| 3 | Mobile-first or desktop-first design? | Responsive web. Design mobile-first (chat input at bottom). |
| 4 | Should we add 有価証券報告書 analysis in v1? | No. 決算短信 only. 有報 in v2. |
| 5 | Localization — English UI option? | Japanese only for v1. |
