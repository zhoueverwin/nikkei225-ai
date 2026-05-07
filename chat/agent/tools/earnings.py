"""Earnings calendar — self or sector."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from chat.agent.tools._shared import RegisteredTool, ToolResult, empty_result
from chat.agent.tools._sqlite import query_all, query_one


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "scope": {
            "type": "string",
            "enum": ["self", "sector"],
            "default": "self",
            "description": "'self' = this company; 'sector' = same-sector peers too.",
        },
        "days_ahead": {
            "type": "integer", "minimum": 7, "maximum": 365, "default": 60,
        },
    },
}

DESCRIPTION = (
    "この銘柄および同セクター銘柄の決算発表予定を返します。"
    "ユーザーが '次の決算'、'発表日'、'決算スケジュール' を尋ねたときに使用。"
)
COMPACT_DESCRIPTION = "決算発表スケジュール（自社または同業）"


def _execute_sync(code: str, company_name: str, scope: str, days_ahead: int) -> ToolResult:
    now_iso = datetime.utcnow().strftime("%Y-%m-%d")
    cutoff = (datetime.utcnow() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

    if scope == "sector":
        self_row = query_one("SELECT sector FROM companies WHERE id = ?", (code,))
        sector = self_row["sector"] if self_row else None
        if not sector:
            return empty_result("セクター情報が取得できず、セクター決算予定を返せません。")
        rows = query_all(
            """SELECT ec.expected_date, ec.fiscal_year, ec.fiscal_period, ec.confirmed,
                      c.id, c.name
               FROM earnings_calendar ec
               JOIN companies c ON ec.company_id = c.id
               WHERE c.sector = ?
                 AND ec.expected_date >= ? AND ec.expected_date <= ?
               ORDER BY ec.expected_date ASC
               LIMIT 30""",
            (sector, now_iso, cutoff),
        )
    else:
        rows = query_all(
            """SELECT ec.expected_date, ec.fiscal_year, ec.fiscal_period, ec.confirmed,
                      c.id, c.name
               FROM earnings_calendar ec
               JOIN companies c ON ec.company_id = c.id
               WHERE c.id = ?
                 AND ec.expected_date >= ?
               ORDER BY ec.expected_date ASC
               LIMIT 5""",
            (code, now_iso),
        )

    out_rows = [
        {
            "code": r["id"], "name": r["name"], "date": r["expected_date"],
            "fiscal_year": r["fiscal_year"], "fiscal_period": r["fiscal_period"],
            "confirmed": bool(r["confirmed"]),
        }
        for r in rows
    ]
    if not out_rows:
        return empty_result(f"{company_name}（{code}）の今後の決算予定は登録されていません。")

    lines = ["【決算予定】"]
    for r in out_rows:
        conf = "確定" if r["confirmed"] else "見込"
        lines.append(
            f"{r['date']} {r['code']} {r['name']} "
            f"{r['fiscal_year'] or ''}{r['fiscal_period'] or ''} ({conf})"
        )
    return {
        "summary_for_llm": "\n".join(lines),
        "widget": {"kind": "earnings_schedule", "data": {"rows": out_rows}},
        "citations": [],
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    scope = args.get("scope", "self") or "self"
    days_ahead = int(args.get("days_ahead", 60) or 60)
    return await asyncio.to_thread(_execute_sync, code, company_name, scope, days_ahead)


TOOL = RegisteredTool(
    name="fetch_earnings_calendar",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
)
