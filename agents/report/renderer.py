"""
ReportRenderer — pure Python data renderer for report markers.

Replaces {{DATA_MARKERS}} in report text with real data tables from the DB.
Two output modes: "markdown" (for react-markdown) and "html" (for PDF export).

This is NOT an LLM agent. Pure Python, fast, deterministic, no Claude CLI calls.
"""

from __future__ import annotations

import re
import sys
from decimal import Decimal
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from agents.data_layer.tools import Tools
from agents.shared.types import ResearchReport
from pipeline.ratios import format_yen


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TIMEFRAME_DAYS = {
    "1M": 22,
    "3M": 66,
    "6M": 132,
    "1Y": 252,
}


def _pct_change(latest: float, earliest: float) -> float | None:
    """Calculate percentage change, returning None if division is impossible."""
    if earliest is None or earliest == 0:
        return None
    return (latest - earliest) / abs(earliest) * 100


def _format_pct(val: float | None) -> str:
    """Format a percentage with sign prefix."""
    if val is None:
        return "N/A"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.1f}%"


# Japanese translations for doc_type and fiscal_period labels
_DOC_TYPE_JP = {
    "kessan_tanshin": "決算短信",
    "yuho": "有報",
    "chuki_keikaku": "中計",
    "news": "ニュース",
    "ir_presentation": "IR説明",
    "dividend_change": "配当変更",
    "buyback": "自社株買い",
    "ma": "M&A",
    "guidance_revision": "業績修正",
    "other": "その他",
}

def _jp_doc_type(raw: str) -> str:
    return _DOC_TYPE_JP.get(raw, raw)

def _jp_period(raw: str) -> str:
    """Shorten fiscal period labels: '2026年3月期 Full Year' → '26/3通期'"""
    s = raw.replace("Full Year", "通期").replace("full_year", "通期")
    # Shorten "2026年3月期" → "26/3期"
    import re as _re
    m = _re.match(r"(\d{4})年(\d+)月期\s*(.*)", s)
    if m:
        yr = m.group(1)[2:]  # 2026 → 26
        mo = m.group(2)
        rest = m.group(3).strip()
        return f"{yr}/{mo}期{rest}"
    return s


def _html_table(headers: list[str], rows: list[list[str]]) -> str:
    """Build a styled HTML table with alternating row colors."""
    lines = [
        '<table style="border-collapse:collapse;width:100%;font-size:14px;'
        'font-family:\'Noto Sans JP\',sans-serif;">',
        "<thead><tr>",
    ]
    for h in headers:
        lines.append(
            f'<th style="border:1px solid #ddd;padding:8px 12px;'
            f'background:#1a1a2e;color:#fff;text-align:left;">{h}</th>'
        )
    lines.append("</tr></thead><tbody>")

    for i, row in enumerate(rows):
        bg = "#f8f9fa" if i % 2 == 0 else "#ffffff"
        lines.append(f'<tr style="background:{bg};">')
        for cell in row:
            lines.append(
                f'<td style="border:1px solid #ddd;padding:6px 12px;">{cell}</td>'
            )
        lines.append("</tr>")

    lines.append("</tbody></table>")
    return "\n".join(lines)


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    """Build a Markdown table."""
    sep = "|".join("---" for _ in headers)
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "|" + sep + "|"
    body = "\n".join("| " + " | ".join(row) + " |" for row in rows)
    return f"{header_line}\n{sep_line}\n{body}"


def _table(headers: list[str], rows: list[list[str]], mode: str) -> str:
    """Dispatch to markdown or html table builder."""
    if mode == "html":
        return _html_table(headers, rows)
    return _md_table(headers, rows)


def _decimal_float(val: Decimal | None) -> float | None:
    """Convert Decimal to float, returning None for None."""
    if val is None:
        return None
    return float(val)


# ---------------------------------------------------------------------------
# ReportRenderer
# ---------------------------------------------------------------------------

class ReportRenderer:
    """Replaces {{MARKERS}} in report text with real data from the DB."""

    def __init__(self, tools: Tools | None = None):
        self.tools = tools or Tools()

    def render(self, text: str, code: str = None, mode: str = "markdown") -> str:
        """Process text, replacing all {{MARKERS}} with data.

        Args:
            text: Report text containing markers.
            code: Default company code (used when marker doesn't specify one).
            mode: "markdown" or "html".
        """
        text = self._render_key_metrics(text, code, mode)
        text = self._render_stock_charts(text, mode)
        text = self._render_pl_tables(text, mode)
        text = self._render_profit_charts(text, mode)
        text = self._render_bs_tables(text, mode)
        text = self._render_peer_tables(text, mode)
        text = self._render_risk_matrix(text, mode)
        text = self._render_disclosure_tables(text, mode)
        text = self._render_news_tables(text, mode)
        return text

    def render_report(
        self, report: ResearchReport, code: str = None, mode: str = "markdown"
    ) -> str:
        """Render a full ResearchReport, processing all sections."""
        company = code or (
            report.query.target_companies[0]
            if report.query.target_companies
            else None
        )

        parts = []
        parts.append(self.render(report.executive_summary, company, mode))
        for section in report.sections:
            parts.append(f"\n## {section.title}\n\n")
            parts.append(self.render(section.content, company, mode))
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # 1. KEY_METRICS
    # ------------------------------------------------------------------

    def _render_key_metrics(self, text: str, default_code: str, mode: str) -> str:
        pattern = r"\{\{KEY_METRICS(?::([^}]+))?\}\}"

        def _replace(m):
            target = m.group(1) or default_code
            if not target:
                return "（銘柄コード未指定）"
            try:
                fin = self.tools.get_latest_financials(target)
                prices = self.tools.get_prices(target, 60)

                cp = fin.current_period
                eps = _decimal_float(cp.eps)
                dps = _decimal_float(cp.dividend_per_share)

                latest_close = prices[-1]["close"] if prices else None
                earliest_close = prices[0]["close"] if prices else None

                rows = []

                if latest_close is not None:
                    rows.append(["株価", f"¥{latest_close:,.0f}"])

                if latest_close and eps and eps > 0:
                    per = latest_close / eps
                    rows.append(["株価収益率", f"{per:.1f}倍"])

                if eps is not None:
                    rows.append(["一株利益", f"¥{eps:,.0f}"])

                if dps is not None and latest_close and latest_close > 0:
                    div_yield = dps / latest_close * 100
                    rows.append(["配当利回り", f"{div_yield:.2f}%"])

                if latest_close is not None and earliest_close is not None:
                    change = _pct_change(latest_close, earliest_close)
                    rows.append(["60日騰落率", _format_pct(change)])

                if not rows:
                    return "（データなし）"

                return _table(["指標", "値"], rows, mode)
            except Exception:
                return "（データ取得失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 2. STOCK_CHART
    # ------------------------------------------------------------------

    def _render_stock_charts(self, text: str, mode: str) -> str:
        pattern = r"\{\{STOCK_CHART:(\w+):(\w+)\}\}"

        def _replace(m):
            code = m.group(1)
            timeframe = m.group(2)
            days = _TIMEFRAME_DAYS.get(timeframe, 132)
            try:
                prices = self.tools.get_prices(code, days)
                if not prices:
                    return "（株価データなし）"

                closes = [p["close"] for p in prices if p.get("close") is not None]
                if not closes:
                    return "（株価データなし）"

                high = max(closes)
                low = min(closes)
                latest = closes[-1]
                earliest = closes[0]
                change = _pct_change(latest, earliest)

                tf_label = {
                    "1M": "1ヶ月",
                    "3M": "3ヶ月",
                    "6M": "6ヶ月",
                    "1Y": "1年",
                }.get(timeframe, timeframe)

                if mode == "html":
                    return self._svg_line_chart(closes, high, low, latest, tf_label, change)

                # Markdown: text summary
                return (
                    f"**株価推移（{tf_label}）**: "
                    f"高値 ¥{high:,.0f} / "
                    f"安値 ¥{low:,.0f} / "
                    f"終値 ¥{latest:,.0f}（{_format_pct(change)}）"
                )
            except Exception:
                return "（株価データ取得失敗）"

        return re.sub(pattern, _replace, text)

    def _svg_line_chart(
        self,
        closes: list[float],
        high: float,
        low: float,
        latest: float,
        tf_label: str,
        change: float | None,
    ) -> str:
        """Build an inline SVG mini line chart."""
        width, height = 400, 120
        padding = 10
        chart_w = width - 2 * padding
        chart_h = height - 2 * padding

        price_range = high - low if high != low else 1.0
        n = len(closes)
        points = []
        for i, c in enumerate(closes):
            x = padding + (i / max(n - 1, 1)) * chart_w
            y = padding + (1 - (c - low) / price_range) * chart_h
            points.append(f"{x:.1f},{y:.1f}")

        polyline = " ".join(points)
        change_str = _format_pct(change)

        return (
            f'<div style="margin:8px 0;">'
            f'<svg viewBox="0 0 {width} {height}" '
            f'style="width:100%;max-width:{width}px;border:1px solid #ddd;border-radius:4px;">'
            f'<polyline points="{polyline}" fill="none" stroke="#2563eb" stroke-width="1.5"/>'
            f'<text x="{padding}" y="{padding - 2}" font-size="10" fill="#666">'
            f"¥{high:,.0f}</text>"
            f'<text x="{padding}" y="{height - 2}" font-size="10" fill="#666">'
            f"¥{low:,.0f}</text>"
            f'<text x="{width - padding}" y="{padding + 12}" font-size="10" '
            f'fill="#333" text-anchor="end">¥{latest:,.0f}（{change_str}）</text>'
            f"</svg>"
            f'<div style="font-size:12px;color:#666;margin-top:2px;">株価推移（{tf_label}）</div>'
            f"</div>"
        )

    # ------------------------------------------------------------------
    # 3. PL_TABLE
    # ------------------------------------------------------------------

    def _render_pl_tables(self, text: str, mode: str) -> str:
        pattern = r"\{\{PL_TABLE:(\w+):(\d+)\}\}"

        def _replace(m):
            code = m.group(1)
            periods = int(m.group(2))
            try:
                history = self.tools.get_financial_history(code, limit=periods)
                if not history:
                    return "（財務データなし）"

                # Most recent first from tools, reverse for chronological display
                history = list(reversed(history))

                # Determine unit from the latest period
                unit = history[-1].extra.get("unit", 1_000_000) if history else 1_000_000

                # Build headers — translate to short Japanese labels
                headers = ["項目"] + [_jp_period(p.fiscal_period) for p in history]
                # Add YoY column if we have at least 2 periods
                if len(history) >= 2:
                    headers.append("YoY")

                def _make_row(label: str, getter, is_yen: bool = True) -> list[str]:
                    vals = [getter(p) for p in history]
                    row = [label]
                    for v in vals:
                        fv = _decimal_float(v)
                        if is_yen:
                            row.append(format_yen(fv, unit))
                        else:
                            row.append(f"¥{fv:,.1f}" if fv is not None else "N/A")
                    if len(history) >= 2:
                        latest_v = _decimal_float(vals[-1])
                        prev_v = _decimal_float(vals[-2])
                        yoy = _pct_change(latest_v, prev_v) if latest_v is not None and prev_v is not None else None
                        row.append(_format_pct(yoy))
                    return row

                rows = [
                    _make_row("売上高", lambda p: p.revenue),
                    _make_row("営業利益", lambda p: p.operating_profit),
                    _make_row("純利益", lambda p: p.net_income),
                    _make_row("EPS", lambda p: p.eps, is_yen=False),
                ]

                return _table(headers, rows, mode)
            except Exception:
                return "（PL表データ取得失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 4. PROFIT_CHART
    # ------------------------------------------------------------------

    def _render_profit_charts(self, text: str, mode: str) -> str:
        pattern = r"\{\{PROFIT_CHART:(\w+)\}\}"

        def _replace(m):
            code = m.group(1)
            try:
                history = self.tools.get_financial_history(code, limit=6)
                if not history:
                    return "（財務データなし）"

                # Chronological order
                history = list(reversed(history))
                unit = history[-1].extra.get("unit", 1_000_000) if history else 1_000_000

                if mode == "html":
                    return self._svg_bar_chart(history, unit)

                # Markdown: text summary of trends
                lines = ["**収益・利益推移**\n"]
                for p in history:
                    rev = _decimal_float(p.revenue)
                    op = _decimal_float(p.operating_profit)
                    rev_str = format_yen(rev, unit)
                    op_str = format_yen(op, unit)
                    lines.append(f"- {_jp_period(p.fiscal_period)}: 売上 {rev_str} / 営業利益 {op_str}")
                return "\n".join(lines)
            except Exception:
                return "（利益チャートデータ取得失敗）"

        return re.sub(pattern, _replace, text)

    def _svg_bar_chart(self, history: list, unit: int) -> str:
        """Build an inline SVG bar chart showing revenue + operating profit."""
        width, height = 400, 160
        padding = 40
        chart_w = width - 2 * padding
        chart_h = height - 2 * padding

        revenues = [float(p.revenue) for p in history]
        op_profits = [float(p.operating_profit) for p in history]
        all_vals = revenues + op_profits
        max_val = max(all_vals) if all_vals else 1
        if max_val <= 0:
            max_val = 1

        n = len(history)
        bar_group_w = chart_w / max(n, 1)
        bar_w = bar_group_w * 0.35

        elements = []
        for i, p in enumerate(history):
            x_base = padding + i * bar_group_w
            # Revenue bar
            rev_h = (float(p.revenue) / max_val) * chart_h
            rev_y = padding + chart_h - rev_h
            elements.append(
                f'<rect x="{x_base:.1f}" y="{rev_y:.1f}" '
                f'width="{bar_w:.1f}" height="{rev_h:.1f}" fill="#3b82f6" opacity="0.8"/>'
            )
            # Operating profit bar
            op_h = max(0, (float(p.operating_profit) / max_val) * chart_h)
            op_y = padding + chart_h - op_h
            elements.append(
                f'<rect x="{x_base + bar_w:.1f}" y="{op_y:.1f}" '
                f'width="{bar_w:.1f}" height="{op_h:.1f}" fill="#10b981" opacity="0.8"/>'
            )
            # Period label
            label = _jp_period(p.fiscal_period)
            elements.append(
                f'<text x="{x_base + bar_w:.1f}" y="{height - 5}" '
                f'font-size="9" fill="#666" text-anchor="middle">{label}</text>'
            )

        bars = "\n".join(elements)
        return (
            f'<div style="margin:8px 0;">'
            f'<svg viewBox="0 0 {width} {height}" '
            f'style="width:100%;max-width:{width}px;border:1px solid #ddd;border-radius:4px;">'
            f'<line x1="{padding}" y1="{padding + chart_h}" '
            f'x2="{width - padding}" y2="{padding + chart_h}" stroke="#ccc"/>'
            f"{bars}"
            f'<rect x="{width - 100}" y="5" width="10" height="10" fill="#3b82f6" opacity="0.8"/>'
            f'<text x="{width - 85}" y="14" font-size="10" fill="#333">売上高</text>'
            f'<rect x="{width - 100}" y="20" width="10" height="10" fill="#10b981" opacity="0.8"/>'
            f'<text x="{width - 85}" y="29" font-size="10" fill="#333">営業利益</text>'
            f"</svg></div>"
        )

    # ------------------------------------------------------------------
    # 5. BS_TABLE
    # ------------------------------------------------------------------

    def _render_bs_tables(self, text: str, mode: str) -> str:
        pattern = r"\{\{BS_TABLE:(\w+)\}\}"

        def _replace(m):
            code = m.group(1)
            try:
                history = self.tools.get_financial_history(code, limit=2)
                if not history:
                    return "（B/Sデータなし）"

                # Check if any BS data is in the extra fields
                # BS data is not standardized in PeriodMetrics; check raw financials
                from pipeline.db import get_connection, get_financial_data
                conn = get_connection()
                try:
                    fd = get_financial_data(conn, code)
                finally:
                    conn.close()

                if not fd:
                    return "（B/Sデータなし）"

                data = fd.get("data", {})
                bs = data.get("bs", {})
                if not bs:
                    return "（B/Sデータは現在の決算短信から取得できません）"

                unit = data.get("unit", 1_000_000)

                rows = []
                for key, label in [
                    ("total_assets", "総資産"),
                    ("equity", "純資産"),
                    ("equity_ratio", "自己資本比率"),
                ]:
                    item = bs.get(key, {})
                    current = item.get("current")
                    prior = item.get("prior")

                    if current is None:
                        continue

                    if key == "equity_ratio":
                        curr_str = f"{current}%" if current is not None else "N/A"
                        prev_str = f"{prior}%" if prior is not None else "N/A"
                        change = (
                            f"{current - prior:+.1f}pt"
                            if current is not None and prior is not None
                            else "N/A"
                        )
                    else:
                        curr_str = format_yen(current, unit)
                        prev_str = format_yen(prior, unit) if prior is not None else "N/A"
                        change = _format_pct(_pct_change(current, prior)) if prior else "N/A"

                    rows.append([label, prev_str, curr_str, change])

                if not rows:
                    return "（B/Sデータは現在の決算短信から取得できません）"

                headers = ["項目", "前期", "当期", "変化"]
                return _table(headers, rows, mode)
            except Exception:
                return "（B/Sデータ取得失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 6. PEER_TABLE
    # ------------------------------------------------------------------

    def _render_peer_tables(self, text: str, mode: str) -> str:
        pattern = r"\{\{PEER_TABLE:(\w+)\}\}"

        def _replace(m):
            code = m.group(1)
            try:
                from pipeline.db import get_connection, get_company

                conn = get_connection()
                try:
                    company = get_company(conn, code)
                    if not company or not company.get("sector"):
                        return "（セクター情報なし）"

                    sector = company["sector"]
                    # Find peers in same sector
                    peers = conn.execute(
                        """SELECT id, name FROM companies
                           WHERE sector = ? AND id != ?
                           ORDER BY id LIMIT 5""",
                        (sector, code),
                    ).fetchall()
                finally:
                    conn.close()

                if not peers:
                    return "（同セクターの比較対象なし）"

                # Include the target company first
                all_codes = [code] + [dict(p)["id"] for p in peers]
                rows = []

                for c in all_codes:
                    try:
                        fin = self.tools.get_latest_financials(c)
                        prices = self.tools.get_prices(c, 5)

                        close = prices[-1]["close"] if prices else None
                        eps = _decimal_float(fin.current_period.eps)
                        rev = _decimal_float(fin.current_period.revenue)
                        op = _decimal_float(fin.current_period.operating_profit)

                        # --- Sanity gates -------------------------------------------------
                        # The kessan_parser sometimes captures BPS/other per-share values
                        # into the EPS slot (e.g. EPS=18354 when real EPS is ¥113), or
                        # leaves operating_profit at 0 when extraction failed. Reject
                        # obviously broken values so they don't pollute the peer table.
                        #
                        # EPS sanity: Japanese large-cap EPS typically ∈ [¥-2000, ¥5000]
                        # per quarter. Values above ¥5000 are almost always BPS or
                        # net_income-in-wrong-units. Treat as missing.
                        if eps is not None and abs(eps) > 5000:
                            eps = None
                        # Operating profit = 0 with non-zero revenue almost always means
                        # parse failure (real profitable companies don't post exactly ¥0).
                        # Treat OP as missing in that case.
                        if op == 0 and rev:
                            op = None

                        per_str = "N/A"
                        if close and eps and eps > 0:
                            candidate_per = close / eps
                            # Reject PER outside plausible range for listed JP equities.
                            if 1.0 <= candidate_per <= 500.0:
                                per_str = f"{candidate_per:.1f}倍"

                        margin_str = "N/A"
                        if rev and rev != 0 and op is not None:
                            candidate_margin = op / rev * 100
                            # Reject absurd margins (parser artifacts).
                            if -50.0 <= candidate_margin <= 80.0:
                                margin_str = f"{candidate_margin:.1f}%"

                        # Skip rows where both PER and margin are unusable — a row of
                        # all "N/A" adds noise without information.
                        if c != code and per_str == "N/A" and margin_str == "N/A":
                            continue

                        price_str = f"¥{close:,.0f}" if close else "N/A"
                        name = fin.company_name

                        # Mark the target company
                        if c == code:
                            name = f"**{name}**" if mode == "markdown" else f"<b>{name}</b>"

                        rows.append([name, price_str, per_str, margin_str])
                    except Exception:
                        # Skip peers with missing data
                        continue

                if not rows:
                    return "（比較データ取得失敗）"

                headers = ["会社", "株価", "PER", "営業利益率"]
                return _table(headers, rows, mode)
            except Exception:
                return "（同業比較データ取得失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 7. RISK_MATRIX
    # ------------------------------------------------------------------

    def _render_risk_matrix(self, text: str, mode: str) -> str:
        pattern = r"\{\{RISK_MATRIX\}\}"

        def _replace(m):
            try:
                headers = ["リスク要因", "可能性", "影響度"]
                # Template rows — LLM content before/after should list the risks
                rows = []
                return _table(headers, rows, mode)
            except Exception:
                return "（リスクマトリクス生成失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 8. DISCLOSURE_TABLE
    # ------------------------------------------------------------------

    def _render_disclosure_tables(self, text: str, mode: str) -> str:
        pattern = r"\{\{DISCLOSURE_TABLE:(\w+):(\d+)\}\}"

        def _replace(m):
            code = m.group(1)
            limit = int(m.group(2))
            try:
                docs = self.tools.get_disclosures(code, limit=limit)
                if not docs:
                    return "（開示情報なし）"

                rows = []
                for d in docs:
                    date = d.get("filing_date", "")[:10] if d.get("filing_date") else ""
                    doc_type = _jp_doc_type(d.get("doc_type", ""))
                    title = d.get("title", "（タイトルなし）")
                    # Truncate long titles for compact display
                    if len(title) > 40:
                        title = title[:37] + "..."
                    rows.append([date, doc_type, title])

                headers = ["日付", "種別", "タイトル"]
                return _table(headers, rows, mode)
            except Exception:
                return "（開示情報取得失敗）"

        return re.sub(pattern, _replace, text)

    # ------------------------------------------------------------------
    # 9. NEWS_TABLE
    # ------------------------------------------------------------------

    def _render_news_tables(self, text: str, mode: str) -> str:
        pattern = r"\{\{NEWS_TABLE:(\w+):(\d+)\}\}"

        def _replace(m):
            code = m.group(1)
            limit = int(m.group(2))
            try:
                news = self.tools.get_news(code, limit=limit)
                if not news:
                    return "（ニュースなし）"

                rows = []
                for item in news:
                    pub = item.get("publishedAt", "")
                    # Shorten date for display
                    if pub and len(pub) >= 10:
                        pub = pub[:10]
                    source = item.get("source", "")
                    title = item.get("title", "")
                    # Truncate long titles for compact display
                    if len(title) > 35:
                        title = title[:32] + "..."
                    rows.append([pub, source, title])

                headers = ["日付", "出典", "タイトル"]
                return _table(headers, rows, mode)
            except Exception:
                return "（ニュース取得失敗）"

        return re.sub(pattern, _replace, text)
