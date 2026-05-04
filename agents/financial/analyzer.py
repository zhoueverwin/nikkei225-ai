"""
Financial Analyzer — Rapid Rating Stage 1.

Pre-computes all financial metrics deterministically, then calls LLM
to interpret the numbers. The LLM never does arithmetic.
"""

from __future__ import annotations

import json
from pathlib import Path

from agents.shared.types import (
    CalculatedMetric,
    FinancialAnalyzerInput,
    FinancialAnalyzerOutput,
    LLMCallConfig,
)
from agents.shared.llm_client import LLMClient
from agents.financial.metrics import (
    calc_yoy,
    calc_margin,
    calc_progress_rate,
    detect_flags,
)

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_template(name: str) -> str:
    return (_PROMPTS_DIR / name).read_text(encoding="utf-8")


def _safe_float(val) -> float:
    """Convert Decimal or other numeric types to float safely."""
    if val is None:
        return 0.0
    return float(val)


def _compute_metrics(
    input_data: FinancialAnalyzerInput,
) -> dict[str, CalculatedMetric]:
    """Pre-compute all financial metrics from raw period data."""
    metrics: dict[str, CalculatedMetric] = {}
    cur = input_data.current_period
    prior = input_data.same_quarter_last_year

    # --- YoY growth rates ---
    if prior is not None:
        yoy_pairs = [
            ("revenue_yoy", "売上高 前年比", cur.revenue, prior.revenue),
            ("operating_profit_yoy", "営業利益 前年比", cur.operating_profit, prior.operating_profit),
            ("net_income_yoy", "純利益 前年比", cur.net_income, prior.net_income),
            ("eps_yoy", "一株利益 前年比", cur.eps, prior.eps),
        ]
        for key, name, cur_val, prior_val in yoy_pairs:
            result = calc_yoy(_safe_float(cur_val), _safe_float(prior_val))
            if result is not None:
                metrics[key] = CalculatedMetric(
                    name=name,
                    value=round(result, 2),
                    unit="percent",
                )

    # --- Operating margins ---
    margin_cur = calc_margin(_safe_float(cur.operating_profit), _safe_float(cur.revenue))
    if margin_cur is not None:
        metrics["operating_margin_current"] = CalculatedMetric(
            name="営業利益率（今期）",
            value=round(margin_cur, 2),
            unit="percent",
        )

    if prior is not None:
        margin_prior = calc_margin(
            _safe_float(prior.operating_profit), _safe_float(prior.revenue)
        )
        if margin_prior is not None:
            metrics["operating_margin_prior"] = CalculatedMetric(
                name="営業利益率（前年同期）",
                value=round(margin_prior, 2),
                unit="percent",
            )

    # --- Dividend per share ---
    if cur.dividend_per_share is not None:
        metrics["dps_current"] = CalculatedMetric(
            name="1株配当（今期）",
            value=_safe_float(cur.dividend_per_share),
            unit="yen",
        )
    if prior is not None and prior.dividend_per_share is not None:
        metrics["dps_prior"] = CalculatedMetric(
            name="1株配当（前年同期）",
            value=_safe_float(prior.dividend_per_share),
            unit="yen",
        )

    # --- Progress rate (vs guidance) ---
    guidance = input_data.company_guidance
    if guidance is not None and guidance.revenue_forecast:
        # Determine quarter from fiscal_period string (e.g. "2025年3月期 Q2" → 2)
        quarter = _extract_quarter(cur.fiscal_period)
        if quarter is not None:
            progress = calc_progress_rate(
                _safe_float(cur.revenue),
                _safe_float(guidance.revenue_forecast),
                quarter,
            )
            # Store deviation as the metric value for flag detection
            metrics["progress_rate"] = CalculatedMetric(
                name="業績進捗率かい離",
                value=progress["deviation"],
                unit="percent",
                interpretation=(
                    f"進捗率 {progress['rate']}% "
                    f"(想定 {progress['expected']}%, "
                    f"かい離 {progress['deviation']:+.1f}pp)"
                ),
            )

    return metrics


def _extract_quarter(fiscal_period: str) -> int | None:
    """Extract quarter number from fiscal period string.

    Examples:
        "2025年3月期 Q2" → 2
        "FY2025 Q3" → 3
        "2025-Q1" → 1
    """
    period_upper = fiscal_period.upper()
    for q in (1, 2, 3, 4):
        if f"Q{q}" in period_upper:
            return q
    return None


def _format_metrics_json(metrics: dict[str, CalculatedMetric]) -> str:
    """Format metrics dict as readable JSON for prompt injection."""
    output = {}
    for key, m in metrics.items():
        entry = {"name": m.name, "value": m.value, "unit": m.unit}
        if m.interpretation:
            entry["interpretation"] = m.interpretation
        output[key] = entry
    return json.dumps(output, ensure_ascii=False, indent=2)


def _format_period_json(period) -> str:
    """Format a PeriodMetrics as JSON, handling Decimal fields."""
    if period is None:
        return "N/A"
    data = period.model_dump()
    # Convert Decimal to float for JSON serialization
    for k, v in data.items():
        if hasattr(v, "as_tuple"):  # Decimal check
            data[k] = float(v)
    return json.dumps(data, ensure_ascii=False, indent=2)


async def run(
    input_data: FinancialAnalyzerInput,
    llm: LLMClient,
    config: LLMCallConfig | None = None,
) -> FinancialAnalyzerOutput:
    """Financial Analyzer agent — Stage 1 of Rapid Rating.

    1. Pre-compute all metrics (deterministic, no LLM)
    2. Detect flags
    3. Build prompt from templates + computed data
    4. Call LLM to interpret the numbers
    5. Return FinancialAnalyzerOutput
    """
    # Step 1: Compute metrics
    metrics = _compute_metrics(input_data)

    # Step 2: Detect flags
    flags = detect_flags(metrics)

    # Step 3: Build prompts
    system_prompt = _load_template("system.md")
    user_template = _load_template("user.md")

    user_prompt = user_template.format(
        company_name=input_data.company_name,
        company_ticker=input_data.company_ticker,
        fiscal_period=input_data.current_period.fiscal_period,
        metrics_json=_format_metrics_json(metrics),
        flags_list=", ".join(flags) if flags else "None",
        current_period_json=_format_period_json(input_data.current_period),
        yoy_comparison_json=_format_period_json(input_data.same_quarter_last_year),
    )

    # Step 4: Call LLM for interpretation
    response = await llm.call(user_prompt, system_prompt=system_prompt, config=config)

    # Step 5: Return output
    return FinancialAnalyzerOutput(
        company_ticker=input_data.company_ticker,
        fiscal_period=input_data.current_period.fiscal_period,
        metrics=metrics,
        flags=flags,
        raw_analysis=response.content,
    )
