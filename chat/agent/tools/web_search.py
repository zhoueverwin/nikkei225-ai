"""Exa web search — the one external API call we keep, for general market context."""
from __future__ import annotations

import httpx

from chat.agent.tools._shared import RegisteredTool, ToolResult, cite, empty_result
import config


INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Free-form web search query (English or Japanese).",
        },
        "num_results": {
            "type": "integer", "minimum": 1, "maximum": 10, "default": 5,
        },
    },
    "required": ["query"],
}

DESCRIPTION = (
    "Web全体を検索します（Exa）。社内DBに無い一般的な市場・業界・第三者情報を"
    "取得するときに使用してください。例: アナリストのコメント、業界トレンド、"
    "国際情勢の影響、競合他社の動向。日本語/英語どちらの検索クエリも可。"
)
COMPACT_DESCRIPTION = "Web検索（社内DBに無い市場/業界/第三者情報）"


_EXA_URL = "https://api.exa.ai/search"


async def execute(code: str, company_name: str, args: dict, cid_start: int) -> ToolResult:
    query = (args.get("query") or "").strip()
    if not query:
        return empty_result("Web検索クエリが空です。")

    num = max(1, min(int(args.get("num_results", 5) or 5), 10))

    api_key = config.EXA_API_KEY
    if not api_key:
        return empty_result("Exa APIキーが未設定です。")

    payload = {
        "query": query,
        "numResults": num,
        "type": "auto",
        "contents": {"text": {"maxCharacters": 600}},
    }
    headers = {"x-api-key": api_key, "content-type": "application/json"}

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(_EXA_URL, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return empty_result(f"Web検索に失敗しました: {type(exc).__name__}")

    results = data.get("results") or []
    if not results:
        return empty_result(f"Web検索『{query}』の結果は見つかりませんでした。")

    citations: list[dict] = []
    rows: list[dict] = []
    for idx, r in enumerate(results[:num]):
        cid = cid_start + idx
        title = r.get("title") or r.get("url") or ""
        url = r.get("url") or ""
        date = r.get("publishedDate") or r.get("published_date")
        text = (r.get("text") or "").strip()
        snippet = text[:300] + ("…" if len(text) > 300 else "")
        citations.append(cite(
            cid, source_type="web", title=title, url=url, pdf_url=None, date=date,
        ))
        rows.append({
            "id": cid, "title": title, "url": url,
            "date": (date or "")[:10], "snippet": snippet,
            "source": "Web",
        })

    lines = [f"【Web検索『{query}』 {len(rows)}件】"]
    for r in rows:
        lines.append(f"[{r['id']}] {r['date']} {r['title']}")
        if r["snippet"]:
            lines.append(f"    {r['snippet']}")

    return {
        "summary_for_llm": "\n".join(lines),
        "widget": {"kind": "news_list", "data": {"rows": rows}},
        "citations": citations,
    }


TOOL = RegisteredTool(
    name="web_search",
    description=DESCRIPTION,
    compact_description=COMPACT_DESCRIPTION,
    input_schema=INPUT_SCHEMA,
    execute=execute,
    concurrency_safe=True,
    issues_citations=True,
)
