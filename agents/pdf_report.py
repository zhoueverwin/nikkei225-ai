"""
Generate PDF reports matching professional Japanese equity research format.

Design reference: Sessa Partners Quick Look, 会社四季報 one-pagers.
Key principles:
  - Dense information, small fonts (7-8pt body)
  - Two-column layout on page 1 (analysis left, metrics right)
  - Compact tables with thin gray borders, no colored headers
  - Minimal color — gray rules, black text, subtle accents only
  - Charts are small and inline, not full-width
"""

import json
import re
from datetime import datetime
from pathlib import Path

from fpdf import FPDF


# ---------------------------------------------------------------------------
# Fonts (macOS Hiragino Sans)
# ---------------------------------------------------------------------------
_FONT = "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"
_FONT_BOLD = "/System/Library/Fonts/ヒラギノ角ゴシック W7.ttc"

# ---------------------------------------------------------------------------
# Colors — deliberately restrained
# ---------------------------------------------------------------------------
_BLACK = (20, 20, 20)
_DARK = (51, 51, 51)
_BODY = (60, 60, 60)
_GRAY = (120, 120, 120)
_LIGHT = (180, 180, 180)
_RULE = (200, 200, 200)
_BG_ALT = (245, 245, 245)
_WHITE = (255, 255, 255)
_ACCENT = (0, 80, 160)       # Subtle blue for brand/links
_GREEN = (0, 128, 0)
_RED = (200, 0, 0)


def _strip_md(text: str) -> str:
    return text.replace("**", "").replace("__", "").replace("*", "")


def _fmt_yen(val) -> str:
    try:
        v = float(val)
        if v == 0:
            return "0"
        if abs(v) >= 1_000_000:
            return f"{v / 1_000_000:,.2f}兆"
        if abs(v) >= 10_000:
            return f"{v / 10_000:,.0f}億"
        if abs(v) >= 100:
            return f"{v:,.0f}百万"
        return f"{v:,.1f}"
    except (ValueError, TypeError):
        return str(val)


def _fmt_pct(val) -> str:
    try:
        v = float(val)
        sign = "+" if v > 0 else ""
        return f"{sign}{v:.1f}%"
    except (ValueError, TypeError):
        return str(val)


def _parse_md_table(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    headers, rows = [], []
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if i == 0:
            headers = cells
        elif re.match(r"^[\s\-:|]+$", line.strip().strip("|")):
            continue
        else:
            rows.append(cells)
    return headers, rows


# =========================================================================
# NikkeiPDF — professional Japanese equity research style
# =========================================================================

class NikkeiPDF(FPDF):

    def __init__(self):
        super().__init__("P", "mm", "A4")
        self.set_auto_page_break(auto=True, margin=15)
        self.add_font("jp", "", _FONT, uni=True)
        self.add_font("jp", "B", _FONT_BOLD, uni=True)
        self.alias_nb_pages()
        self._col_x = 10  # current column x
        self._col_w = 190  # current column width

    # --- Header / Footer ---

    def header(self):
        if self.page_no() == 1:
            return  # page 1 has custom header
        self.set_font("jp", "", 6)
        self.set_text_color(*_GRAY)
        self.set_y(5)
        self.cell(95, 4, "Nikkei225 AI", 0, 0, "L")
        self.cell(95, 4, datetime.now().strftime("%Y.%m.%d"), 0, 1, "R")
        self.set_draw_color(*_RULE)
        self.line(10, 10, 200, 10)
        self.set_y(12)

    def footer(self):
        self.set_y(-10)
        self.set_font("jp", "", 5.5)
        self.set_text_color(*_LIGHT)
        self.cell(95, 4, "Nikkei225 AI Research", 0, 0, "L")
        self.cell(95, 4, str(self.page_no()), 0, 0, "R")

    # --- Primitives ---

    def _hrule(self, weight: float = 0.3):
        self.set_draw_color(*_RULE)
        self.set_line_width(weight)
        self.line(self._col_x, self.get_y(), self._col_x + self._col_w, self.get_y())
        self.ln(1.5)

    def _bold_hrule(self):
        self.set_draw_color(*_BLACK)
        self.set_line_width(0.6)
        self.line(self._col_x, self.get_y(), self._col_x + self._col_w, self.get_y())
        self.ln(2)

    def _heading(self, text: str, size: float = 9):
        self.ln(3)
        self.set_x(self._col_x)
        self.set_font("jp", "B", size)
        self.set_text_color(*_BLACK)
        self.cell(self._col_w, size * 0.5, text, 0, 1)
        self.ln(1)

    def _subheading(self, text: str):
        self.ln(1.5)
        self.set_x(self._col_x)
        self.set_font("jp", "B", 7.5)
        self.set_text_color(*_DARK)
        self.cell(self._col_w, 4, text, 0, 1)
        self.ln(0.5)

    def _text(self, text: str, size: float = 7.5):
        self.set_font("jp", "", size)
        self.set_text_color(*_BODY)
        self.set_x(self._col_x)
        self.multi_cell(self._col_w, size * 0.55, _strip_md(text))
        self.ln(0.5)

    def _small(self, text: str, size: float = 6):
        self.set_font("jp", "", size)
        self.set_text_color(*_GRAY)
        self.set_x(self._col_x)
        self.multi_cell(self._col_w, size * 0.55, _strip_md(text))

    def mini_chart(self, prices: list[float], w: float = None, h: float = 18):
        """Draw a mini line chart from close prices."""
        if not prices or len(prices) < 2:
            return
        w = w or self._col_w
        x0 = self._col_x
        y0 = self.get_y()

        hi = max(prices)
        lo = min(prices)
        rng = hi - lo or 1
        n = len(prices)

        # Draw light grid
        self.set_draw_color(*_RULE)
        self.set_line_width(0.1)
        self.line(x0, y0, x0 + w, y0)
        self.line(x0, y0 + h, x0 + w, y0 + h)

        # Draw price line
        self.set_draw_color(*_ACCENT)
        self.set_line_width(0.4)
        for i in range(n - 1):
            px1 = x0 + (i / (n - 1)) * w
            py1 = y0 + h - ((prices[i] - lo) / rng) * (h - 2) - 1
            px2 = x0 + ((i + 1) / (n - 1)) * w
            py2 = y0 + h - ((prices[i + 1] - lo) / rng) * (h - 2) - 1
            self.line(px1, py1, px2, py2)

        # Labels
        self.set_font("jp", "", 5.5)
        self.set_text_color(*_GRAY)
        self.set_xy(x0, y0 + h + 0.5)
        self.cell(w / 3, 3, f"安値 ¥{lo:,.0f}", 0, 0, "L")
        self.cell(w / 3, 3, f"終値 ¥{prices[-1]:,.0f}", 0, 0, "C")
        self.cell(w / 3, 3, f"高値 ¥{hi:,.0f}", 0, 0, "R")
        self.set_y(y0 + h + 5)

    def _label_value(self, label: str, value: str, bold_value: bool = False):
        """Single line: label left-aligned, value right-aligned."""
        self.set_font("jp", "", 7)
        self.set_text_color(*_GRAY)
        self.set_x(self._col_x)
        self.cell(self._col_w * 0.55, 4.5, label, 0, 0, "L")
        self.set_font("jp", "B" if bold_value else "", 7)
        self.set_text_color(*_BLACK)
        self.cell(self._col_w * 0.45, 4.5, value, 0, 1, "R")

    # --- Compact table (Sessa-style) ---

    def compact_table(self, headers: list[str], rows: list[list[str]],
                      col_widths: list[float] | None = None,
                      bold_col0: bool = True):
        """Compact table with thin gray borders, small font.

        Style: thin top/bottom borders, no vertical lines, no background fills.
        Matches Sessa Partners / 四季報 style.
        """
        if not headers or not rows:
            return

        n = len(headers)
        if col_widths:
            ws = col_widths
        else:
            # Auto-size based on content width
            self.set_font("jp", "", 6.5)
            col_max = []
            for i in range(n):
                max_w = self.get_string_width(headers[i]) + 3
                for row in rows:
                    if i < len(row):
                        cw = self.get_string_width(_strip_md(row[i])) + 3
                        max_w = max(max_w, cw)
                col_max.append(max_w)

            total = sum(col_max)
            if total > self._col_w:
                # Scale down proportionally, but keep min 12mm
                scale = self._col_w / total
                ws = [max(12, w * scale) for w in col_max]
                # Re-normalize to exact col_w
                excess = sum(ws) - self._col_w
                if excess > 0:
                    # Shrink the widest column
                    widest = ws.index(max(ws))
                    ws[widest] -= excess
            else:
                # Distribute remaining space to first column
                ws = col_max
                remaining = self._col_w - total
                ws[0] += remaining

        # Page break check
        est_h = 4 + len(rows) * 4.2
        if self.get_y() + est_h > self.h - self.b_margin:
            self.add_page()

        x0 = self._col_x
        y0 = self.get_y()

        # Header row — bold, with top+bottom rule
        self.set_draw_color(*_DARK)
        self.set_line_width(0.4)
        self.line(x0, y0, x0 + self._col_w, y0)

        self.set_font("jp", "B", 6.5)
        self.set_text_color(*_DARK)
        x = x0
        for i, h in enumerate(headers):
            align = "L" if i == 0 else "R"
            self.set_xy(x, y0 + 0.5)
            self.cell(ws[i], 4, _strip_md(h), 0, 0, align)
            x += ws[i]
        self.set_y(y0 + 4.5)

        self.set_draw_color(*_DARK)
        self.set_line_width(0.2)
        self.line(x0, self.get_y(), x0 + self._col_w, self.get_y())

        # Data rows
        self.set_font("jp", "", 6.5)
        for row_data in rows:
            y_row = self.get_y() + 0.5
            if y_row + 4.5 > self.h - self.b_margin:
                self.add_page()
                y_row = self.get_y() + 0.5

            x = x0
            for i, cell_val in enumerate(row_data):
                align = "L" if i == 0 else "R"
                self.set_xy(x, y_row)
                clean = _strip_md(cell_val)
                # Color negative values red
                if clean.startswith("-") or clean.startswith("▲"):
                    self.set_text_color(*_RED)
                elif clean.startswith("+"):
                    self.set_text_color(*_GREEN)
                else:
                    self.set_text_color(*_BODY)
                if i == 0 and bold_col0:
                    self.set_font("jp", "B", 6.5)
                else:
                    self.set_font("jp", "", 6.5)
                self.cell(ws[i], 4, clean, 0, 0, align)
                x += ws[i]
            self.set_y(y_row + 4)
            # Thin row separator
            self.set_draw_color(*_RULE)
            self.set_line_width(0.1)
            self.line(x0, self.get_y(), x0 + self._col_w, self.get_y())

        # Bottom rule
        self.set_draw_color(*_DARK)
        self.set_line_width(0.3)
        self.line(x0, self.get_y(), x0 + self._col_w, self.get_y())
        self.ln(2)

    # --- Markdown content renderer ---

    def render_md(self, text: str):
        """Render mixed prose + markdown tables."""
        lines = text.split("\n")
        buf: list[str] = []
        tbl: list[str] = []
        in_tbl = False

        def flush_buf():
            if buf:
                t = "\n".join(buf).strip()
                if t:
                    self._text(t)
                buf.clear()

        def flush_tbl():
            if tbl:
                h, r = _parse_md_table(tbl)
                if h and r:
                    self.compact_table(h, r)
                tbl.clear()

        for line in lines:
            s = line.strip()
            is_tbl = s.startswith("|") and s.endswith("|")

            if is_tbl:
                if not in_tbl:
                    flush_buf()
                    in_tbl = True
                tbl.append(s)
            elif s.startswith("## "):
                if in_tbl:
                    flush_tbl(); in_tbl = False
                flush_buf()
                self._heading(s[3:].strip(), 9)
            elif s.startswith("### "):
                if in_tbl:
                    flush_tbl(); in_tbl = False
                flush_buf()
                self._subheading(s[4:].strip())
            else:
                if in_tbl:
                    flush_tbl(); in_tbl = False
                buf.append(line)

        if in_tbl:
            flush_tbl()
        flush_buf()

    # --- Disclaimer ---

    def disclaimer(self):
        self.ln(4)
        self._hrule(0.3)
        self._small(
            "本レポートは公開情報の機械的な整理・分析であり、投資助言ではありません。"
            " Nikkei225 AI FinAgent Pipeline により自動生成。", 5.5
        )


# =========================================================================
# Rapid Rating PDF — Sessa Quick Look style
# =========================================================================

def generate_rapid_rating_pdf(data: dict, output_path: str):
    pdf = NikkeiPDF()
    pdf.add_page()

    # ---- PAGE 1 HEADER ----
    pdf.set_font("jp", "", 7)
    pdf.set_text_color(*_GRAY)
    pdf.cell(95, 4, "Rapid Rating", 0, 0, "L")
    pdf.set_font("jp", "", 7)
    pdf.set_text_color(*_ACCENT)
    pdf.cell(95, 4, "Nikkei225 AI Research", 0, 1, "R")
    pdf.set_text_color(*_GRAY)
    pdf.set_font("jp", "", 6)
    pdf.cell(190, 3, data.get("generated_at", ""), 0, 1, "L")
    pdf.ln(2)

    # ---- COMPANY + CODE ----
    pdf.set_font("jp", "B", 16)
    pdf.set_text_color(*_BLACK)
    pdf.cell(0, 8, f'{data["company_name"]}｜{data["company_ticker"]}', 0, 1)
    pdf.set_draw_color(*_BLACK)
    pdf.set_line_width(0.6)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(2)

    # ---- FISCAL PERIOD + RATING on same line ----
    rating = data["rating"]
    conf = data["confidence"]
    pdf.set_font("jp", "", 8)
    pdf.set_text_color(*_DARK)
    pdf.cell(80, 5, data["fiscal_period"], 0, 0, "L")
    clr = _GREEN if rating == "POSITIVE" else _RED
    pdf.set_font("jp", "B", 10)
    pdf.set_text_color(*clr)
    pdf.cell(50, 5, rating, 0, 0, "R")
    pdf.set_font("jp", "", 7)
    pdf.set_text_color(*_GRAY)
    pdf.cell(60, 5, f"確信度 {conf:.0%}", 0, 1, "R")
    pdf.ln(2)

    # ======== TWO-COLUMN LAYOUT ========
    col_left_w = 120
    col_right_w = 65
    col_right_x = 135
    y_twocol_start = pdf.get_y()

    # ---- LEFT COLUMN: Analysis prose ----
    pdf._col_x = 10
    pdf._col_w = col_left_w

    # Rating explanation
    pdf._heading("サマリー", 8)
    pdf._text(data["rating_explanation"], 7.5)

    # Flags as inline text
    if data.get("flags"):
        flags_str = "  ".join(f"■ {f}" for f in data["flags"])
        pdf.set_font("jp", "B", 6.5)
        pdf.set_text_color(*_ACCENT)
        pdf.set_x(10)
        pdf.cell(col_left_w, 4, flags_str, 0, 1)
        pdf.ln(1)

    # Factors — compact bullet list, not cards
    if data.get("positive_factors"):
        pdf._subheading("ポジティブ要因")
        for f in data["positive_factors"]:
            pdf.set_font("jp", "", 7)
            pdf.set_text_color(*_BODY)
            pdf.set_x(12)
            weight_str = f"({f['weight']:.0%})" if f.get("weight") else ""
            pdf.multi_cell(col_left_w - 4, 3.8,
                           f"■ {_strip_md(f['factor'])} {weight_str}")
            if f.get("evidence"):
                pdf.set_font("jp", "", 6)
                pdf.set_text_color(*_GRAY)
                pdf.set_x(14)
                pdf.multi_cell(col_left_w - 8, 3.2, _strip_md(f["evidence"]))
            pdf.ln(0.5)

    if data.get("negative_factors"):
        pdf._subheading("ネガティブ要因")
        for f in data["negative_factors"]:
            pdf.set_font("jp", "", 7)
            pdf.set_text_color(*_BODY)
            pdf.set_x(12)
            weight_str = f"({f['weight']:.0%})" if f.get("weight") else ""
            pdf.multi_cell(col_left_w - 4, 3.8,
                           f"▲ {_strip_md(f['factor'])} {weight_str}")
            if f.get("evidence"):
                pdf.set_font("jp", "", 6)
                pdf.set_text_color(*_GRAY)
                pdf.set_x(14)
                pdf.multi_cell(col_left_w - 8, 3.2, _strip_md(f["evidence"]))
            pdf.ln(0.5)

    y_left_end = pdf.get_y()

    # ---- RIGHT COLUMN: Metrics sidebar ----
    pdf.set_xy(col_right_x, y_twocol_start)
    pdf._col_x = col_right_x
    pdf._col_w = col_right_w

    # Key financials
    pdf._heading("主要指標", 7.5)
    for k, m in data.get("metrics", {}).items():
        v = m["value"]
        u = m["unit"]
        if u == "percent":
            disp = _fmt_pct(v)
        else:
            disp = f"{v:,.1f}"
        pdf._label_value(m["name"], disp)

    pdf.ln(2)

    # Raw financials
    rf = data.get("raw_financial", {})
    if rf:
        pdf._heading("決算数値", 7.5)
        pdf._label_value("売上高", _fmt_yen(rf.get("revenue", 0)), bold_value=True)
        pdf._label_value("営業利益", _fmt_yen(rf.get("operating_profit", 0)))
        pdf._label_value("純利益", _fmt_yen(rf.get("net_income", 0)), bold_value=True)
        pdf._label_value("EPS", f"¥{float(rf.get('eps', 0)):,.1f}")
        pdf.ln(1)

    # Stock summary
    if data.get("stock_summary"):
        pdf._heading("株価", 7.5)
        pdf._small(_strip_md(data["stock_summary"]), 6.5)

    y_right_end = pdf.get_y()

    # ---- Vertical divider between columns ----
    y_div_end = max(y_left_end, y_right_end)
    pdf.set_draw_color(*_RULE)
    pdf.set_line_width(0.2)
    pdf.line(col_right_x - 3, y_twocol_start, col_right_x - 3, y_div_end)

    # ---- Move below both columns ----
    pdf.set_y(y_div_end + 3)
    pdf._col_x = 10
    pdf._col_w = 190

    # ======== P&L TABLE (full width) ========
    if data.get("pl_table"):
        pdf._bold_hrule()
        pdf._heading("損益計算書（期間比較）", 8)
        pdf.render_md(data["pl_table"])

    # ======== DETAIL SECTIONS ========
    if data.get("sections"):
        pdf._bold_hrule()
        for s in data["sections"]:
            pdf._heading(s["title"], 8)
            pdf._text(s["content"], 7)

    # ======== DISCLOSURES + NEWS (side by side or stacked compact) ========
    if data.get("disclosure_table") or data.get("news_table"):
        pdf._bold_hrule()
        if data.get("disclosure_table"):
            pdf._heading("最近のIR開示", 7.5)
            pdf.render_md(data["disclosure_table"])
        if data.get("news_table"):
            pdf._heading("最近のニュース", 7.5)
            pdf.render_md(data["news_table"])

    # ---- Disclaimer ----
    pdf.disclaimer()

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    pdf.output(output_path)
    print(f"PDF saved: {output_path}")


# =========================================================================
# Deep Research PDF
# =========================================================================

def generate_deep_research_pdf(data: dict, output_path: str):
    # Auto-generate missing renderer data if a company code is available
    code = None
    for s in data.get("sections", []):
        # Try to extract code from rendered_text markers or query
        pass
    query = data.get("query", "")
    # Infer code from rendered_text or sections
    import re as _re
    code_match = _re.search(r"(\d{4})", data.get("stock_summary", "") + data.get("rendered_text", "")[:200])
    if code_match:
        code = code_match.group(1)

    if code and not data.get("key_metrics_table"):
        try:
            from agents.report.renderer import ReportRenderer
            r = ReportRenderer()
            data["key_metrics_table"] = r.render("{{KEY_METRICS}}", code, "markdown")
            if not data.get("stock_summary"):
                data["stock_summary"] = r.render(f"{{{{STOCK_CHART:{code}:6M}}}}", code, "markdown")
            if not data.get("pl_table"):
                data["pl_table"] = r.render(f"{{{{PL_TABLE:{code}:4}}}}", code, "markdown")
        except Exception:
            pass

    pdf = NikkeiPDF()
    pdf.add_page()

    # ---- PAGE 1 HEADER ----
    pdf.set_font("jp", "", 7)
    pdf.set_text_color(*_GRAY)
    pdf.cell(95, 4, "Deep Research", 0, 0, "L")
    pdf.set_font("jp", "", 7)
    pdf.set_text_color(*_ACCENT)
    pdf.cell(95, 4, "Nikkei225 AI Research", 0, 1, "R")
    pdf.set_text_color(*_GRAY)
    pdf.set_font("jp", "", 6)
    pdf.cell(190, 3, data.get("generated_at", ""), 0, 1, "L")
    pdf.ln(3)

    # ---- TITLE ----
    pdf.set_font("jp", "B", 14)
    pdf.set_text_color(*_BLACK)
    pdf.multi_cell(0, 7, data.get("title", ""), 0)
    pdf.set_draw_color(*_BLACK)
    pdf.set_line_width(0.6)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(3)

    # ---- EXECUTIVE SUMMARY ----
    pdf._heading("サマリー", 9)
    exec_text = _strip_md(data.get("executive_summary", ""))

    # Split out bull/bear/risk sections if embedded in exec summary
    main_summary = exec_text
    bull_text = ""
    bear_text = ""
    risk_text = ""

    for marker, attr in [("【ポジティブシナリオ】", "bull"),
                         ("【ネガティブシナリオ】", "bear"),
                         ("【主要リスク要因】", "risk")]:
        if marker in main_summary:
            parts = main_summary.split(marker, 1)
            main_summary = parts[0].strip()
            remainder = parts[1]
            # Find next marker
            next_cut = len(remainder)
            for m2 in ["【ポジティブシナリオ】", "【ネガティブシナリオ】", "【主要リスク要因】", "\n---\n"]:
                idx = remainder.find(m2)
                if idx != -1 and idx < next_cut:
                    next_cut = idx
            val = remainder[:next_cut].strip()
            if attr == "bull":
                bull_text = val
            elif attr == "bear":
                bear_text = val
            else:
                risk_text = val
            main_summary = main_summary + remainder[next_cut:]

    # Strip raw markers from main_summary
    import re as _re
    main_summary = _re.sub(r"\{\{[A-Z_:0-9]+\}\}", "", main_summary).strip()

    # Clean up trailing disclaimer from main
    for sep in ["\n---\n", "本レポートは公開情報"]:
        if sep in main_summary:
            main_summary = main_summary.split(sep)[0].strip()

    # ---- TWO-COLUMN: summary left, key metrics right ----
    km_rendered = data.get("key_metrics_table", "")
    stock_text = _strip_md(data.get("stock_summary", ""))
    pl_table = data.get("pl_table", "")

    if km_rendered or stock_text:
        y_twocol = pdf.get_y()
        left_w = 120
        right_x = 135
        right_w = 65

        # Left: summary text
        pdf._col_x = 10
        pdf._col_w = left_w
        pdf._text(main_summary, 7.5)
        y_left = pdf.get_y()

        # Right: key metrics + stock
        pdf.set_xy(right_x, y_twocol)
        pdf._col_x = right_x
        pdf._col_w = right_w

        if km_rendered:
            pdf._subheading("主要指標")
            pdf.render_md(km_rendered)

        # Stock chart — draw actual chart if price data available
        try:
            from agents.data_layer.tools import Tools
            _tools = Tools()
            _prices = _tools.get_prices(code or "9984", 132)
            closes = [p["close"] for p in _prices if p.get("close")]
            if closes:
                pdf.ln(1)
                pdf._subheading("株価チャート（6ヶ月）")
                pdf.mini_chart(closes, w=right_w)
        except Exception:
            if stock_text:
                pdf.ln(1)
                pdf._subheading("株価動向")
                pdf._text(stock_text, 6.5)

        y_right = pdf.get_y()

        # Vertical divider
        y_div = max(y_left, y_right)
        pdf.set_draw_color(*_RULE)
        pdf.set_line_width(0.15)
        pdf.line(right_x - 3, y_twocol, right_x - 3, y_div)

        pdf.set_y(y_div + 2)
        pdf._col_x = 10
        pdf._col_w = 190
    else:
        pdf._text(main_summary, 7.5)
        pdf.ln(1)

    # ---- P&L TABLE (full width) ----
    if pl_table:
        pdf._bold_hrule()
        pdf._heading("損益計算書（期間比較）", 8)
        pdf.render_md(pl_table)

    # ---- BULL / BEAR — compact two-column ----
    if bull_text or bear_text or data.get("bull_factors") or data.get("bear_factors"):
        bull = bull_text or data.get("bull_factors", "")
        bear = bear_text or data.get("bear_factors", "")

        if bull or bear:
            pdf._bold_hrule()
            y_start = pdf.get_y()
            half_w = 92

            # Bull (left)
            if bull:
                pdf.set_xy(10, y_start)
                pdf.set_font("jp", "B", 7)
                pdf.set_text_color(*_GREEN)
                pdf.cell(half_w, 4, "ポジティブシナリオ", 0, 1)
                pdf.set_x(10)
                pdf.set_font("jp", "", 6.5)
                pdf.set_text_color(*_BODY)
                pdf.multi_cell(half_w, 3.5, _strip_md(bull))
            y_left = pdf.get_y()

            # Bear (right)
            if bear:
                pdf.set_xy(108, y_start)
                pdf.set_font("jp", "B", 7)
                pdf.set_text_color(*_RED)
                pdf.cell(half_w, 4, "ネガティブシナリオ", 0, 1)
                pdf.set_xy(108, y_start + 4)
                pdf.set_font("jp", "", 6.5)
                pdf.set_text_color(*_BODY)
                pdf.multi_cell(half_w, 3.5, _strip_md(bear))
            y_right = pdf.get_y()

            # Divider
            pdf.set_draw_color(*_RULE)
            pdf.set_line_width(0.15)
            pdf.line(105, y_start, 105, max(y_left, y_right))

            pdf.set_y(max(y_left, y_right) + 2)

    # ---- RISK FACTORS ----
    if risk_text:
        pdf._heading("主要リスク要因", 8)
        pdf._text(risk_text, 7)

    # ---- MAIN CONTENT ----
    if data.get("rendered_text"):
        pdf._bold_hrule()
        # Strip any remaining raw markers before rendering
        clean_rendered = re.sub(r"\{\{[A-Z_:0-9]+\}\}", "", data["rendered_text"])
        pdf.render_md(clean_rendered)
    else:
        for s in data.get("sections", []):
            pdf._heading(s["title"], 9)
            pdf.render_md(s["content"])

    # ---- Disclaimer ----
    pdf.disclaimer()

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    pdf.output(output_path)
    print(f"PDF saved: {output_path}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("Usage: python pdf_report.py <rapid|deep> <json_file> [output.pdf]")
        sys.exit(1)
    with open(sys.argv[2]) as f:
        data = json.load(f)
    out = sys.argv[3] if len(sys.argv) > 3 else f"reports/{sys.argv[1]}_report.pdf"
    if sys.argv[1] == "rapid":
        generate_rapid_rating_pdf(data, out)
    elif sys.argv[1] == "deep":
        generate_deep_research_pdf(data, out)
