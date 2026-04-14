# Design System — Nikkei225 AI

## Product Context
- **What this is:** Conversational AI analyst for Japanese equities. FinChat (Fiscal.ai) for Japanese stocks.
- **Who it's for:** Active individual investors (個人投資家) trading 20-50 Japanese stocks. Uses Kabutan daily.
- **Space/industry:** Japanese equity analysis (Kabutan, Yahoo Finance JP, IRBANK, Fiscal.ai, BridgeWise)
- **Project type:** Web app (data dashboard + conversational AI chat)

## Aesthetic Direction
- **Direction:** Industrial/Utilitarian with Japanese financial density
- **Decoration level:** Minimal — typography and data do the work. No gradients, no blobs, no decorative elements. The only visual flourish is the signal system (colored dots + badges).
- **Mood:** Bloomberg terminal that speaks Japanese and has a friendly AI assistant. Professional, fast, trustworthy. Dense where it shows data, calm where it hosts conversation.
- **Reference sites:** Kabutan (kabutan.jp) for density, Fiscal.ai for chat-beside-data pattern, Yahoo Finance Japan for Japanese conventions
- **Key design insight:** Split personality density. Data areas use Kabutan-level compact spacing. Chat areas use comfortable spacing with generous line height. No existing Japanese financial tool does this because none have a real chat product.

## Typography
- **Display/Hero:** Noto Sans JP 600 (SemiBold) — standard Japanese web font, excellent CJK support, free via Google Fonts CDN
- **Body:** Noto Sans JP 400 (Regular), 500 (Medium) for emphasis
- **UI/Labels:** Noto Sans JP 500, 10px, uppercase with letter-spacing 0.06-0.08em
- **Data/Tables:** JetBrains Mono — tabular-nums support, clear digit distinction at small sizes, monospace alignment for financial numbers
- **Code:** JetBrains Mono
- **Loading:** Google Fonts CDN: `https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Noto+Sans+JP:wght@400;500;600;700&display=swap`
- **Scale:**
  - 10px / 500 — Labels, captions, timestamps (uppercase, tracking-wider)
  - 11px / 400 — Small body, feed summaries, risk flags
  - 12px / 400 — Table data (JetBrains Mono), feed metrics
  - 13px / 400 — Body text, chat messages
  - 14px / 600 — Subheadings, section titles
  - 18px / 600 — Page titles
- **Line height:** 1.3 for data/tables (dense), 1.5 for UI, 1.6 for chat/prose (comfortable)
- **Japanese typography rules:** No CSS italics on Japanese text (renders as forced oblique). Use font-weight variation or brackets instead. Optimal line length: ~30 characters for Japanese prose.

## Color
- **Approach:** Restrained — 1 accent + Japanese signal colors + neutrals. Color is rare and meaningful.
- **Palette (Light):**

| Token | Hex | Usage |
|---|---|---|
| `--color-bg` | `#FFFFFF` | Page background |
| `--color-surface` | `#F7F8FA` | Cards, panels, chat background |
| `--color-surface-hover` | `#EFF0F3` | Hover state on surface elements |
| `--color-border` | `#E5E7EB` | Primary borders |
| `--color-border-light` | `#F0F1F3` | Subtle dividers, table row borders |
| `--color-text-primary` | `#1A1A2E` | Headings, primary content |
| `--color-text-secondary` | `#6B7280` | Body text, descriptions |
| `--color-text-muted` | `#9CA3AF` | Labels, timestamps, placeholders |
| `--color-accent` | `#0891B2` | Links, interactive elements, brand |
| `--color-accent-light` | `#ECFEFF` | Accent backgrounds (suggested questions, hover) |
| `--color-accent-hover` | `#0E7490` | Accent hover state |
| `--color-positive` | `#DC2626` | Positive/up (Japanese convention: red = up) |
| `--color-negative` | `#2563EB` | Negative/down (Japanese convention: blue = down) |
| `--color-neutral` | `#6B7280` | Neutral signal |

- **Palette (Dark):**

| Token | Hex | Usage |
|---|---|---|
| `--color-bg` | `#0F0F1A` | Page background |
| `--color-surface` | `#1A1A2E` | Cards, panels |
| `--color-surface-hover` | `#252540` | Hover state |
| `--color-border` | `#2D2D4A` | Primary borders |
| `--color-border-light` | `#1F1F36` | Subtle dividers |
| `--color-text-primary` | `#E5E7EB` | Headings, primary content |
| `--color-text-secondary` | `#9CA3AF` | Body text |
| `--color-text-muted` | `#6B7280` | Labels, timestamps |

- **Semantic colors:** success `#16A34A`, warning `#D97706`, error `#DC2626`, info `#2563EB`
- **Dark mode strategy:** Swap CSS custom properties via `[data-theme="dark"]` selector. Manual toggle + `prefers-color-scheme` media query. Reduce saturation 10-20% for accent/signal colors in dark mode to avoid eye strain.
- **Color independence:** Signal dots MUST include text labels (ポジティブ/ネガティブ/ニュートラル) alongside color for color-blind accessibility. Change percentages always include +/- prefix.

## Spacing
- **Base unit:** 4px
- **Density:** Split personality — compact for data, comfortable for chat
- **Scale:** 2xs(2px) xs(4px) sm(8px) md(16px) lg(24px) xl(32px) 2xl(48px) 3xl(64px)
- **Data density (compact):**
  - Table cell padding: 4-6px (`py-1 px-1.5`)
  - Table font size: 11-12px
  - Table line height: 1.3
  - Card padding: 10-12px
  - Section gaps: 10px
- **Chat density (comfortable):**
  - Chat bubble padding: 8-12px
  - Chat message font size: 13px
  - Chat line height: 1.6
  - Message gap: 8px
  - Chat panel padding: 10-12px
- **General:**
  - Card padding: 12-16px
  - Section gaps: 16px
  - Page padding: 12px (mobile), 24px (desktop)

## Layout
- **Approach:** Grid-disciplined with split personality
- **Breakpoints:**
  - Mobile: <768px — single column, tab-based report/chat toggle
  - Tablet: 768-1023px — single column, tab-based toggle
  - Desktop: >=1024px — report (flex-1) + chat (w-96 / 384px) side by side
- **Max content width:** 768px for feed, full-width for stock page
- **Border radius:** 4px buttons / 6px inputs / 8px cards / 12px chat bubbles / full for dots
- **Stock page layout:** Report scrolls independently on left. Chat fixed-height on right with own scroll. Chat-beside-data pattern (Fiscal.ai).
- **Mobile stock page:** Tab-based toggle: "レポート" and "チャット" tabs. Chat tab is default (the core product). Chat input pinned to bottom.

## Motion
- **Approach:** Minimal-functional — only transitions that aid comprehension
- **Easing:** enter(ease-out) exit(ease-in) move(ease-in-out)
- **Duration:** micro(50-100ms) short(150ms) medium(250ms)
- **Specific animations:**
  - Hover states: 100ms ease (buttons, cards, links)
  - Chat message entrance: fade-in 150ms ease-out
  - Loading skeletons: pulse 1.5s ease-in-out infinite
  - Page transitions: none (instant navigation for speed)
  - Streaming text: no animation (appears character by character via SSE)
- **Anti-motion:** No parallax, no scroll-driven animations, no decorative motion. Financial data must feel instant and stable.

## Signal System
- **Positive:** Red dot `#DC2626` + "ポジティブ" label + "+" prefix on numbers
- **Negative:** Blue dot `#2563EB` + "ネガティブ" label + "-" prefix on numbers
- **Neutral:** Gray dot `#6B7280` + "ニュートラル" label
- **Surprise badge:** For |operating profit YoY| > 20%, add colored badge with percentage alongside signal dot
- **Touch targets:** All signal elements minimum 44px tap target on mobile

## Anti-Patterns (never use)
- Purple/violet gradients or blue-to-purple color schemes
- 3-column feature grids with icons in colored circles
- Centered everything layout
- Uniform bubbly border-radius (same large radius on all elements)
- Decorative blobs, floating circles, wavy SVG dividers
- Emoji as design elements in UI chrome (OK in chat content)
- Generic hero sections ("Welcome to..." / "Unlock the power of...")
- Western color conventions for financial signals (green=up, red=down)
- CSS italics on Japanese text
- Inter, Roboto, Arial as primary fonts

## Decisions Log
| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-04-15 | Initial design system created | Created by /design-consultation. Competitive research: Kabutan, Fiscal.ai, Yahoo Finance JP. |
| 2026-04-15 | Noto Sans JP + JetBrains Mono | Noto Sans JP: free, Google Fonts CDN, excellent CJK. JetBrains Mono: best-in-class tabular-nums for financial data. |
| 2026-04-15 | Split personality density | Key design insight: dense for data (Kabutan-level), comfortable for chat. No Japanese financial tool does this. |
| 2026-04-15 | Cyan #0891B2 accent | Differentiates from Kabutan's gray and traditional financial blue/navy. Modern, distinctive. Risk: can feel "tech startup" if overused. |
| 2026-04-15 | Light theme default | Matches Kabutan, Yahoo Finance JP, all major Japanese financial sites. Dark mode available via toggle + prefers-color-scheme. |
| 2026-04-15 | Red=up, Blue=down | Japanese financial convention. Non-negotiable. Note: worse for protanopia/deuteranopia than Western green/red, so always pair with text labels. |
