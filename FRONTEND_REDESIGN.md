# Frontend Redesign: 四季報オンライン-Inspired UI

## Reference

Target: [会社四季報オンライン](https://shikiho.toyokeizai.net/) — Japan's most trusted equity research publication.
Design agency case study: [ヒカリナ](https://hikarina.co.jp/works/works_skol.html) — "統一感がありながらも表情のあるUIデザイン" (cohesion with visual personality).

Also reference: [Kabutan](https://kabutan.jp/stock/?code=9984) for data density, [Buffett Code](https://www.buffett-code.com/company/9984/) for chart layouts.

## Core principle

**Publication, not SaaS.** Every decision — typography, spacing, color, interaction — should make this feel like reading a financial magazine, not using a web app. If a choice looks like "generic React dashboard", reject it.

## Current state

- `web/src/App.tsx` — ~1100 lines, single file with all components
- `web/src/App.css` — Tailwind theme tokens
- `web/src/components/` — 6 components (MarketBar, Skeleton, CandlestickChart, FinancialCharts, CompanyStats, CompanyNews)
- Data endpoints: all working, verified healthy

## Design philosophy

四季報's design works because:
1. **Publication feel, not SaaS feel** — feels like reading a financial magazine, not using a web app
2. **Dark header creates authority** — dark navy/black header says "serious financial tool"
3. **Dense but organized** — more information per screen than Western design, but with clear visual hierarchy
4. **Typography drives hierarchy** — large bold section headers, tight body text, monospace numbers
5. **Minimal color** — mostly black/white/gray. Color only for signals (red/blue) and accent links
6. **Borders and rules** — sections separated by bold horizontal rules (not cards with shadows)

## Changes required

### 1. App.css — New theme tokens

Replace the entire `@theme` block:

```css
@theme {
  --font-sans: "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Noto Sans JP", "Meiryo", system-ui, sans-serif;
  --font-display: "Noto Serif JP", "Hiragino Mincho ProN", "Yu Mincho", serif;
  --font-mono: "JetBrains Mono", "SF Mono", "Menlo", monospace;

  /* Backgrounds — warmer white, not pure #FFF */
  --color-bg: #FAFAF8;
  --color-surface: #FFFFFF;
  --color-surface-hover: #F5F5F3;
  --color-border: #E0E0DC;
  --color-border-light: #EEEEEA;

  /* Dark header */
  --color-header-bg: #1A1A2E;
  --color-header-text: #FFFFFF;

  /* Text — darker for print-like readability */
  --color-text-primary: #1A1A1A;
  --color-text-secondary: #4A4A4A;
  --color-text-muted: #8A8A8A;

  /* Signals (Japanese: red=up, blue=down) */
  --color-positive: #CC2222;
  --color-negative: #1A55C8;
  --color-neutral: #777777;

  /* Accent — deeper blue (四季報 uses navy-ish blues) */
  --color-accent: #0066AA;
  --color-accent-light: #EBF2FA;
}
```

**Display font** (`--font-display`): Use sparingly — only for site title and major page headings (決算速報, セクター決算ヒートマップ). The serif-on-sans contrast is what separates a publication from a dashboard. Every JP financial publication (日経, 四季報, 東洋経済) uses this pattern.

Add these utility classes:

```css
/* Publication-style section dividers */
.section-rule {
  border-bottom: 2px solid #1A1A1A;
  padding-bottom: 6px;
  margin-bottom: 12px;
}

/* 四季報-style dense table */
.table-shikiho th {
  font-size: 10px;
  font-weight: 600;
  color: #8A8A8A;
  padding: 2px 6px;
  border-bottom: 1px solid #E0E0DC;
  text-align: left;
  white-space: nowrap;
  letter-spacing: 0.03em;
}
.table-shikiho td {
  font-size: 11px;
  font-family: var(--font-mono);
  padding: 2px 6px;
  border-bottom: 1px solid #EEEEEA;
}
.table-shikiho td:not(:first-child) {
  text-align: right;
}
.table-shikiho tr:hover {
  background: #FAFAF8;
}

/* Number formatting */
.num-positive { color: var(--color-positive); }
.num-negative { color: var(--color-negative); }

/* Body base */
body {
  background: #FAFAF8;
  letter-spacing: 0.02em;
  -webkit-font-smoothing: antialiased;
}
```

### 2. Header — Dark navy bar with publication mark

**Before:** Light gray header with cyan accent
**After:** Dark navy (#1A1A2E) header with white text and geometric brand mark, like 四季報

The header needs **publication authority**. A small red square (日経赤) before the wordmark gives instant recognition — the way 四季報 uses 東洋経済's mark.

```css
/* Brand mark — CSS-only geometric identity */
.brand-mark::before {
  content: "";
  display: inline-block;
  width: 12px;
  height: 12px;
  background: #CC2222;
  margin-right: 6px;
  vertical-align: middle;
}
```

```tsx
<header className="sticky top-0 z-50 bg-[#1A1A2E] px-4 h-11 flex items-center gap-3">
  <button onClick={...} className="flex items-center gap-1.5 hover:opacity-80">
    <span className="brand-mark text-white font-bold text-sm tracking-wider">N225</span>
    <span className="text-white/30 text-[10px] font-medium">AI</span>
  </button>

  {/* Search — translucent white on dark */}
  <div className="flex-1 max-w-sm mx-auto relative">
    <input
      className="w-full px-3 py-1 text-xs bg-white/10 border border-white/20 rounded
                 text-white placeholder:text-white/40
                 focus:outline-none focus:bg-white/15 focus:border-white/40"
      placeholder="銘柄コード or 企業名"
    />
    {/* Dropdown stays white bg for readability */}
  </div>

  {/* Right side: optional links */}
  <div className="hidden sm:flex items-center gap-3 text-[10px] text-white/50">
    <span>ログイン</span>
  </div>
</header>
```

### 3. Navigation tabs — Below header, newspaper-style

**Before:** Small text pills inside the content area
**After:** Full-width tab bar below header, with a bold bottom border on active tab (like 四季報's section nav)

```tsx
<nav className="bg-white border-b border-border flex items-center px-4 text-[12px]">
  {tabs.map(tab => (
    <button
      key={tab.key}
      onClick={() => navigate(...)}
      className={`px-4 py-2.5 font-medium border-b-2 transition-colors ${
        active === tab.key
          ? "border-[#1A1A1A] text-text-primary"
          : "border-transparent text-text-muted hover:text-text-secondary"
      }`}
    >
      {tab.label}
    </button>
  ))}
</nav>
```

Tab labels (四季報-style, no icons, just text):
- 決算速報
- 適時開示
- AI研究レポート
- ヒートマップ
- カレンダー
- ウォッチリスト

### 4. Market bar — Tighter, inside header or just below

**Before:** Separate colored bar with skeleton loading
**After:** Integrated into header right side, or immediately below nav as a thin strip

```tsx
<div className="bg-[#F5F5F3] border-b border-border-light flex items-center gap-6 px-4 py-1 text-[11px]">
  <span className="text-text-muted">日経225</span>
  <span className="font-mono font-medium">38,450</span>
  <span className="font-mono text-positive">+0.8%</span>
  <span className="text-text-muted ml-4">TOPIX</span>
  <span className="font-mono font-medium">2,680</span>
  <span className="font-mono text-positive">+0.5%</span>
  <span className="text-text-muted ml-4">USD/JPY</span>
  <span className="font-mono font-medium">149.23</span>
  <span className="text-text-muted ml-auto text-[10px]">{updated_at}</span>
</div>
```

### 5. Earnings feed — 四季報-style article layout

**Before:** Simple card list, each card is a rounded-corner box
**After:** Publication-style — no rounded corners, bold dividers, tighter spacing

Page headings use `font-display` (serif) for publication feel:

```tsx
{/* Page title — publication style with rule + serif font */}
<div className="section-rule">
  <h1 className="text-[15px] font-bold font-display">決算速報</h1>
</div>

{/* Feed items — no card borders, separated by thin lines */}
{earnings.map(e => (
  <button onClick={...} className="w-full text-left py-3 border-b border-border-light hover:bg-surface-hover">
    <div className="flex items-baseline gap-2 mb-1">
      {/* NEW badge — for earnings announced in last 2 hours */}
      {isRecent(e.filingDate) && (
        <span className="text-[8px] font-bold text-white bg-[#CC2222] px-1 py-0.5 rounded-sm tracking-wider">NEW</span>
      )}
      {/* Signal badge — small, inline, not a dot */}
      <span className={`text-[9px] font-bold px-1 py-0.5 rounded-sm ${
        e.signal.includes("positive") ? "bg-red-50 text-positive" :
        e.signal.includes("negative") ? "bg-blue-50 text-negative" :
        "bg-gray-50 text-neutral"
      }`}>
        {signalLabel}
      </span>
      <span className="font-mono text-[11px] text-text-muted">{e.code}</span>
      <span className="text-[13px] font-semibold">{e.name}</span>
      <span className="ml-auto text-[10px] text-text-muted font-mono">{e.filingDate}</span>
    </div>

    {/* Metrics — inline, no boxes */}
    <div className="flex gap-4 text-[11px] mb-1">
      {e.metrics.map(m => (
        <span key={m.name}>
          <span className="text-text-muted">{m.name}</span>
          <span className="font-mono font-medium ml-1">{m.value}</span>
          <span className={`font-mono ml-1 ${changeColor(m.change)}`}>{m.change}</span>
        </span>
      ))}
    </div>

    {/* Summary — single line, gray */}
    <p className="text-[11px] text-text-secondary line-clamp-1">{e.summary}</p>
  </button>
))}
```

**NEW badge helper** — highlights earnings announced in the last 2 hours:

```tsx
function isRecent(filingDate: string): boolean {
  const filed = new Date(filingDate).getTime();
  return Date.now() - filed < 2 * 60 * 60 * 1000;
}
```

### 6. Stock page — Tabbed sections (四季報 uses tabs for 業績/株価/財務/etc.)

**Before:** Single scroll with everything stacked
**After:** Company header at top, then tabbed content area

```
┌──────────────────────────────────────────────────────────┐
│ [← 戻る]                                                  │
│                                                            │
│  9984 ソフトバンクグループ                     情報・通信業   │
│  ¥9,247  +243 (+2.7%)                                     │
│  ★ ウォッチ追加                                             │
├──────────────────────────────────────────────────────────┤
│  [概要] [業績] [株価] [財務] [適時開示] [ニュース] [AI分析]   │
├──────────────────────────────────────────────────────────┤
│                                                            │
│  (tab content renders here)                                │
│                                                            │
│  概要 tab: CompanyStats + AI summary + risk flags           │
│  業績 tab: P&L table + FinancialCharts                     │
│  株価 tab: CandlestickChart (full width, taller)           │
│  財務 tab: Balance sheet + EDINET有報 data                  │
│  適時開示 tab: company's IR disclosures                     │
│  ニュース tab: CompanyNews                                  │
│  AI分析 tab: chat panel + 総合レポート button                │
│                                                            │
└──────────────────────────────────────────────────────────┘
```

Stock page tabs (inside the component):

```tsx
const STOCK_TABS = [
  { key: "overview", label: "概要" },
  { key: "earnings", label: "業績" },
  { key: "price", label: "株価" },
  { key: "financial", label: "財務" },
  { key: "disclosure", label: "適時開示" },
  { key: "news", label: "ニュース" },
  { key: "ai", label: "AI分析" },
];

// Inside StockPage component:
const [stockTab, setStockTab] = useState("overview");
```

**Stock page header** (always visible above tabs):

```tsx
<div className="px-4 py-3 bg-white border-b border-border">
  <button onClick={onBack} className="text-[11px] text-accent mb-2">← 一覧に戻る</button>
  <div className="flex items-center gap-3">
    <div>
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[13px] text-text-muted">{code}</span>
        <h1 className="text-[18px] font-bold">{name}</h1>
        <span className="text-[11px] text-text-muted">{sector}</span>
      </div>
      <div className="flex items-baseline gap-2 mt-1">
        <span className="text-[22px] font-bold font-mono">¥{latestPrice}</span>
        <span className={`text-[14px] font-mono font-medium ${priceChangePositive ? "text-positive" : "text-negative"}`}>
          {priceChange} ({priceChangePct})
        </span>
      </div>
    </div>
    <button onClick={onToggleWatch} className="ml-auto text-[12px] px-3 py-1 border border-border rounded hover:bg-surface-hover">
      {isWatched ? "★ ウォッチ中" : "☆ ウォッチ追加"}
    </button>
  </div>
</div>

{/* Tab navigation — subtle bg tint, semibold active for visual anchor */}
<div className="bg-[#FAFAF8] border-b border-border flex px-4 text-[12px] overflow-x-auto">
  {STOCK_TABS.map(tab => (
    <button
      key={tab.key}
      onClick={() => setStockTab(tab.key)}
      className={`px-3 py-2 border-b-2 whitespace-nowrap ${
        stockTab === tab.key
          ? "border-[#1A1A1A] text-text-primary font-semibold"
          : "border-transparent text-text-muted hover:text-text-secondary font-medium"
      }`}
    >
      {tab.label}
    </button>
  ))}
</div>
```

### 7. Tab content mapping

**概要 tab:**
- CompanyStats — **restyled as borderless key-value grid** with section rules (no rounded corners, no colored header bars):

```
── プロフィール ──────────────────
企業名        ソフトバンクグループ
セクター      情報・通信業
時価総額      13.2兆円

── バリュエーション ──────────────
PER           24.3倍
PBR           1.87倍
ROE           7.8%

── 成長率 (CAGR) ─────────────────
売上高 3年    +8.2%
最終利益 3年  +12.4%
```

- AI signal with explanation
- Risk flags
- Stock reaction (day/month change)

**業績 tab:**
- P&L comparison table (existing `rd.plTable`) — use `table-shikiho` class
- Balance sheet table (existing `rd.balanceSheet`)
- FinancialCharts component (existing — 5-tab chart: 売上/利益/EPS/BPS/配当)

**株価 tab:**
- CandlestickChart full-width, taller (height=300 instead of 220)
- Timeframe buttons
- Stock reaction data

**財務 tab:**
- EDINET section (有価証券報告書 data — existing EdinetSection component)
- Historical financial data from finHistory

**適時開示 tab:**
- Company-specific disclosures: fetch `/api/disclosures?code={code}`
- Same card layout as main 適時開示 feed but filtered

**ニュース tab:**
- CompanyNews component (existing)

**AI分析 tab:**
- Chat panel (existing chat interface)
- 総合レポート button
- Suggested questions

### 8. Heatmap page — Tighter grid

**Before:** Buttons with text codes
**After:** Grid cells showing company short name (2-3 chars), more compact

**Heatmap signal colors** — explicit mapping using Japanese convention (red=up, blue=down):

```tsx
const HEATMAP_COLORS: Record<string, string> = {
  very_positive: "bg-[#CC2222] text-white",
  positive:      "bg-[#FDEAEA] text-[#CC2222]",
  neutral:       "bg-[#F5F5F3] text-[#777777]",
  negative:      "bg-[#E8EEF8] text-[#1A55C8]",
  very_negative: "bg-[#1A55C8] text-white",
  not_reported:  "bg-[#EEEEEA] text-[#8A8A8A]",
};
```

```tsx
{/* Each sector */}
<div>
  <h3 className="section-rule text-[12px]">{sector} ({stocks.length})</h3>
  <div className="grid grid-cols-8 sm:grid-cols-12 gap-0.5">
    {stocks.map(s => {
      const colorClass = HEATMAP_COLORS[s.signal] || HEATMAP_COLORS.not_reported;
      return (
        <button
          key={s.code}
          onClick={() => onSelect(s.code)}
          className={`p-1 text-[9px] font-mono text-center rounded-sm ${colorClass}`}
          title={`${s.name} (${s.code})`}
        >
          {s.code}
        </button>
      );
    })}
  </div>
</div>
```

### 9. Calendar page — Table format instead of grouped list

**Before:** Date headings with button rows
**After:** Clean table (四季報 uses tables for everything)

```tsx
<table className="table-shikiho w-full">
  <thead>
    <tr>
      <th>発表日</th>
      <th>コード</th>
      <th>企業名</th>
      <th>セクター</th>
      <th>決算期</th>
      <th>種別</th>
    </tr>
  </thead>
  <tbody>
    {data.map(e => (
      <tr key={e.code + e.date} onClick={() => onSelect(e.code)} className="cursor-pointer">
        <td>{formatDate(e.date)}</td>
        <td>{e.code}</td>
        <td className="font-sans text-[11px]">{e.name}</td>
        <td>{e.sector}</td>
        <td>{e.fiscalPeriod}</td>
        <td>{e.confirmed ? "確定" : "予定"}</td>
      </tr>
    ))}
  </tbody>
</table>
```

### 10. 適時開示 feed — Tighter, table-like

Same pattern as calendar: use `table-shikiho` layout instead of card layout.

```tsx
<table className="table-shikiho w-full">
  <thead>
    <tr>
      <th>日付</th>
      <th>種別</th>
      <th>コード</th>
      <th>企業名</th>
      <th>タイトル</th>
      <th></th>
    </tr>
  </thead>
  <tbody>
    {items.map(d => (
      <tr key={d.id} className="cursor-pointer hover:bg-surface-hover">
        <td className="whitespace-nowrap">{d.date.slice(5)}</td>
        <td>
          <span className={`text-[9px] px-1 py-0.5 rounded-sm font-medium ${dirColor}`}>
            {d.subtypeLabel || d.typeLabel}
          </span>
        </td>
        <td>{d.code}</td>
        <td className="font-sans">{d.name}</td>
        <td className="font-sans text-[11px] max-w-[300px] truncate">{d.title}</td>
        <td>
          {d.pdfUrl && <a href={d.pdfUrl} target="_blank" className="text-accent text-[10px]">PDF</a>}
        </td>
      </tr>
    ))}
  </tbody>
</table>
```

### 11. AI研究レポート — Magazine-style cards

```tsx
{/* Grid of report cards */}
<div className="grid gap-4 md:grid-cols-2">
  {reports.map(r => (
    <button key={r.id} onClick={...} className="text-left bg-white border border-border p-4 hover:border-accent">
      <div className="flex items-center gap-2 mb-2">
        <span className="text-[9px] font-bold text-accent bg-accent-light px-1.5 py-0.5">{typeLabel}</span>
        {r.code && <span className="font-mono text-[10px] text-text-muted">{r.code}</span>}
      </div>
      <h3 className="text-[13px] font-bold leading-snug mb-2">{r.title}</h3>
      <p className="text-[11px] text-text-secondary line-clamp-2 mb-3">{r.preview}</p>
      <div className="flex items-center text-[10px] text-text-muted">
        <span>{r.author}</span>
        <span className="ml-auto font-bold text-accent">¥{r.priceJpy.toLocaleString()}</span>
      </div>
    </button>
  ))}
</div>
```

### 12. Chat UI — Publication-style Q&A, not chat bubbles

The current chat uses rounded bubbles (`rounded-xl`) with cyan backgrounds — this clashes with the publication aesthetic. Restyle to look like a **newspaper Q&A column**:

```tsx
{/* Assistant message — publication style with left border */}
<div className="border-l-2 border-[#1A1A1A] pl-3 py-1 my-2">
  <div className="prose-sm">
    <ReactMarkdown ...>{msg.content}</ReactMarkdown>
  </div>
</div>

{/* User message — subtle, right-aligned block */}
<div className="flex justify-end my-2">
  <div className="bg-[#F5F5F3] px-3 py-2 text-[13px] max-w-[85%]">
    <p className="whitespace-pre-wrap">{msg.content}</p>
  </div>
</div>
```

The suggested questions panel stays the same but use the new accent color and no rounded corners:

```tsx
<button className="w-full text-left text-[11px] text-accent bg-accent-light px-3 py-2 hover:bg-[#DDE8F4]">
  {question}
</button>
```

### 13. Loading & empty states

**Loading states:** Use subtle pulse animation on warm gray backgrounds (not the old white shimmer). Match the new `--color-surface-hover` (#F5F5F3):

```tsx
<div className="w-full h-3 bg-[#EEEEEA] rounded-sm animate-pulse" />
```

**Empty states:** Centered gray text with no decorative elements (publication style = understated):

```tsx
{/* Example: empty watchlist */}
<div className="text-center py-16">
  <p className="text-[13px] text-text-secondary">ウォッチリストは空です</p>
  <p className="text-[11px] text-text-muted mt-1">決算速報から銘柄を追加してください</p>
</div>
```

No emojis, no icons, no illustrations. Just text. Publication style.

### 14. Footer — Publication-style structured layout

```tsx
<footer className="border-t-2 border-[#1A1A1A] mt-8 px-4 py-3">
  <div className="max-w-5xl mx-auto flex flex-wrap justify-between gap-2 text-[10px] text-text-muted">
    <span>データ出典: TDnet / EDINET / Yahoo Finance</span>
    <span>AI分析: Claude Sonnet</span>
  </div>
  <p className="max-w-5xl mx-auto text-[9px] text-text-muted mt-1">
    本サービスは投資助言・投資勧誘を目的とするものではありません。
  </p>
</footer>
```

### 15. Component refactoring (extraction plan)

App.tsx is 1100+ lines. During redesign, extract these into separate files:

```
web/src/components/
├── Header.tsx              # Dark header + search
├── NavTabs.tsx             # Main navigation tabs
├── MarketBar.tsx           # (exists, update styling)
├── EarningsFeed.tsx        # 決算速報 tab content
├── DisclosuresFeed.tsx     # 適時開示 tab content
├── ResearchList.tsx        # AI研究レポート tab content
├── ResearchReportView.tsx  # Single report view
├── SectorHeatmap.tsx       # ヒートマップ tab content
├── EarningsCalendar.tsx    # カレンダー tab content
├── WatchlistView.tsx       # ウォッチリスト tab content
├── StockPage/
│   ├── index.tsx           # Stock page wrapper with tabs
│   ├── StockHeader.tsx     # Company name + price + watchlist button
│   ├── OverviewTab.tsx     # CompanyStats + signal + risks
│   ├── EarningsTab.tsx     # P&L tables + FinancialCharts
│   ├── PriceTab.tsx        # CandlestickChart full-width
│   ├── FinancialTab.tsx    # EDINET data + balance sheet
│   ├── DisclosureTab.tsx   # Company-specific 適時開示
│   ├── NewsTab.tsx         # CompanyNews
│   └── AITab.tsx           # Chat panel + 総合レポート
├── CandlestickChart.tsx    # (exists, update height)
├── FinancialCharts.tsx     # (exists)
├── CompanyStats.tsx        # (exists, update to use table-shikiho)
├── CompanyNews.tsx         # (exists)
├── Skeleton.tsx            # (exists)
├── RapidRatingCard.tsx     # NEW: rapid rating display
└── DeepResearchReport.tsx  # NEW: deep research display
```

### 16. Mobile considerations

四季報 mobile is well-designed:
- Header stays dark and compact
- Tabs scroll horizontally (overflow-x-auto)
- Tables scroll horizontally within their container
- Stock page tabs stack as a horizontal scroll bar
- No hamburger menu — all nav is always visible as scrollable tabs

```tsx
{/* Mobile-friendly tab scroll */}
<div className="flex overflow-x-auto scrollbar-hide">
  {tabs.map(tab => (...))}
</div>
```

### 17. Font loading

Update `web/index.html` to load Noto Sans JP + Noto Serif JP (display) + JetBrains Mono:

```html
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@400;500;600;700&family=Noto+Serif+JP:wght@700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
```

Hiragino Sans / Hiragino Mincho are system fonts on macOS — no download needed. The CSS font-family stack falls through: Hiragino → Noto → Meiryo → system.

Only load `Noto Serif JP` weight 700 (bold) since it's used sparingly for page headings only.

## Execution order

**Phase 0 — Foundation (do first, unblocks everything)**

1. **Extract components** from App.tsx into separate files — never restyle a 1100-line file
2. **Update `App.css`** with new theme tokens + utility classes + font loading

**Phase 1 — Chrome (the persistent frame)**

3. **Restyle header** — dark navy bar with brand mark
4. **Restyle nav tabs** — full-width, border-bottom active, serif page headings
5. **Restyle market bar** — tighter, below nav
6. **Restyle footer** — publication-style with top rule

**Phase 2 — Landing page**

7. **Restyle earnings feed** — publication style, NEW badges, no card borders

**Phase 3 — Core experience**

8. **Restyle stock page** — tabbed sections with stock header
9. **Restyle CompanyStats** — borderless key-value grid with section rules
10. **Restyle chat UI** — publication-style Q&A, no bubbles

**Phase 4 — Secondary tabs**

11. **Restyle heatmap** — tighter grid with explicit color mapping
12. **Restyle calendar** — table format
13. **Restyle 適時開示** — table format
14. **Restyle AI研究レポート** — magazine cards

**Phase 5 — Polish**

15. **Loading states** — warm gray pulse, no white shimmer
16. **Empty states** — understated centered text
17. **Mobile test** — horizontal scroll on tabs, no layout breaks
18. **Build verification** — `npm run build` clean, all tabs functional

## Verification

After each step, run `npm run build` to verify no TypeScript errors. After all steps:

1. `cd web && npm run build` — clean build
2. Open http://localhost:5173 — dark header visible, new typography
3. Click each tab — all 6 tabs render correctly
4. Click a stock (e.g. 9984) — tabbed stock page with 7 sub-tabs
5. Check each sub-tab: 概要/業績/株価/財務/適時開示/ニュース/AI分析
6. Chat still works (AI分析 tab)
7. Mobile: resize browser to 375px — tabs scroll, no layout breaks
8. Heatmap: 225 stocks in tight grid
9. 適時開示: table format with filter pills
10. AI研究レポート: magazine-style cards, paywall works

## DO NOT change

- **Data fetching logic** — all `fetch()` calls, API URLs, response parsing stay exactly the same
- **URL routing** — `navigate()`, `pathToState()`, `stateToPath()` untouched
- **sessionStorage chat persistence** — keep as-is
- **SSE parser** — `createSSEParser()` untouched
- **Signal classification** — 5-level system stays
- **Watchlist/premium/quota logic** — business logic untouched

Only CSS classes and JSX structure change. No data flow modifications.
