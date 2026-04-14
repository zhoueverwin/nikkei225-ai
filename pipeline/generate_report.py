"""
Report generator — the core product.

Takes extracted financial data + stock prices → calls Claude → produces
structured JSON reports matching the frontend schema.

Usage:
    python -m pipeline.generate_report --code 9984 --tier free
    python -m pipeline.generate_report --code 9984 --tier pro
    python -m pipeline.generate_report --code 9984 --tier all
"""

import argparse
import json
from pathlib import Path

from anthropic import Anthropic

from config import ANTHROPIC_API_KEY, BASE_DIR
from pipeline.db import (
    get_connection, get_company, get_latest_document,
    get_financial_data, insert_report,
)
from pipeline.extract import extract_financial_data
from pipeline.models import FinancialData
from pipeline.ratios import (
    build_metrics, build_pl_table, build_balance_sheet,
    format_yen, format_change, calc_progress_rate,
)
from pipeline.technicals import calc_technicals


# ---------------------------------------------------------------------------
# Prompt loading
# ---------------------------------------------------------------------------

PROMPTS_DIR = Path(__file__).parent / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Context builders (structured data → prompt text)
# ---------------------------------------------------------------------------

def build_metrics_text(fd: FinancialData) -> str:
    lines = []
    unit = fd.unit
    pl = fd.pl
    if pl.revenue.current:
        lines.append(f"売上高/収益: {format_yen(pl.revenue.current, unit)} (YoY {format_change(pl.revenue.yoy_pct)})")
    if pl.pretax_profit.current:
        lines.append(f"税引前利益: {format_yen(pl.pretax_profit.current, unit)} (YoY {format_change(pl.pretax_profit.yoy_pct)})")
    if pl.operating_profit.current:
        lines.append(f"営業利益: {format_yen(pl.operating_profit.current, unit)} (YoY {format_change(pl.operating_profit.yoy_pct)})")
    if pl.net_income.current:
        lines.append(f"最終利益: {format_yen(pl.net_income.current, unit)} (YoY {format_change(pl.net_income.yoy_pct)})")
    if fd.per_share.eps.current:
        lines.append(f"EPS: {fd.per_share.eps.current}円")
    return "\n".join(lines)


def build_pl_text(fd: FinancialData) -> str:
    unit = fd.unit
    lines = []
    for attr, label in [
        ("revenue", "売上高/収益"), ("operating_profit", "営業利益"),
        ("ordinary_profit", "経常利益"), ("pretax_profit", "税引前利益"),
        ("net_income", "最終利益"),
    ]:
        pair = getattr(fd.pl, attr)
        if pair.current is not None:
            lines.append(
                f"{label}: 当期 {format_yen(pair.current, unit)} / "
                f"前期 {format_yen(pair.prior, unit)} / YoY {format_change(pair.yoy_pct)}"
            )
    return "\n".join(lines)


def build_bs_text(fd: FinancialData) -> str:
    unit = fd.unit
    lines = []
    bs = fd.bs
    if bs.total_assets.current:
        lines.append(f"総資産: {format_yen(bs.total_assets.current, unit)}")
    if bs.equity.current:
        lines.append(f"親会社帰属持分: {format_yen(bs.equity.current, unit)}")
    if bs.equity_ratio.current:
        lines.append(f"自己資本比率: {bs.equity_ratio.current}% (前期末 {bs.equity_ratio.prior}%)")
    return "\n".join(lines) or "データなし"


def build_eps_text(fd: FinancialData) -> str:
    ps = fd.per_share
    lines = []
    if ps.eps.current:
        lines.append(f"基本的EPS: {ps.eps.current}円 (前期 {ps.eps.prior}円)")
    if ps.diluted_eps.current:
        lines.append(f"希薄化後EPS: {ps.diluted_eps.current}円")
    if ps.dps_interim:
        lines.append(f"中間配当: {ps.dps_interim}円")
    return "\n".join(lines) or "データなし"


def build_segments_text(fd: FinancialData) -> str:
    if not fd.segments:
        return "セグメント情報なし"
    lines = []
    for s in fd.segments:
        parts = [s.name]
        if s.profit is not None:
            parts.append(f"利益 {format_yen(s.profit, fd.unit)}")
        if s.yoy_pct is not None:
            parts.append(f"YoY {format_change(s.yoy_pct)}")
        lines.append(" / ".join(parts))
    return "\n".join(lines)


def build_progress_text(fd: FinancialData) -> str:
    progress = calc_progress_rate(fd)
    if progress is None:
        return "通期予想非開示のため進捗率算出不可"
    return (
        f"進捗率: {progress['rate_pct']}% "
        f"(基準 {progress['baseline_pct']}%, 乖離 {progress['deviation_pct']:+.1f}pt) "
        f"→ {progress['status']}"
    )


PERIOD_LABELS = {
    "Q1": "Q1 第1四半期",
    "Q2": "Q2 中間期",
    "Q3": "Q3 第3四半期",
    "full_year": "通期",
}


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------

def generate_report(
    company_code: str,
    tier: str = "free",
    fd: FinancialData = None,
    pdf_path: str = None,
) -> dict | None:
    """
    Generate a single report for a company.

    Args:
        company_code: 4-digit stock code
        tier: "free", "pro", or "proplus"
        fd: Pre-extracted FinancialData. If None, extracts from latest document.
        pdf_path: Direct PDF path. If None, uses DB lookup.

    Returns:
        Report data dict (matches frontend reportData schema), or None on failure.
    """
    if not ANTHROPIC_API_KEY:
        print("Error: ANTHROPIC_API_KEY not set")
        return None

    conn = get_connection()
    company = get_company(conn, company_code)
    if not company:
        print(f"Error: Company {company_code} not found in DB")
        conn.close()
        return None

    # Get or extract financial data
    if fd is None:
        fd = extract_financial_data(company_code, pdf_path=pdf_path)
        if fd is None:
            conn.close()
            return None

    company_name = fd.company_name or company["name"]
    period_label = PERIOD_LABELS.get(fd.fiscal_period, fd.fiscal_period)

    print(f"\n  Generating {tier} report for {company_code} {company_name}...")

    # Build context
    metrics = build_metrics(fd)
    metrics_text = build_metrics_text(fd)
    pl_text = build_pl_text(fd)
    bs_text = build_bs_text(fd)
    eps_text = build_eps_text(fd)
    segments_text = build_segments_text(fd)
    progress_text = build_progress_text(fd)
    technicals = calc_technicals(company_code)
    technicals_text = json.dumps(technicals, ensure_ascii=False, indent=2) if technicals else "データなし"

    # Select model and prompt
    system_prompt = load_prompt("system.txt")

    if tier == "free":
        model = "claude-sonnet-4-20250514"
        template = load_prompt("report_free.txt")
        user_prompt = template.format(
            company_name=company_name, company_code=company_code,
            fiscal_year=fd.fiscal_year, fiscal_period=fd.fiscal_period,
            accounting_standard=fd.accounting_standard,
            metrics_text=metrics_text,
            yoy_text=pl_text,
            period_label=period_label,
        )
    elif tier == "pro":
        model = "claude-sonnet-4-20250514"
        template = load_prompt("report_pro.txt")
        user_prompt = template.format(
            company_name=company_name, company_code=company_code,
            fiscal_year=fd.fiscal_year, fiscal_period=fd.fiscal_period,
            accounting_standard=fd.accounting_standard,
            pl_text=pl_text, bs_text=bs_text, eps_text=eps_text,
            segments_text=segments_text, technicals_text=technicals_text,
            progress_text=progress_text, period_label=period_label,
        )
    elif tier == "proplus":
        model = "claude-opus-4-20250514"
        template = load_prompt("report_proplus.txt")
        user_prompt = template.format(
            company_name=company_name, company_code=company_code,
            fiscal_year=fd.fiscal_year, fiscal_period=fd.fiscal_period,
            accounting_standard=fd.accounting_standard,
            pl_text=pl_text, bs_text=bs_text, eps_text=eps_text,
            segments_text=segments_text, technicals_text=technicals_text,
            progress_text=progress_text, period_label=period_label,
            macro_text="日銀政策金利、為替動向、業種トレンドを考慮してください。",
        )
    else:
        print(f"Error: Unknown tier '{tier}'")
        conn.close()
        return None

    # Call Claude
    print(f"  Calling {model}...")
    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    response = client.messages.create(
        model=model,
        max_tokens=4000,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )

    # Parse response
    content = response.content[0].text.strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    try:
        report_data = json.loads(content)
    except json.JSONDecodeError:
        print(f"  Warning: Claude returned non-JSON. Attempting repair...")
        # Try to find JSON in the response
        start = content.find("{")
        end = content.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                report_data = json.loads(content[start:end])
            except json.JSONDecodeError:
                print(f"  Error: Could not parse Claude response as JSON")
                conn.close()
                return None
        else:
            conn.close()
            return None

    # Add computed fields that don't need AI
    report_data["metrics"] = report_data.get("metrics", metrics)
    if not report_data.get("metrics"):
        report_data["metrics"] = metrics

    # For Pro tier, add the structured data tables
    if tier in ("pro", "proplus"):
        if "plTable" not in report_data:
            report_data["plTable"] = build_pl_table(fd)
        if "balanceSheet" not in report_data:
            report_data["balanceSheet"] = build_balance_sheet(fd)
        if "technicals" not in report_data and technicals:
            report_data["technicals"] = {
                k: v for k, v in technicals.items() if k != "_raw"
            }
        if "segments" not in report_data and fd.segments:
            report_data["segments"] = [
                {"name": s.name, "result": format_change(s.yoy_pct),
                 "detail": f"利益 {format_yen(s.profit, fd.unit)}" if s.profit else ""}
                for s in fd.segments
            ]

    # Store in DB
    doc = get_latest_document(conn, company_code)
    document_id = doc["id"] if doc else None

    if document_id:
        report_id = insert_report(
            conn,
            company_id=company_code,
            document_id=document_id,
            tier=tier,
            report_data=report_data,
            ai_model=model,
            signal=report_data.get("signal", "neutral"),
        )
        conn.commit()
        print(f"  Report stored: {report_id[:8]}...")
    else:
        print("  Warning: No document ID — report not stored in DB")

    conn.close()

    signal = report_data.get("signal", "neutral")
    signal_icon = {"positive": "🟢", "negative": "🔴", "neutral": "🟡"}.get(signal, "🟡")
    print(f"  {signal_icon} Signal: {signal}")
    print(f"  Done!")

    return report_data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Generate AI analysis report")
    parser.add_argument("--code", required=True, help="Stock code (e.g., 9984)")
    parser.add_argument("--tier", default="free", choices=["free", "pro", "proplus", "all"])
    parser.add_argument("--pdf", help="Direct path to 決算短信 PDF")
    parser.add_argument("--no-claude-extract", action="store_true",
                        help="Skip Claude segment extraction")
    args = parser.parse_args()

    print("=" * 60)
    print(f"Nikkei225 AI Analyzer — Report Generation")
    print(f"  Stock: {args.code}")
    print(f"  Tier:  {args.tier}")
    print("=" * 60)

    # Extract financial data first (shared across tiers)
    fd = extract_financial_data(
        args.code,
        pdf_path=args.pdf,
        use_claude=not args.no_claude_extract,
    )

    if fd is None:
        print("\nFailed to extract financial data. Aborting.")
        return

    tiers = ["free", "pro", "proplus"] if args.tier == "all" else [args.tier]

    for tier in tiers:
        report = generate_report(args.code, tier=tier, fd=fd)
        if report:
            print(f"\n  [{tier.upper()}] Summary: {report.get('summary', 'N/A')[:100]}...")
        print()


if __name__ == "__main__":
    main()
