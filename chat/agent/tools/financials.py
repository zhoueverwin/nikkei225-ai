"""Multi-period financial history — revenue/op_profit/net_income/EPS/DPS/equity ratio."""
from __future__ import annotations

import asyncio

from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result
from chat.agent.tools._formatters import fmt_pct
from pipeline.db import get_connection, get_financial_history


def _mult_to_oku(value) -> str:
    if value is None:
        return "—"
    try:
        oku = float(value) / 100.0
    except (TypeError, ValueError):
        return "—"
    if abs(oku) >= 10000:
        return f"{oku / 10000:,.1f}兆円"
    return f"{oku:,.0f}億円"


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "periods": {
            "type": "integer", "minimum": 2, "maximum": 16, "default": 8,
            "description": "Number of past periods. Default 8.",
        },
        "metrics": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": ["revenue", "operating_profit", "net_income", "eps", "dps", "equity_ratio"],
            },
            "description": (
                "Subset of metrics to return. Specify only what's relevant. "
                "E.g. ['dps'] for dividends. Omit for all."
            ),
        },
    },
}

DESCRIPTION = (
    "過去複数期の財務履歴（売上・営業利益・純利益・EPS・DPS・自己資本比率）を返します。"
    "トレンド、YoY、配当推移など数値ベースの質問に使用。metrics で必要な指標のみ取得可能。"
)
COMPACT_DESCRIPTION = "複数期の財務履歴（売上・利益・EPS・DPS・自己資本比率）"

_ALLOWED = {"revenue", "operating_profit", "net_income", "eps", "dps", "equity_ratio"}


def _scalar(v):
    if v is None:
        return None
    if isinstance(v, dict):
        return v.get("current")
    return v


_ANNUAL_KEYS = ("dps_annual", "dps_full_year", "annual_dividend")
_FORECAST_KEYS = ("dps_annual_forecast", "dps_forecast_annual", "dps_forecast_full_year")
_INTERIM_KEYS = ("dps_interim", "dps_q2", "interim_dividend")


def _first(ps: dict, keys: tuple[str, ...]):
    for k in keys:
        v = _scalar(ps.get(k))
        if v is not None:
            return v
    return None


def _execute_sync(code: str, company_name: str, periods: int, metrics: list[str] | None) -> ToolResult:
    periods = max(2, min(periods, 16))
    selected = set(m for m in (metrics or []) if m in _ALLOWED) or _ALLOWED

    conn = get_connection()
    try:
        history = get_financial_history(conn, code, limit=periods)
    finally:
        conn.close()

    if not history:
        return empty_result(f"{company_name}（{code}）の財務履歴が取得できませんでした。")

    rows: list[dict] = []
    for h in history:
        data = h["data"]
        pl = data.get("pl") or {}
        bs = data.get("bs") or {}
        ps = data.get("per_share") or {}
        fc = data.get("forecasts") or {}
        fc_fy = fc.get("full_year") if isinstance(fc.get("full_year"), dict) else {}
        rows.append({
            "fiscal_year": h["fiscal_year"],
            "fiscal_period": h["fiscal_period"],
            "revenue": _scalar(pl.get("revenue")),
            "operating_profit": _scalar(pl.get("operating_profit")),
            "net_income": _scalar(pl.get("net_income")),
            "equity_ratio": _scalar(bs.get("equity_ratio")),
            "eps": _scalar(ps.get("eps")),
            "dps_annual": _first(ps, _ANNUAL_KEYS),
            "dps_annual_prior": _scalar(ps.get("dps_annual_prior")),
            "dps_annual_forecast": _first(ps, _FORECAST_KEYS) or _first(fc_fy, _FORECAST_KEYS + _ANNUAL_KEYS),
            "dps_interim": _first(ps, _INTERIM_KEYS),
        })

    # back-fill DPS from later row's "prior" hint
    for i in range(len(rows) - 1):
        cur = rows[i]
        nxt = rows[i + 1]
        prior = cur.get("dps_annual_prior")
        if prior is not None and nxt.get("dps_annual") is None:
            fp = (nxt.get("fiscal_period") or "").lower()
            if "full" in fp or nxt.get("fiscal_period") in ("Full Year", "通期"):
                nxt["dps_annual"] = prior
                nxt["dps_source_note"] = "annual_prior_from_next_row"

    rows.reverse()
    lines = [f"【{company_name}（{code}）財務履歴 過去{len(rows)}期】"]
    for r in rows:
        parts: list[str] = []
        if "revenue" in selected:
            parts.append(f"売上 {_mult_to_oku(r['revenue'])}")
        if "operating_profit" in selected:
            parts.append(f"営益 {_mult_to_oku(r['operating_profit'])}")
        if "net_income" in selected:
            parts.append(f"純益 {_mult_to_oku(r['net_income'])}")
        if "eps" in selected:
            parts.append(f"EPS {r['eps'] if r['eps'] is not None else '—'}円")
        if "dps" in selected:
            if r.get("dps_annual") is not None:
                dps_s = f"{r['dps_annual']}円(年間)"
            elif r.get("dps_annual_forecast") is not None:
                dps_s = f"{r['dps_annual_forecast']}円(年間予想)"
            elif r.get("dps_interim") is not None:
                dps_s = f"{r['dps_interim']}円(中間)"
            else:
                dps_s = "—"
            parts.append(f"配当 {dps_s}")
        if "equity_ratio" in selected:
            parts.append(f"自己資本比率 {fmt_pct(r['equity_ratio'])}")
        lines.append(f"{r['fiscal_year']}{r['fiscal_period']}: " + " / ".join(parts))

    return {
        "summary_for_llm": "\n".join(lines),
        "widget": {
            "kind": "pl_table",
            "data": {"rows": rows, "metrics": sorted(selected)},
        },
        "citations": [],
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    periods = int(args.get("periods", 8) or 8)
    metrics = args.get("metrics") if isinstance(args.get("metrics"), list) else None
    return await asyncio.to_thread(_execute_sync, code, company_name, periods, metrics)


TOOL = RegisteredTool(
    name="fetch_financial_history",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
)
