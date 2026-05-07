"""
Deterministic regex parser for 決算短信 page 1-2.

決算短信 follows a standardized TSE format. Page 1 contains:
- P&L summary (revenue, profit, EPS) with current + prior period
- Balance sheet summary (assets, equity, ratio, BPS)
- Cash flow summary
- Dividends
- Full-year forecasts (会社予想)

This parser extracts numbers without AI — deterministic, free, no hallucination risk.
"""

import re
import unicodedata
from pathlib import Path

from pipeline.models import (
    FinancialData, PLData, BSData, CFData, PerShareData,
    ForecastData, PeriodPair,
)
from pipeline.pdf_extract import extract_text


# ---------------------------------------------------------------------------
# Text normalization
# ---------------------------------------------------------------------------

def normalize(text: str) -> str:
    """Normalize full-width chars to half-width, standardize whitespace."""
    # Full-width digits/letters/symbols → half-width
    text = unicodedata.normalize("NFKC", text)
    # Replace △▲ with minus
    text = text.replace("△", "-").replace("▲", "-")
    # Normalize dashes
    text = text.replace("－", "-").replace("―", "-").replace("–", "-")
    # Clean whitespace
    text = re.sub(r"[ \t]+", " ", text)
    return text


def parse_number(s: str) -> float | None:
    """Parse a Japanese financial number string to float."""
    if not s or s.strip() in ("-", "－", "―", ""):
        return None
    s = s.strip().replace(",", "").replace("，", "")
    # Full-width → already normalized, but just in case
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("△", "-").replace("▲", "-")
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Accounting standard detection
# ---------------------------------------------------------------------------

def detect_accounting_standard(text: str) -> str:
    """Detect from title: 〔IFRS〕, 〔日本基準〕, 〔米国基準〕"""
    text_norm = normalize(text[:500])
    if "IFRS" in text_norm or "ifrs" in text_norm.lower():
        return "IFRS"
    if "米国基準" in text_norm or "US" in text_norm:
        return "US-GAAP"
    return "JP-GAAP"


# ---------------------------------------------------------------------------
# Unit detection
# ---------------------------------------------------------------------------

def detect_unit(text: str) -> int:
    """Detect if numbers are in 百万円 or 千円."""
    text_norm = normalize(text[:600])
    if "百万円未満" in text_norm or "百万円" in text_norm:
        return 1_000_000
    if "千円未満" in text_norm or "千円" in text_norm:
        return 1_000
    return 1_000_000  # default


# ---------------------------------------------------------------------------
# Fiscal period detection
# ---------------------------------------------------------------------------

def detect_fiscal_info(text: str) -> tuple[str, str]:
    """Extract fiscal year and period from title."""
    text_norm = normalize(text[:300])
    # Fiscal year: "2026年3月期" or "2026年3月期"
    fy_match = re.search(r"(\d{4})年(\d{1,2})月期", text_norm)
    fiscal_year = fy_match.group(0) if fy_match else ""

    # Period detection
    if "通期" in text_norm or "決算短信" in text_norm and "四半期" not in text_norm and "中間" not in text_norm:
        # Check more carefully — full year
        if "第1四半期" in text_norm or "第1四半期" in text_norm:
            period = "Q1"
        elif "第3四半期" in text_norm or "第3四半期" in text_norm:
            period = "Q3"
        elif "第2四半期" in text_norm or "中間" in text_norm:
            period = "Q2"
        else:
            period = "full_year"
    elif "第1四半期" in text_norm:
        period = "Q1"
    elif ("第2四半期" in text_norm or "中間" in text_norm):
        period = "Q2"
    elif "第3四半期" in text_norm:
        period = "Q3"
    else:
        period = "full_year"

    return fiscal_year, period


# ---------------------------------------------------------------------------
# Number sequence extractor
# ---------------------------------------------------------------------------

def extract_number_sequence(lines: list[str], start_idx: int,
                            count: int) -> list[float | None]:
    """Extract `count` consecutive numbers starting from line index."""
    numbers = []
    idx = start_idx
    while len(numbers) < count and idx < len(lines):
        val = parse_number(lines[idx].strip())
        if val is not None or lines[idx].strip() in ("-", "－", "―", ""):
            numbers.append(val)
        idx += 1
    return numbers


def find_line_index(lines: list[str], pattern: str, start: int = 0) -> int:
    """Find line index containing pattern (normalized). Returns -1 if not found."""
    pat_norm = normalize(pattern)
    for i in range(start, len(lines)):
        if pat_norm in normalize(lines[i]):
            return i
    return -1


# ---------------------------------------------------------------------------
# P&L extraction
# ---------------------------------------------------------------------------

def parse_pl(lines: list[str], standard: str) -> PLData:
    """
    Extract P&L from the standardized table.

    IFRS format: 売上高/収益, 税引前利益, 中間利益, 親会社帰属中間利益, 包括利益
    JP-GAAP: 売上高, 営業利益, 経常利益, 四半期純利益
    """
    pl = PLData()

    # Find the P&L section — look for the current period line with numbers
    # The pattern is: period label line, then numbers for current, then prior
    # Current period numbers come first (5 values for IFRS, 4 for JP-GAAP)

    # Find "連結経営成績" section
    section_idx = find_line_index(lines, "連結経営成績")
    if section_idx == -1:
        section_idx = 0

    # Find current period data line (e.g., "2026年3月期中間期")
    current_period_idx = -1
    for i in range(section_idx, min(section_idx + 50, len(lines))):
        line_norm = normalize(lines[i])
        if re.match(r"\d{4}年\d{1,2}月期(中間期|第[1-3]四半期)", line_norm):
            current_period_idx = i
            break
        if re.match(r"\d{4}年\d{1,2}月期$", line_norm) and i > section_idx + 5:
            current_period_idx = i
            break

    if current_period_idx == -1:
        return pl

    # IFRS: 5 values (revenue, pretax, interim_profit, parent_profit, comprehensive)
    # Each value followed by a YoY% on the next line
    # Pattern: value, pct, value, pct, value, pct, ...
    numbers = []
    idx = current_period_idx + 1
    while len(numbers) < 20 and idx < min(current_period_idx + 30, len(lines)):
        val = parse_number(lines[idx].strip())
        if val is not None:
            numbers.append(val)
        elif lines[idx].strip() in ("-", "－", "―", ""):
            numbers.append(None)
        idx += 1

    # Find prior period numbers
    prior_idx = -1
    for i in range(current_period_idx + 5, min(current_period_idx + 30, len(lines))):
        line_norm = normalize(lines[i])
        if re.match(r"\d{4}年\d{1,2}月期(中間期|第[1-3]四半期)?$", line_norm):
            prior_idx = i
            break

    prior_numbers = []
    if prior_idx != -1:
        pidx = prior_idx + 1
        while len(prior_numbers) < 20 and pidx < min(prior_idx + 30, len(lines)):
            val = parse_number(lines[pidx].strip())
            if val is not None:
                prior_numbers.append(val)
            elif lines[pidx].strip() in ("-", "－", "―", ""):
                prior_numbers.append(None)
            pidx += 1

    if standard == "IFRS":
        # numbers pattern: revenue, yoy%, pretax, yoy%, interim, yoy%, parent, yoy%, comprehensive, yoy%
        if len(numbers) >= 10:
            pl.revenue = PeriodPair(
                current=numbers[0], yoy_pct=numbers[1],
                prior=prior_numbers[0] if len(prior_numbers) > 0 else None,
            )
            pl.pretax_profit = PeriodPair(
                current=numbers[2], yoy_pct=numbers[3],
                prior=prior_numbers[2] if len(prior_numbers) > 2 else None,
            )
            pl.net_income = PeriodPair(
                current=numbers[6], yoy_pct=numbers[7],
                prior=prior_numbers[6] if len(prior_numbers) > 6 else None,
            )
            pl.comprehensive_income = PeriodPair(
                current=numbers[8], yoy_pct=numbers[9],
                prior=prior_numbers[8] if len(prior_numbers) > 8 else None,
            )
    else:
        # JP-GAAP: revenue, yoy%, operating, yoy%, ordinary, yoy%, net_income, yoy%
        if len(numbers) >= 8:
            pl.revenue = PeriodPair(
                current=numbers[0], yoy_pct=numbers[1],
                prior=prior_numbers[0] if len(prior_numbers) > 0 else None,
            )
            pl.operating_profit = PeriodPair(
                current=numbers[2], yoy_pct=numbers[3],
                prior=prior_numbers[2] if len(prior_numbers) > 2 else None,
            )
            pl.ordinary_profit = PeriodPair(
                current=numbers[4], yoy_pct=numbers[5],
                prior=prior_numbers[4] if len(prior_numbers) > 4 else None,
            )
            pl.net_income = PeriodPair(
                current=numbers[6], yoy_pct=numbers[7],
                prior=prior_numbers[6] if len(prior_numbers) > 6 else None,
            )

    return pl


# ---------------------------------------------------------------------------
# EPS extraction
# ---------------------------------------------------------------------------

def parse_eps(lines: list[str]) -> PerShareData:
    """Extract EPS and diluted EPS."""
    ps = PerShareData()

    eps_idx = find_line_index(lines, "1株当たり")
    if eps_idx == -1:
        return ps

    # Find all period lines in the EPS section
    period_data = []  # [(line_idx, [numbers...])]
    for i in range(eps_idx, min(eps_idx + 25, len(lines))):
        line_stripped = lines[i].strip()
        if re.match(r"\d{4}年\d{1,2}月期", line_stripped):
            nums = []
            for j in range(i + 1, min(i + 5, len(lines))):
                val = parse_number(lines[j].strip())
                if val is not None:
                    nums.append(val)
                next_stripped = lines[j].strip() if j < len(lines) else ""
                if re.match(r"\d{4}年\d{1,2}月期", next_stripped):
                    break
            period_data.append((i, nums))

    # First period = current, second = prior
    if len(period_data) >= 1 and len(period_data[0][1]) >= 2:
        ps.eps = PeriodPair(current=period_data[0][1][0])
        ps.diluted_eps = PeriodPair(current=period_data[0][1][1])

    if len(period_data) >= 2 and len(period_data[1][1]) >= 2:
        ps.eps.prior = period_data[1][1][0]
        ps.diluted_eps.prior = period_data[1][1][1]

    return ps


# ---------------------------------------------------------------------------
# Balance sheet extraction
# ---------------------------------------------------------------------------

def parse_balance_sheet(lines: list[str]) -> BSData:
    """Extract balance sheet summary."""
    bs = BSData()

    # Find BS section — prefer "資産合計" on page 1 (always present),
    # fall back to "連結財政状態" section header
    bs_idx = find_line_index(lines, "資産合計")
    if bs_idx == -1:
        bs_idx = find_line_index(lines, "連結財政状態")
    if bs_idx == -1:
        return bs

    # Collect all period lines + their numbers in the BS region
    periods = []  # [(line_idx, [numbers...])]
    for i in range(bs_idx, min(bs_idx + 30, len(lines))):
        line_stripped = lines[i].strip()
        if re.match(r"\d{4}年\d{1,2}月期(中間期)?$", line_stripped):
            numbers = []
            for j in range(i + 1, min(i + 10, len(lines))):
                next_stripped = lines[j].strip()
                # Stop at next period line or non-numeric section
                if re.match(r"\d{4}年\d{1,2}月期", next_stripped):
                    break
                if "配当" in next_stripped or "予想" in next_stripped:
                    break
                val = parse_number(next_stripped)
                if val is not None:
                    numbers.append(val)
                if len(numbers) >= 4:
                    break
            periods.append((i, numbers))

    if len(periods) >= 1 and len(periods[0][1]) >= 3:
        nums = periods[0][1]
        bs.total_assets = PeriodPair(current=nums[0])
        if len(nums) >= 4:
            # 4 values: total_assets, net_assets (capital), equity (parent), ratio
            bs.net_assets = PeriodPair(current=nums[1])
            bs.equity = PeriodPair(current=nums[2])
            bs.equity_ratio = PeriodPair(current=nums[3])
        elif len(nums) == 3:
            # 3 values: total_assets, equity, ratio (some formats skip net_assets)
            bs.equity = PeriodPair(current=nums[1])
            bs.equity_ratio = PeriodPair(current=nums[2])

    if len(periods) >= 2 and len(periods[1][1]) >= 3:
        pnums = periods[1][1]
        bs.total_assets.prior = pnums[0]
        if len(pnums) >= 4:
            if bs.net_assets.current is not None:
                bs.net_assets.prior = pnums[1]
            bs.equity.prior = pnums[2]
            bs.equity_ratio.prior = pnums[3]
        elif len(pnums) == 3:
            bs.equity.prior = pnums[1]
            bs.equity_ratio.prior = pnums[2]

    return bs


# ---------------------------------------------------------------------------
# Dividends extraction
# ---------------------------------------------------------------------------

def parse_dividends(lines: list[str]) -> tuple[float | None, float | None, float | None, float | None]:
    """Extract dividend info from the 配当の状況 table.

    Table layout — 5 per-share columns + 3 trailing aggregates:
        Q1  Q2(中間)  Q3  期末  合計  | 配当金総額  配当性向  持分配当率

    We only care about Q2 (index 1) and 合計 (index 4).

    Anchor strategy:
    1. Look for the column-header cluster ("第1四半期末" or its concatenated/full-width
       variants) — this is reliable because the table header appears immediately
       above the data in EVERY layout we've seen, even when the section title
       「配当の状況」 floats below the table or onto another page (e.g. 8015, 9020).
    2. Fall back to the section header「配当の状況」for older / unusual layouts.

    Year rows match  YYYY年M月期  optionally followed by (予想) — possibly on the
    same line OR split across two lines (e.g. 8015 has the year on one line and
    （予想）on the next). Each row reads up to 5 numeric/dash cells before
    stopping at the next year row or a section break.

    Returns (current_interim, current_annual, prior_annual, forecast_annual).
    Any element may be None when not present or not extractable (e.g. 8001's
    mid-year stock split which dashes-out the 合計 cell).
    """
    # 1. Find the column-header anchor.
    HEADER_RE = re.compile(r"第[1１]四半期末")
    anchor = -1
    for i, line in enumerate(lines):
        if HEADER_RE.search(line):
            anchor = i
            break
    if anchor == -1:
        anchor = find_line_index(lines, "配当の状況")
    if anchor == -1:
        anchor = find_line_index(lines, "年間配当金")
    if anchor == -1:
        return None, None, None, None

    # 2. Year row regex — covers same-line and split variants. Allows trailing
    # ※-style footnote markers (e.g. "2025年２月期※１※２" in イオン).
    YEAR_RE = re.compile(r"^\d{4}年\d{1,2}月期(?:[\(（]予想[\)）])?(?:※.*)?$")
    YEAR_BARE_RE = re.compile(r"^\d{4}年\d{1,2}月期(?:※.*)?$")
    FORECAST_SUFFIX_RE = re.compile(r"^[\(（]予想[\)）]$")
    # Use only full-width "．" so we don't false-trigger on numeric values like
    # "3.0" (持分配当率) which would otherwise match "3.".
    SECTION_BREAK_PREFIXES = ("3．", "(注)", "（注）", "1．")

    rows: list[tuple[bool, list[float | None]]] = []  # (is_forecast, [Q1, Q2, Q3, fy_end, annual_total])

    n = len(lines)
    i = anchor
    # Cap how far we scan — a typical dividend block is well under 80 lines.
    end = min(anchor + 80, n)
    while i < end:
        line_norm = normalize(lines[i]).strip()
        if not line_norm:
            i += 1
            continue
        # Stop on section break.
        if any(line_norm.startswith(p) for p in SECTION_BREAK_PREFIXES):
            break

        if YEAR_RE.match(line_norm):
            is_forecast = "予想" in line_norm
            # Split-line fallback: bare year + 「(予想)」 on the next non-empty line.
            if not is_forecast and YEAR_BARE_RE.match(line_norm):
                k = i + 1
                while k < end and not normalize(lines[k]).strip():
                    k += 1
                if k < end and FORECAST_SUFFIX_RE.match(normalize(lines[k]).strip()):
                    is_forecast = True
                    i = k  # skip past the suffix line; data starts after it

            # Read up to 5 cells (None for dashes, numeric for figures).
            nums: list[float | None] = []
            j = i + 1
            while j < end and len(nums) < 5:
                stripped = normalize(lines[j]).strip()
                if not stripped:
                    j += 1
                    continue
                # Hit the next row or a section break — stop.
                if YEAR_RE.match(stripped) or any(stripped.startswith(p) for p in SECTION_BREAK_PREFIXES):
                    break
                if stripped in ("-", "－", "―", "−"):
                    nums.append(None)
                elif (val := parse_number(stripped)) is not None:
                    nums.append(val)
                # else: ignore textual cell labels
                j += 1
            rows.append((is_forecast, nums))
            i = j
            continue
        i += 1

    if not rows:
        return None, None, None, None

    def annual_at(nums: list[float | None]) -> float | None:
        return nums[4] if len(nums) >= 5 else None

    def q2_at(nums: list[float | None]) -> float | None:
        return nums[1] if len(nums) >= 2 else None

    # Combine partial actual + same-year forecast into one logical "current" row:
    # In Q1/Q2/Q3 filings the issuer files BOTH a partial actual row (only the
    # paid-so-far cells set) AND a (予想) row for the SAME fiscal year. We use
    # the actual for `current_interim`/`current_annual` (when complete) and the
    # forecast for `dps_annual_forecast`. On full-year filings, actual is fully
    # populated and the (予想) row is for NEXT year.
    actual_rows = [r for is_fc, r in rows if not is_fc]
    forecast_rows = [r for is_fc, r in rows if is_fc]

    prior_annual = annual_at(actual_rows[0]) if len(actual_rows) >= 1 else None
    current_annual = annual_at(actual_rows[1]) if len(actual_rows) >= 2 else None
    current_interim = q2_at(actual_rows[1]) if len(actual_rows) >= 2 else (
        q2_at(actual_rows[0]) if len(actual_rows) == 1 else None
    )
    forecast_annual = annual_at(forecast_rows[0]) if forecast_rows else None

    return current_interim, current_annual, prior_annual, forecast_annual


# ---------------------------------------------------------------------------
# Cash flow extraction
# ---------------------------------------------------------------------------

def parse_cash_flow(lines: list[str]) -> CFData:
    """Extract cash flow data from page 2 if available."""
    cf = CFData()

    cf_idx = find_line_index(lines, "キャッシュ・フロー")
    if cf_idx == -1:
        return cf

    # Find current period
    for i in range(cf_idx, min(cf_idx + 20, len(lines))):
        line_norm = normalize(lines[i])
        if re.match(r"\d{4}年\d{1,2}月期", line_norm):
            nums = []
            for j in range(i + 1, min(i + 10, len(lines))):
                val = parse_number(lines[j].strip())
                if val is not None:
                    nums.append(val)
                if len(nums) >= 4:
                    break
            if len(nums) >= 3:
                cf.operating = nums[0]
                cf.investing = nums[1]
                cf.financing = nums[2]
                if len(nums) >= 4:
                    cf.ending_cash = nums[3]
            break

    return cf


# ---------------------------------------------------------------------------
# Forecast extraction
# ---------------------------------------------------------------------------

def parse_forecasts(lines: list[str], standard: str) -> ForecastData:
    """Extract full-year company guidance (業績予想)."""
    fc = ForecastData()

    fc_idx = find_line_index(lines, "業績予想")
    if fc_idx == -1:
        fc_idx = find_line_index(lines, "通期の連結業績予想")
    if fc_idx == -1:
        return fc

    # Find the forecast line (通期 or 年度)
    for i in range(fc_idx, min(fc_idx + 25, len(lines))):
        line_norm = normalize(lines[i])
        if "通期" in line_norm or re.match(r"\d{4}年\d{1,2}月期$", line_norm):
            nums = []
            for j in range(i + 1, min(i + 15, len(lines))):
                val = parse_number(lines[j].strip())
                if val is not None:
                    nums.append(val)
                elif lines[j].strip() in ("-", "－", "―", ""):
                    nums.append(None)
                if len(nums) >= 8:
                    break

            if standard == "IFRS":
                # revenue, yoy%, pretax, yoy%, net_income, yoy%, eps
                if len(nums) >= 6:
                    fc.revenue = nums[0]
                    fc.revenue_yoy_pct = nums[1]
                    fc.net_income = nums[4] if len(nums) > 4 else None
                    fc.net_income_yoy_pct = nums[5] if len(nums) > 5 else None
                    fc.eps_forecast = nums[6] if len(nums) > 6 else None
            else:
                # revenue, yoy%, operating, yoy%, ordinary, yoy%, net_income, yoy%
                if len(nums) >= 8:
                    fc.revenue = nums[0]
                    fc.revenue_yoy_pct = nums[1]
                    fc.operating_profit = nums[2]
                    fc.operating_profit_yoy_pct = nums[3]
                    fc.net_income = nums[6]
                    fc.net_income_yoy_pct = nums[7]
            break

    return fc


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------

def parse_kessan_tanshin(pdf_path: str | Path) -> FinancialData:
    """
    Parse a 決算短信 PDF and return structured FinancialData.

    Uses deterministic regex extraction on pages 1-2.
    No AI calls — free, fast, and exact.
    """
    pdf_path = Path(pdf_path)
    pages = extract_text(pdf_path, [0, 1])
    text_p1 = pages[0] if pages else ""
    text_p2 = pages[1] if len(pages) > 1 else ""
    full_text = text_p1 + "\n" + text_p2

    # Normalize
    norm_text = normalize(full_text)
    lines = norm_text.split("\n")

    # Detect metadata
    standard = detect_accounting_standard(full_text)
    unit = detect_unit(full_text)
    fiscal_year, fiscal_period = detect_fiscal_info(full_text)

    # Extract company code
    code_match = re.search(r"コード番号\s*(\d{4})", norm_text)
    company_code = code_match.group(1) if code_match else ""

    # Extract company name
    name_match = re.search(r"上場会社名\s*(.+?)(?:\s*上場)", norm_text)
    company_name = name_match.group(1).strip() if name_match else ""
    if not company_name:
        # Try alternate pattern
        name_match2 = re.search(r"上場会社名\n(.+)\n", full_text)
        company_name = normalize(name_match2.group(1).strip()) if name_match2 else ""

    # Parse sections
    pl = parse_pl(lines, standard)
    eps_data = parse_eps(lines)
    bs = parse_balance_sheet(lines)
    cf = parse_cash_flow(lines)
    forecasts = parse_forecasts(lines, standard)

    # Dividends
    interim_div, current_annual_div, prior_annual_div, forecast_annual_div = parse_dividends(lines)
    eps_data.dps_interim = interim_div
    eps_data.dps_annual = current_annual_div
    eps_data.dps_annual_prior = prior_annual_div
    eps_data.dps_annual_forecast = forecast_annual_div

    # Calculate confidence based on how many fields we got
    fields_found = 0
    fields_total = 6
    if pl.revenue.current is not None:
        fields_found += 1
    if pl.net_income.current is not None:
        fields_found += 1
    if bs.total_assets.current is not None:
        fields_found += 1
    if eps_data.eps.current is not None:
        fields_found += 1
    if pl.pretax_profit.current or pl.operating_profit.current:
        fields_found += 1
    if bs.equity_ratio.current is not None:
        fields_found += 1

    confidence = fields_found / fields_total

    return FinancialData(
        company_code=company_code,
        company_name=company_name,
        fiscal_year=fiscal_year,
        fiscal_period=fiscal_period,
        accounting_standard=standard,
        unit=unit,
        pl=pl,
        bs=bs,
        cf=cf,
        per_share=eps_data,
        forecasts=forecasts,
        extraction_method="regex",
        confidence=confidence,
    )
