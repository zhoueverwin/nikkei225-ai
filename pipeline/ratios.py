"""
Financial ratio calculations.

Computes valuation, profitability, and progress metrics
from extracted financial data + stock prices.
"""

from pipeline.models import FinancialData


def format_yen(val: float | None, unit: int = 1_000_000) -> str:
    """Format value in yen with appropriate unit suffix."""
    if val is None:
        return "N/A"
    yen = val * unit
    if abs(yen) >= 1_000_000_000_000:
        return f"{yen / 1_000_000_000_000:.2f}兆円"
    if abs(yen) >= 100_000_000:
        return f"{yen / 100_000_000:,.0f}億円"
    return f"{yen:,.0f}百万円"


def format_yen_short(val: float | None, unit: int = 1_000_000) -> str:
    """Shorter format for table cells."""
    if val is None:
        return "N/A"
    yen = val * unit
    if abs(yen) >= 1_000_000_000_000:
        return f"{yen / 100_000_000:,.0f}億"
    if abs(yen) >= 100_000_000:
        return f"{yen / 100_000_000:,.0f}億"
    return f"{yen / 1_000_000:,.0f}百万"


def format_change(pct: float | None) -> str:
    """Format YoY% change with sign."""
    if pct is None:
        return "N/A"
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.1f}%"


def calc_progress_rate(fd: FinancialData) -> dict | None:
    """
    Calculate progress rate vs full-year forecast.

    Baseline: Q1=25%, Q2=50%, Q3=75%
    """
    actual = fd.pl.net_income.current
    forecast = fd.forecasts.net_income

    if actual is None or forecast is None or forecast == 0:
        return None

    rate = round(actual / forecast * 100, 1)
    baseline = {"Q1": 25, "Q2": 50, "Q3": 75, "full_year": 100}.get(fd.fiscal_period, 50)
    deviation = round(rate - baseline, 1)

    status = "順調" if deviation >= 0 else "やや遅れ" if deviation >= -10 else "大幅遅れ"

    return {
        "actual": actual,
        "forecast": forecast,
        "rate_pct": rate,
        "baseline_pct": baseline,
        "deviation_pct": deviation,
        "status": status,
    }


def calc_margins(fd: FinancialData) -> dict:
    """Calculate profit margins."""
    rev = fd.pl.revenue.current
    result = {}

    if rev and rev > 0:
        if fd.pl.operating_profit.current is not None:
            result["operating_margin"] = round(fd.pl.operating_profit.current / rev * 100, 1)
        if fd.pl.net_income.current is not None:
            result["net_margin"] = round(fd.pl.net_income.current / rev * 100, 1)

    return result


def build_metrics(fd: FinancialData) -> list[dict]:
    """Build the metrics array for report JSON (3-4 items)."""
    unit = fd.unit
    metrics = []

    # Revenue
    if fd.pl.revenue.current is not None:
        label = "収益" if fd.accounting_standard == "IFRS" and fd.pl.operating_profit.current is None else "売上高"
        metrics.append({
            "name": label,
            "value": format_yen(fd.pl.revenue.current, unit),
            "change": format_change(fd.pl.revenue.yoy_pct),
        })

    # Main profit line
    if fd.pl.pretax_profit.current is not None and fd.accounting_standard == "IFRS":
        metrics.append({
            "name": "税引前利益",
            "value": format_yen(fd.pl.pretax_profit.current, unit),
            "change": format_change(fd.pl.pretax_profit.yoy_pct),
        })
    elif fd.pl.operating_profit.current is not None:
        metrics.append({
            "name": "営業利益",
            "value": format_yen(fd.pl.operating_profit.current, unit),
            "change": format_change(fd.pl.operating_profit.yoy_pct),
        })

    # Net income
    if fd.pl.net_income.current is not None:
        metrics.append({
            "name": "最終利益",
            "value": format_yen(fd.pl.net_income.current, unit),
            "change": format_change(fd.pl.net_income.yoy_pct),
        })

    return metrics


def build_pl_table(fd: FinancialData) -> list[dict]:
    """Build P&L table rows for the Pro report."""
    unit = fd.unit
    rows = []

    def add_row(item: str, curr, prev, change_pct, highlight=False):
        rows.append({
            "item": item,
            "prev": format_yen_short(prev, unit) if prev else "N/A",
            "curr": format_yen_short(curr, unit) if curr else "N/A",
            "change": format_change(change_pct),
            **({"highlight": True} if highlight else {}),
        })

    pl = fd.pl
    label_rev = "収益" if fd.accounting_standard == "IFRS" and pl.operating_profit.current is None else "売上高"
    add_row(label_rev, pl.revenue.current, pl.revenue.prior, pl.revenue.yoy_pct)

    if pl.operating_profit.current is not None:
        add_row("営業利益", pl.operating_profit.current, pl.operating_profit.prior, pl.operating_profit.yoy_pct)
    if pl.ordinary_profit.current is not None:
        add_row("経常利益", pl.ordinary_profit.current, pl.ordinary_profit.prior, pl.ordinary_profit.yoy_pct)
    if pl.pretax_profit.current is not None:
        add_row("税引前利益", pl.pretax_profit.current, pl.pretax_profit.prior, pl.pretax_profit.yoy_pct, highlight=True)
    add_row("最終利益（親会社帰属）", pl.net_income.current, pl.net_income.prior, pl.net_income.yoy_pct, highlight=True)

    # EPS
    if fd.per_share.eps.current is not None:
        eps_yoy = None
        if fd.per_share.eps.prior and fd.per_share.eps.prior != 0:
            eps_yoy = round((fd.per_share.eps.current - fd.per_share.eps.prior) / abs(fd.per_share.eps.prior) * 100, 1)
        rows.append({
            "item": "EPS（基本的）",
            "prev": f"{fd.per_share.eps.prior}円" if fd.per_share.eps.prior else "N/A",
            "curr": f"{fd.per_share.eps.current}円",
            "change": format_change(eps_yoy),
        })

    return rows


def build_balance_sheet(fd: FinancialData) -> dict:
    """Build balance sheet section for Pro report."""
    unit = fd.unit
    items = []
    bs = fd.bs

    def add_bs_row(item, curr_pair, is_ratio=False):
        if curr_pair.current is not None:
            change = None
            if curr_pair.prior is not None and curr_pair.prior != 0:
                if is_ratio:
                    change = f"{(curr_pair.current - curr_pair.prior):+.1f}pt"
                else:
                    change = format_change(
                        round((curr_pair.current - curr_pair.prior) / abs(curr_pair.prior) * 100, 1)
                    )
            items.append({
                "item": item,
                "prev": f"{curr_pair.prior}%" if is_ratio else (format_yen_short(curr_pair.prior, unit) if curr_pair.prior else "N/A"),
                "curr": f"{curr_pair.current}%" if is_ratio else format_yen_short(curr_pair.current, unit),
                "change": change or "N/A",
            })

    add_bs_row("総資産", bs.total_assets)
    if bs.equity.current is not None:
        add_bs_row("親会社帰属持分", bs.equity)
    add_bs_row("自己資本比率", bs.equity_ratio, is_ratio=True)

    return {"items": items, "comment": ""}
