"""News fetcher — Google News + Yahoo JP + RSS, via pipeline.news."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from chat.agent.tools._shared import RegisteredTool, ToolResult, cite, empty_result
from pipeline.news import get_company_news


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "days": {
            "type": "integer", "minimum": 1, "maximum": 30, "default": 7,
            "description": "How many days back to look. Default 7.",
        },
        "limit": {
            "type": "integer", "minimum": 1, "maximum": 15, "default": 8,
            "description": "Max number of news items. Default 8.",
        },
    },
}

DESCRIPTION = (
    "直近の企業ニュース（Google News + Yahoo Finance JP + 日本経済系RSS）を"
    "取得します。ユーザーが最近の動向、話題、ニュース、記事について質問した"
    "ときに使用してください。タイトル・媒体・日付・リンクを返します。"
)
COMPACT_DESCRIPTION = "直近のニュース記事（外部の話題・市場の材料）"


def _parse(d: str | None) -> datetime | None:
    if not d:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(d[:19], fmt)
        except ValueError:
            continue
    return None


def _execute_sync(code: str, company_name: str, days: int, limit: int, cid_start: int) -> ToolResult:
    items = get_company_news(code, company_name, limit=limit * 2)
    cutoff = datetime.utcnow() - timedelta(days=max(1, min(days, 30)))

    filtered = []
    for it in items:
        pub = _parse(it.get("publishedAt"))
        if pub is None or pub >= cutoff:
            filtered.append(it)
        if len(filtered) >= limit:
            break

    citations: list[dict] = []
    rows: list[dict] = []
    for idx, it in enumerate(filtered):
        cid = cid_start + idx
        citations.append(cite(
            cid,
            source_type=it.get("sourceType", "news"),
            title=it.get("title", ""),
            url=it.get("link", ""),
            pdf_url=None,
            date=it.get("publishedAt"),
        ))
        rows.append({
            "id": cid,
            "title": it.get("title", ""),
            "source": it.get("source", ""),
            "date": (it.get("publishedAt") or "")[:10],
            "url": it.get("link", ""),
            "snippet": it.get("snippet", ""),
        })

    if not rows:
        return empty_result(
            f"{company_name}（{code}）の直近{days}日のニュースは見つかりませんでした。"
        )

    lines = [f"【{company_name}（{code}）直近{days}日のニュース {len(rows)}件】"]
    for r in rows:
        lines.append(f"[{r['id']}] {r['date']} {r['source']} — {r['title']}")
    return {
        "summary_for_llm": "\n".join(lines),
        "widget": {"kind": "news_list", "data": {"rows": rows}},
        "citations": citations,
    }


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    days = int(args.get("days", 7) or 7)
    limit = int(args.get("limit", 8) or 8)
    return await asyncio.to_thread(_execute_sync, code, company_name, days, limit, cid_start)


TOOL = RegisteredTool(
    name="fetch_news",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
    issues_citations=True,
)
