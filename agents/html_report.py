"""
Generate HTML reports for Japanese equity research.

Two report types:
  - Rapid Rating: one-pager with rating badge, metrics sidebar, factors, P&L table
  - Deep Research: multi-section report with charts, tables, bull/bear analysis

Design reference: Sessa Partners Quick Look, Goldman Sachs one-pagers.
Charts rendered as inline SVG. Self-contained single HTML file (no external deps).
"""

import json
import re
from datetime import datetime
from pathlib import Path


def _strip_md(text: str) -> str:
    """Remove ALL markdown — use for plain-text contexts (HTML attributes, etc)."""
    return text.replace("**", "").replace("__", "").replace("*", "")


# Preserve-and-highlight inline markdown for body text.
# Order matters: bold must be replaced BEFORE stripping stray asterisks.
_BOLD_RE = re.compile(r"\*\*([^*\n]+?)\*\*")
_QUOTE_RE = re.compile(r"「([^」\n]+)」")
# Auto-highlight numeric values with units — the stuff readers actually scan for.
# Matches: +5.2%, -3.1%, 1,250億円, 4,385億円, 62.2倍, +0.6pp, ¥4,016, ¥2.3億円, ¥45B
_NUM_UNIT_RE = re.compile(
    r"("
    r"[+\-]?[\d,]+(?:\.\d+)?\s*(?:%|兆円|億円|百万円|万円|億|倍|pp|pt|bp|bps)"
    r"|¥\s*[\d,]+(?:\.\d+)?\s*(?:兆円|億円|百万円|万円|億|円)?"
    r")"
)


def _inline_md(text: str) -> str:
    """Convert inline markdown → HTML with auto-highlighting for numbers.

    Preserves semantic emphasis (bold, quoted phrases) and wraps numeric values
    in <span class="data-num"> so important figures visually pop for the reader.
    """
    # **bold** → <strong>
    text = _BOLD_RE.sub(r"<strong>\1</strong>", text)
    # Clean up stray markdown markers (not paired bold)
    text = text.replace("__", "").replace("*", "")
    # 「quoted phrases」 → emphasized
    text = _QUOTE_RE.sub(r"「<em>\1</em>」", text)
    # Highlight numeric values with units
    text = _NUM_UNIT_RE.sub(r'<span class="data-num">\1</span>', text)
    return text


def _fmt_yen(val) -> str:
    try:
        v = float(val)
        if v == 0:
            return "0"
        if abs(v) >= 1_000_000:
            return f"{v / 1_000_000:,.2f}兆"
        if abs(v) >= 10_000:
            return f"{v / 10_000:,.0f}億"
        return f"{v:,.0f}百万"
    except (ValueError, TypeError):
        return str(val)


def _fmt_pct(val) -> str:
    try:
        v = float(val)
        sign = "+" if v > 0 else ""
        return f"{sign}{v:.1f}%"
    except (ValueError, TypeError):
        return str(val)


def _pct_color(val) -> str:
    try:
        v = float(val)
        if v > 0:
            return "#16a34a"
        elif v < 0:
            return "#dc2626"
    except (ValueError, TypeError):
        pass
    return "#64748b"


def _svg_line_chart(prices: list[float], width: int = 360, height: int = 100) -> str:
    """Generate inline SVG line chart from close prices."""
    if not prices or len(prices) < 2:
        return ""
    hi = max(prices)
    lo = min(prices)
    rng = hi - lo or 1
    n = len(prices)
    pad = 6

    points = []
    for i, p in enumerate(prices):
        x = pad + (i / (n - 1)) * (width - 2 * pad)
        y = pad + (1 - (p - lo) / rng) * (height - 2 * pad)
        points.append(f"{x:.1f},{y:.1f}")

    latest = prices[-1]
    change = ((latest - prices[0]) / abs(prices[0]) * 100) if prices[0] else 0
    line_color = "#16a34a" if change >= 0 else "#dc2626"

    return f'''<svg viewBox="0 0 {width} {height + 28}" style="width:100%;max-width:{width}px;">
  <rect x="0" y="0" width="{width}" height="{height}" fill="#fafafa" rx="3"/>
  <line x1="{pad}" y1="{pad}" x2="{width-pad}" y2="{pad}" stroke="#e5e7eb" stroke-width="0.5"/>
  <line x1="{pad}" y1="{height-pad}" x2="{width-pad}" y2="{height-pad}" stroke="#e5e7eb" stroke-width="0.5"/>
  <line x1="{pad}" y1="{height//2}" x2="{width-pad}" y2="{height//2}" stroke="#e5e7eb" stroke-width="0.5" stroke-dasharray="3"/>
  <polyline points="{' '.join(points)}" fill="none" stroke="{line_color}" stroke-width="1.5" stroke-linejoin="round"/>
  <text x="{pad}" y="{height+12}" font-size="10" fill="#94a3b8">安値 ¥{lo:,.0f}</text>
  <text x="{width//2}" y="{height+12}" font-size="10" fill="#334155" text-anchor="middle">終値 ¥{latest:,.0f}（{_fmt_pct(change)}）</text>
  <text x="{width-pad}" y="{height+12}" font-size="10" fill="#94a3b8" text-anchor="end">高値 ¥{hi:,.0f}</text>
</svg>'''


def _svg_bar_chart(items: list[dict], width: int = 560, height: int = 220) -> str:
    """3-tier profit trend bar chart matching the company-page convention.

    items = [{period, op, ordinary, pretax, net}, ...]
    Colors follow Japanese financial UI: 赤 series for stronger profit tiers.
    Gracefully degrades if some tiers are missing.
    """
    if not items:
        return ""

    # Column definitions — ordered 営業 → 経常 (fallback 税引前) → 最終
    # Only include series that have at least one non-null value.
    has_op  = any(it.get("op") is not None for it in items)
    has_ord = any(it.get("ordinary") is not None for it in items)
    has_pt  = any(it.get("pretax") is not None for it in items)
    has_net = any(it.get("net") is not None for it in items)

    series_defs = []
    if has_op:  series_defs.append(("op",       "営業利益", "#DC2626"))
    # JP-GAAP prefers 経常; IFRS companies show 税引前 instead
    if has_ord: series_defs.append(("ordinary", "経常利益", "#E11D48"))
    elif has_pt: series_defs.append(("pretax",  "税引前利益", "#F59E0B"))
    if has_net: series_defs.append(("net",      "最終利益", "#2563EB"))

    if not series_defs:
        # Back-compat: legacy {label, value} shape (old non-profit charts)
        series_defs = [("value", items[0].get("label", ""), "#DC2626")] if items and items[0].get("value") is not None else []
        if not series_defs:
            return ""

    # Gather all non-null values across series for axis scaling
    all_vals = []
    for it in items:
        for key, _, _ in series_defs:
            v = it.get(key)
            if v is not None:
                try: all_vals.append(float(v))
                except (TypeError, ValueError): pass
    if not all_vals:
        return ""

    v_max = max(0.0, max(all_vals))
    v_min = min(0.0, min(all_vals))
    rng = (v_max - v_min) or abs(v_max) or 1.0

    # Layout
    pad_l, pad_r, pad_t, pad_b = 56, 16, 28, 28
    cw = width - pad_l - pad_r
    ch = height - pad_t - pad_b
    n = len(items)
    group_w = cw / n if n else 0
    n_series = len(series_defs)
    bar_w = min(group_w * 0.72 / max(1, n_series), 28)
    bar_gap = 2
    zero_y = pad_t + ch * (v_max / rng)
    y_of = lambda v: pad_t + ch * (1 - (v - v_min) / rng)

    def _fmt(v: float) -> str:
        av = abs(v)
        sign = "-" if v < 0 else ""
        if av >= 1_000_000: return f"{sign}{av/1_000_000:.1f}兆"
        if av >= 10_000:    return f"{sign}{round(av/100):,.0f}億"
        if av >= 100:       return f"{sign}{round(av):,}"
        return f"{sign}{av:.1f}"

    parts = []

    # Background grid (3 horizontal lines)
    for g in range(4):
        gv = v_min + rng * g / 3
        gy = y_of(gv)
        parts.append(f'<line x1="{pad_l}" y1="{gy}" x2="{width-pad_r}" y2="{gy}" stroke="#F0F1F3" stroke-width="0.5"/>')
        parts.append(f'<text x="{pad_l - 4}" y="{gy + 3}" text-anchor="end" font-size="8" fill="#9CA3AF" font-family="JetBrains Mono, monospace">{_fmt(gv)}</text>')

    # Zero line (if mixed-sign)
    if v_min < 0:
        parts.append(f'<line x1="{pad_l}" y1="{zero_y}" x2="{width-pad_r}" y2="{zero_y}" stroke="#6B7280" stroke-width="0.7"/>')

    # Bars
    for pi, it in enumerate(items):
        group_x = pad_l + group_w * pi
        total_w = n_series * bar_w + (n_series - 1) * bar_gap
        start_x = group_x + (group_w - total_w) / 2
        for si, (key, _, color) in enumerate(series_defs):
            v = it.get(key)
            if v is None: continue
            try: v = float(v)
            except (TypeError, ValueError): continue
            x = start_x + si * (bar_w + bar_gap)
            y = y_of(v) if v >= 0 else zero_y
            bh = abs(y_of(v) - zero_y)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(1, bh):.1f}" fill="{color}" opacity="0.9" rx="1.5"/>')

    # Period labels (below X axis)
    for pi, it in enumerate(items):
        label = str(it.get("period", ""))
        # Shorten "2024年3月期 Q2" → "24/3 Q2"
        import re as _re_local
        m = _re_local.match(r"(\d{4})年(\d+)月期\s*(.*)", label)
        short = f"{m.group(1)[-2:]}/{m.group(2)} {m.group(3)}".strip() if m else label[:8]
        cx = pad_l + group_w * (pi + 0.5)
        parts.append(f'<text x="{cx:.1f}" y="{height - 10}" text-anchor="middle" font-size="9" fill="#6B7280" font-family="JetBrains Mono, monospace">{short}</text>')

    # Legend (top)
    lx = pad_l
    for _, name, color in series_defs:
        parts.append(f'<rect x="{lx}" y="6" width="8" height="8" fill="{color}" rx="1"/>')
        parts.append(f'<text x="{lx + 12}" y="13" font-size="9" fill="#4A4A4A">{name}</text>')
        lx += 16 + len(name) * 7

    return f'<svg viewBox="0 0 {width} {height}" style="width:100%;max-width:{width}px;">{"".join(parts)}</svg>'


_LLM_PREAMBLE_PATTERNS = [
    re.compile(r"^Now I have all the data needed\.?\s*Here is the section:?\s*", re.IGNORECASE),
    re.compile(r"^Here is the (?:section|analysis|report)[:\s]*", re.IGNORECASE),
    re.compile(r"^(?:以下|こちら)(?:が|は)(?:セクション|分析|レポート)(?:です|になります)[。：:\s]*", re.IGNORECASE),
    re.compile(r"^Let me (?:write|provide|create) (?:the|this) section[:\s]*", re.IGNORECASE),
]


def _strip_llm_preamble(text: str) -> str:
    """Remove common LLM preamble lines that leak into report content."""
    lines = text.split("\n")
    cleaned = []
    for line in lines:
        s = line.strip()
        skip = False
        for pat in _LLM_PREAMBLE_PATTERNS:
            if pat.match(s):
                skip = True
                break
        if not skip:
            cleaned.append(line)
    return "\n".join(cleaned)


_BULLET_RE = re.compile(r"^(?:[-*・]|\d+[\.\)])\s+(.+)$")


def _md_to_html(text: str) -> str:
    """Minimal markdown→HTML: tables, headings, bullet lists, paragraphs.

    Preserves **bold** and auto-highlights numeric values via _inline_md.
    Consecutive bullet lines group into a <ul class="body-list">.
    """
    text = _strip_llm_preamble(text)
    # Strip raw unrendered data markers
    text = re.sub(r"\{\{[A-Z_:0-9]+\}\}", "", text)

    lines = text.split("\n")
    out: list[str] = []
    in_table = False
    table_buf: list[str] = []
    list_buf: list[str] = []

    def flush_table():
        nonlocal in_table
        if not table_buf:
            return
        rows = []
        for line in table_buf:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows.append(cells)
        if len(rows) >= 2:
            hdr = rows[0]
            data_rows = [r for i, r in enumerate(rows) if i > 0 and not re.match(r'^[\s\-:|]+$', "|".join(r))]
            out.append('<table class="data-table"><thead><tr>')
            for hi, h in enumerate(hdr):
                align = ' style="text-align:right"' if hi > 0 else ""
                out.append(f"<th{align}>{_inline_md(h)}</th>")
            out.append("</tr></thead><tbody>")
            for dr in data_rows:
                out.append("<tr>")
                for j, cell in enumerate(dr):
                    cls = ""
                    if cell.startswith("+"):
                        cls = ' class="positive"'
                    elif cell.startswith("-") or cell.startswith("▲"):
                        cls = ' class="negative"'
                    align = ' style="text-align:right"' if j > 0 else ""
                    out.append(f"<td{cls}{align}>{_inline_md(cell)}</td>")
                out.append("</tr>")
            out.append("</tbody></table>")
        table_buf.clear()
        in_table = False

    def flush_list():
        if not list_buf:
            return
        out.append('<ul class="body-list">')
        for item in list_buf:
            out.append(f"<li>{_inline_md(item)}</li>")
        out.append("</ul>")
        list_buf.clear()

    for line in lines:
        s = line.strip()

        # Table row
        if s.startswith("|") and s.endswith("|"):
            flush_list()
            in_table = True
            table_buf.append(s)
            continue

        # Bullet line (- / * / ・ / "1." / "1)")
        bm = _BULLET_RE.match(s)
        if bm:
            if in_table:
                flush_table()
            list_buf.append(bm.group(1))
            continue

        # Anything else terminates table/list
        if in_table:
            flush_table()
        flush_list()

        if s.startswith("## "):
            out.append(f"<h2>{_inline_md(s[3:])}</h2>")
        elif s.startswith("### "):
            out.append(f"<h3>{_inline_md(s[4:])}</h3>")
        elif s == "":
            continue
        else:
            out.append(f"<p>{_inline_md(s)}</p>")

    # Flush trailing buffers
    if in_table:
        flush_table()
    flush_list()
    return "\n".join(out)


# =========================================================================
# Shared CSS
# =========================================================================

_CSS = """
:root {
  --black: #1a1a1a;
  --dark: #333;
  --body: #4a4a4a;
  --gray: #888;
  --light: #c0c0c0;
  --rule: #e0e0e0;
  --bg: #fafafa;
  --accent: #0050a0;
  --green: #16a34a;
  --red: #dc2626;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: "Hiragino Sans", "Hiragino Kaku Gothic ProN", "Noto Sans JP", sans-serif;
  font-size: 13px;
  line-height: 1.65;
  color: var(--body);
  max-width: 900px;
  margin: 0 auto;
  padding: 24px 32px;
  background: #fff;
}
@media print {
  body { max-width: 100%; padding: 10mm 15mm; font-size: 10px; }
  .page-break { page-break-before: always; }
}

/* Header */
.report-header {
  display: flex; justify-content: space-between; align-items: center;
  border-bottom: 1px solid var(--rule); padding-bottom: 6px; margin-bottom: 12px;
}
.report-header .brand { font-size: 11px; color: var(--accent); letter-spacing: 1px; }
.report-header .date { font-size: 11px; color: var(--gray); }

/* Title */
.company-title {
  font-size: 24px; font-weight: 700; color: var(--black);
  border-bottom: 3px solid var(--black); padding-bottom: 6px; margin-bottom: 4px;
}
.subtitle { font-size: 12px; color: var(--gray); margin-bottom: 16px; }

/* Rating */
.rating-line {
  display: flex; align-items: center; gap: 12px; margin-bottom: 12px;
}
.rating-badge {
  display: inline-block; padding: 4px 16px; border-radius: 4px;
  font-size: 16px; font-weight: 700; letter-spacing: 1px;
}
.rating-badge.positive { background: #dcfce7; color: var(--green); }
.rating-badge.slightly-positive { background: #ecfccb; color: #4d7c0f; }
.rating-badge.mixed { background: #f3f4f6; color: #4b5563; }
.rating-badge.slightly-negative { background: #fed7aa; color: #c2410c; }
.rating-badge.negative { background: #fee2e2; color: var(--red); }
.confidence { font-size: 12px; color: var(--gray); }

/* Two-column layout */
.two-col { display: flex; gap: 24px; margin: 16px 0; }
.col-main { flex: 2; }
.col-side {
  flex: 0 0 220px; border-left: 1px solid var(--rule); padding-left: 20px;
}

/* Headings */
h2 {
  font-size: 15px; font-weight: 700; color: var(--black);
  border-left: 3px solid var(--accent); padding-left: 8px;
  margin: 20px 0 8px 0;
}
h3 { font-size: 13px; font-weight: 700; color: var(--dark); margin: 12px 0 4px 0; }
p { margin: 6px 0 10px 0; }

/* Body bullet lists — properly separated items with breathing room */
ul.body-list {
  list-style: none;
  padding: 0;
  margin: 8px 0 12px 0;
}
ul.body-list li {
  position: relative;
  padding: 4px 0 4px 18px;
  line-height: 1.7;
  border-bottom: 1px dashed #F0F1F3;
}
ul.body-list li:last-child { border-bottom: none; }
ul.body-list li::before {
  content: "●";
  position: absolute;
  left: 0;
  top: 5px;
  color: var(--accent);
  font-size: 8px;
}

/* Highlight numeric data points — percentages, 億円, 倍, pp, ¥ amounts */
.data-num {
  font-weight: 700;
  color: var(--black);
  background: #FFF8E1;
  padding: 0 3px;
  border-radius: 2px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* Bold spans in body text — use color accent, not just weight */
strong {
  font-weight: 700;
  color: var(--black);
}

/* Quoted phrases (「...」) — italic + subtle background */
em {
  font-style: normal;
  background: #F3F4F6;
  padding: 0 2px;
  border-radius: 2px;
  color: var(--dark);
}

/* Tables */
.data-table {
  width: 100%; border-collapse: collapse; font-size: 12px; margin: 8px 0 12px 0;
}
.data-table th {
  border-top: 2px solid var(--black); border-bottom: 1px solid var(--dark);
  padding: 4px 8px; font-size: 11px; color: var(--dark);
  font-weight: 700; white-space: nowrap;
}
.data-table th:first-child { text-align: left; }
.data-table th:not(:first-child) { text-align: right; }
.data-table td {
  padding: 3px 8px; border-bottom: 1px solid var(--rule);
  font-size: 11px; white-space: nowrap;
}
.data-table td:not(:first-child) { text-align: right; }
.data-table tr:last-child td { border-bottom: 2px solid var(--dark); }
.data-table .positive { color: var(--green); font-weight: 600; }
.data-table .negative { color: var(--red); font-weight: 600; }

/* Metrics sidebar */
.metric-row {
  display: flex; justify-content: space-between; padding: 2px 0;
  border-bottom: 1px solid #f0f0f0; font-size: 12px;
}
.metric-row .label { color: var(--gray); }
.metric-row .value { font-weight: 600; color: var(--black); }

/* Factors */
.factor-list { list-style: none; padding: 0; }
.factor-list li { padding: 4px 0 4px 12px; position: relative; font-size: 12px; line-height: 1.5; }
.factor-list li::before { position: absolute; left: 0; }
.factor-list.positive li::before { content: "■"; color: var(--green); font-size: 8px; top: 7px; }
.factor-list.negative li::before { content: "▲"; color: var(--red); font-size: 8px; top: 7px; }
.factor-list .weight { font-size: 10px; color: var(--gray); margin-left: 4px; }
.factor-list .evidence { font-size: 10px; color: var(--gray); display: block; padding-left: 0; }

/* Flags */
.flags { display: flex; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
.flag-pill {
  font-size: 10px; padding: 1px 8px; border-radius: 3px;
  background: #fef3c7; color: #92400e; font-weight: 600;
}

/* Bull/Bear */
.bull-bear { display: flex; gap: 16px; margin: 16px 0; }
.bull-bear .bull, .bull-bear .bear {
  flex: 1;
  padding: 12px 14px;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.65;
}
.bull-bear .bull { background: #f0fdf4; border-left: 3px solid var(--green); }
.bull-bear .bear { background: #fef2f2; border-left: 3px solid var(--red); }
.bull-bear h4 { font-size: 12px; margin-bottom: 6px; font-weight: 700; }
.bull-bear .bull h4 { color: var(--green); }
.bull-bear .bear h4 { color: var(--red); }
.bull-bear ul.body-list { margin: 4px 0 0 0; }
.bull-bear ul.body-list li { border-bottom: 1px dashed rgba(0,0,0,0.06); padding: 3px 0 3px 16px; }
.bull-bear .bull ul.body-list li::before { color: var(--green); }
.bull-bear .bear ul.body-list li::before { color: var(--red); }
.bull-bear p { margin: 3px 0; font-size: 12px; }

/* Disclaimer */
.disclaimer {
  margin-top: 24px; padding: 8px; border-top: 1px solid var(--rule);
  font-size: 10px; color: var(--light); text-align: center;
}
"""


# =========================================================================
# Rapid Rating HTML
# =========================================================================

def generate_rapid_rating_html(data: dict, output_path: str):
    rating = data["rating"]
    conf = data["confidence"]
    # Map 5-way rating to CSS badge class
    badge_cls = {
        "POSITIVE": "positive",
        "SLIGHTLY_POSITIVE": "slightly-positive",
        "MIXED": "mixed",
        "SLIGHTLY_NEGATIVE": "slightly-negative",
        "NEGATIVE": "negative",
    }.get(rating, "mixed")

    # Metrics sidebar
    metrics_html = ""
    for k, m in data.get("metrics", {}).items():
        v = m["value"]
        u = m["unit"]
        disp = _fmt_pct(v) if u == "percent" else f"{v:,.1f}"
        color = _pct_color(v) if u == "percent" else "var(--black)"
        metrics_html += f'<div class="metric-row"><span class="label">{m["name"]}</span><span class="value" style="color:{color}">{disp}</span></div>\n'

    # Raw financials
    rf = data.get("raw_financial", {})
    fin_html = ""
    if rf:
        for label, key in [("売上高", "revenue"), ("営業利益", "operating_profit"), ("純利益", "net_income"), ("一株利益", "eps")]:
            val = rf.get(key, "0")
            if key == "eps":
                fin_html += f'<div class="metric-row"><span class="label">{label}</span><span class="value">¥{float(val):,.1f}</span></div>\n'
            else:
                fin_html += f'<div class="metric-row"><span class="label">{label}</span><span class="value">{_fmt_yen(val)}</span></div>\n'

    # Stock chart
    chart_html = ""
    try:
        from agents.data_layer.tools import Tools
        prices = Tools().get_prices(data["company_ticker"], 132)
        closes = [p["close"] for p in prices if p.get("close")]
        if closes:
            chart_html = _svg_line_chart(closes)
    except Exception:
        pass

    # Profit trend
    trend_html = ""
    if data.get("profit_trend"):
        trend_html = _svg_bar_chart(data["profit_trend"])

    # Flags
    flags_html = "".join(f'<span class="flag-pill">{f}</span>' for f in data.get("flags", []))

    # Factors
    def _factors_html(factors, cls):
        if not factors:
            return ""
        items = ""
        for f in factors:
            w = f"<span class='weight'>({f['weight']:.0%})</span>" if f.get("weight") else ""
            ev = f"<span class='evidence'>{_strip_md(f['evidence'])}</span>" if f.get("evidence") else ""
            items += f"<li>{_strip_md(f['factor'])} {w}{ev}</li>\n"
        return f'<ul class="factor-list {cls}">{items}</ul>'

    pos_html = _factors_html(data.get("positive_factors", []), "positive")
    neg_html = _factors_html(data.get("negative_factors", []), "negative")

    # P&L table
    pl_html = _md_to_html(data.get("pl_table", "")) if data.get("pl_table") else ""

    # Sections
    sections_html = ""
    for s in data.get("sections", []):
        sections_html += f'<h2>{s["title"]}</h2>\n{_md_to_html(s["content"])}\n'

    # Disclosure + News
    disc_html = _md_to_html(data.get("disclosure_table", "")) if data.get("disclosure_table") else ""
    news_html = _md_to_html(data.get("news_table", "")) if data.get("news_table") else ""

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{data["company_name"]}（{data["company_ticker"]}）Rapid Rating</title>
<style>{_CSS}</style>
</head>
<body>

<div class="report-header">
  <span class="brand">Nikkei225 AI — Rapid Rating</span>
  <span class="date">{data.get("generated_at", "")}</span>
</div>

<div class="company-title">{data["company_name"]}｜{data["company_ticker"]}</div>
<div class="subtitle">{data["fiscal_period"]}</div>

<div class="rating-line">
  <span class="rating-badge {badge_cls}">{rating}</span>
  <span class="confidence">確信度 {conf:.0%}</span>
</div>

<div class="two-col">
  <div class="col-main">
    <h3>サマリー</h3>
    <p>{_strip_md(data.get("rating_explanation", ""))}</p>
    {f'<div class="flags">{flags_html}</div>' if flags_html else ""}
    {f"<h3>ポジティブ要因</h3>{pos_html}" if pos_html else ""}
    {f"<h3>ネガティブ要因</h3>{neg_html}" if neg_html else ""}
  </div>
  <div class="col-side">
    <h3>主要指標</h3>
    {metrics_html}
    <h3 style="margin-top:10px;">決算数値</h3>
    {fin_html}
    {f"<h3 style='margin-top:10px;'>株価チャート（6ヶ月）</h3>{chart_html}" if chart_html else ""}
  </div>
</div>

{f"<h2>利益推移（営業・経常・最終）</h2>{trend_html}" if trend_html else ""}
{f"<h2>損益計算書（期間比較）</h2>{pl_html}" if pl_html else ""}

<h2>詳細分析</h2>
{sections_html}

{f"<h2>最近のIR開示</h2>{disc_html}" if disc_html else ""}
{f"<h2>最近のニュース</h2>{news_html}" if news_html else ""}

<div class="disclaimer">本レポートは公開情報の機械的な整理・分析であり、投資助言ではありません。<br>Nikkei225 AI FinAgent Pipeline により自動生成</div>
</body>
</html>"""

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding="utf-8")
    print(f"HTML saved: {output_path}")


# =========================================================================
# Deep Research HTML
# =========================================================================

def generate_deep_research_html(data: dict, output_path: str):
    # Auto-generate missing data
    code = None
    code_match = re.search(r"(\d{4})", data.get("stock_summary", "") + data.get("rendered_text", "")[:200])
    if code_match:
        code = code_match.group(1)

    if code:
        try:
            from agents.report.renderer import ReportRenderer
            r = ReportRenderer()
            if not data.get("key_metrics_table"):
                data["key_metrics_table"] = r.render("{{KEY_METRICS}}", code, "markdown")
            if not data.get("pl_table"):
                data["pl_table"] = r.render(f"{{{{PL_TABLE:{code}:4}}}}", code, "markdown")
        except Exception:
            pass

    # Parse exec summary — split bull/bear/risk
    exec_text = _strip_md(data.get("executive_summary", ""))
    main_summary = exec_text
    bull_text, bear_text, risk_text = "", "", ""

    for marker, attr in [("【ポジティブシナリオ】", "bull"), ("【ネガティブシナリオ】", "bear"), ("【主要リスク要因】", "risk")]:
        if marker in main_summary:
            parts = main_summary.split(marker, 1)
            main_summary = parts[0].strip()
            remainder = parts[1]
            next_cut = len(remainder)
            for m2 in ["【ポジティブシナリオ】", "【ネガティブシナリオ】", "【主要リスク要因】", "\n---\n"]:
                idx = remainder.find(m2)
                if idx != -1 and idx < next_cut:
                    next_cut = idx
            val = remainder[:next_cut].strip()
            if attr == "bull": bull_text = val
            elif attr == "bear": bear_text = val
            else: risk_text = val
            main_summary += remainder[next_cut:]

    for sep in ["\n---\n", "本レポートは公開情報"]:
        if sep in main_summary:
            main_summary = main_summary.split(sep)[0].strip()
    main_summary = re.sub(r"\{\{[A-Z_:0-9]+\}\}", "", main_summary).strip()

    # Key metrics sidebar
    km_html = _md_to_html(data.get("key_metrics_table", ""))

    # Stock chart
    chart_html = ""
    if code:
        try:
            from agents.data_layer.tools import Tools
            prices = Tools().get_prices(code, 132)
            closes = [p["close"] for p in prices if p.get("close")]
            if closes:
                chart_html = _svg_line_chart(closes)
        except Exception:
            pass

    # P&L table
    pl_html = _md_to_html(data.get("pl_table", "")) if data.get("pl_table") else ""

    # Bull/Bear — run through full markdown converter so bullets and bold render
    bull_bear_html = ""
    bull = bull_text or data.get("bull_factors", "")
    bear = bear_text or data.get("bear_factors", "")
    if bull or bear:
        bull_div = f'<div class="bull"><h4>ポジティブシナリオ</h4>{_md_to_html(bull)}</div>' if bull else ""
        bear_div = f'<div class="bear"><h4>ネガティブシナリオ</h4>{_md_to_html(bear)}</div>' if bear else ""
        bull_bear_html = f'<div class="bull-bear">{bull_div}{bear_div}</div>'

    # Risk
    risk_html = f"<h2>主要リスク要因</h2>{_md_to_html(risk_text)}" if risk_text else ""

    # Main content
    content_html = ""
    if data.get("rendered_text"):
        clean = re.sub(r"\{\{[A-Z_:0-9]+\}\}", "", data["rendered_text"])
        content_html = _md_to_html(clean)
    else:
        for s in data.get("sections", []):
            content_html += f'<h2>{s["title"]}</h2>\n{_md_to_html(s["content"])}\n'

    html = f"""<!DOCTYPE html>
<html lang="ja">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{data.get("title", "Deep Research")}</title>
<style>{_CSS}</style>
</head>
<body>

<div class="report-header">
  <span class="brand">Nikkei225 AI — Deep Research</span>
  <span class="date">{data.get("generated_at", "")}</span>
</div>

<div class="company-title">{data.get("title", "")}</div>
<div class="subtitle">{data.get("query", "")}</div>

<div class="two-col">
  <div class="col-main">
    <h3>サマリー</h3>
    {_md_to_html(main_summary)}
  </div>
  <div class="col-side">
    {f"<h3>主要指標</h3>{km_html}" if km_html else ""}
    {f"<h3 style='margin-top:10px;'>株価チャート（6ヶ月）</h3>{chart_html}" if chart_html else ""}
  </div>
</div>

{bull_bear_html}

{f"<h2>損益計算書（期間比較）</h2>{pl_html}" if pl_html else ""}

{risk_html}

{content_html}

<div class="disclaimer">本レポートは公開情報の機械的な整理・分析であり、投資助言ではありません。<br>Nikkei225 AI FinAgent Pipeline により自動生成</div>
</body>
</html>"""

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(html, encoding="utf-8")
    print(f"HTML saved: {output_path}")
