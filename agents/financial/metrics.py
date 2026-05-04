"""
Pure Python financial calculation functions.

NO LLM calls. All functions are deterministic.
Agents call these to pre-compute metrics before sending data to the LLM for interpretation.
"""

from __future__ import annotations

from agents.shared.types import CalculatedMetric


def calc_yoy(current: float, prior: float) -> float | None:
    """Year-over-year growth rate in percent.

    (current - prior) / abs(prior) * 100
    Returns None if prior is 0 or None.
    """
    if prior is None or prior == 0:
        return None
    return (current - prior) / abs(prior) * 100


def calc_qoq(current: float, prev_quarter: float) -> float | None:
    """Quarter-over-quarter growth rate in percent.

    Same formula as YoY but for sequential quarter comparison.
    Returns None if prev_quarter is 0 or None.
    """
    if prev_quarter is None or prev_quarter == 0:
        return None
    return (current - prev_quarter) / abs(prev_quarter) * 100


def calc_progress_rate(
    actual_cumulative: float,
    full_year_forecast: float,
    quarter: int,
) -> dict:
    """Calculate earnings guidance progress rate.

    Returns:
        {
            "rate": actual progress as percent of full-year forecast,
            "expected": expected progress for the given quarter,
            "deviation": rate - expected (positive = ahead of plan),
        }
    """
    expected_map = {1: 25.0, 2: 50.0, 3: 75.0, 4: 100.0}
    expected = expected_map.get(quarter, 25.0 * quarter)

    if full_year_forecast is None or full_year_forecast == 0:
        return {"rate": 0.0, "expected": expected, "deviation": -expected}

    rate = actual_cumulative / abs(full_year_forecast) * 100
    deviation = rate - expected

    return {"rate": round(rate, 2), "expected": expected, "deviation": round(deviation, 2)}


def calc_margin(profit: float, revenue: float) -> float | None:
    """Profit margin as percent.

    profit / revenue * 100
    Returns None if revenue is 0 or None.
    """
    if revenue is None or revenue == 0:
        return None
    return profit / revenue * 100


def detect_flags(metrics: dict[str, CalculatedMetric]) -> list[str]:
    """Detect noteworthy conditions from pre-computed metrics.

    Checks for:
    - guidance_beat: progress rate deviation > 5
    - guidance_miss: progress rate deviation < -5
    - revenue_acceleration: revenue YoY > 0
    - margin_expansion: current operating margin > prior operating margin
    - dividend_increase: current DPS > prior DPS
    - large_profit_swing: |net_income YoY| > 50
    """
    flags: list[str] = []

    # Progress rate flags
    progress = metrics.get("progress_rate")
    if progress is not None:
        deviation = progress.value  # We store deviation as the metric value
        if deviation > 5:
            flags.append("guidance_beat")
        elif deviation < -5:
            flags.append("guidance_miss")

    # Revenue acceleration
    rev_yoy = metrics.get("revenue_yoy")
    if rev_yoy is not None and rev_yoy.value > 0:
        flags.append("revenue_acceleration")

    # Margin expansion
    margin_current = metrics.get("operating_margin_current")
    margin_prior = metrics.get("operating_margin_prior")
    if margin_current is not None and margin_prior is not None:
        if margin_current.value > margin_prior.value:
            flags.append("margin_expansion")

    # Dividend increase
    dps_current = metrics.get("dps_current")
    dps_prior = metrics.get("dps_prior")
    if dps_current is not None and dps_prior is not None:
        if dps_current.value > dps_prior.value:
            flags.append("dividend_increase")

    # Large profit swing
    ni_yoy = metrics.get("net_income_yoy")
    if ni_yoy is not None and abs(ni_yoy.value) > 50:
        flags.append("large_profit_swing")

    return flags
