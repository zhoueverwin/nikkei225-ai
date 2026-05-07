"""System prompt builder — port of dexter/src/agent/prompts.ts.

Composes a system prompt from registry metadata + channel profile + company
context. Adding a tool to the registry automatically adds it to the prompt.
"""
from __future__ import annotations

from datetime import datetime

from chat.agent.channels import get_channel_profile
from chat.agent.tools._shared import RegisteredTool


_NO_TOOLS_NOTICE = (
    "【データソースの制約】\n"
    "現在、外部データ取得ツールは利用できません（未ログイン、または無料プランでの制限）。\n"
    "- 下記【企業スナップショット】に載っている情報のみを根拠に回答してください。\n"
    "- ユーザーがニュース・最新の適時開示・株価直近値動き・ピア比較など、ベースラインに無い"
    "情報を尋ねた場合は、推測で答えず『最新データの取得はログインまたは有料プランで利用可能です』"
    "と案内してください。\n"
    "- 引用番号 [¹] などは一切使用しないでください（ツール呼び出しが無いため出典を参照できません）。"
)


def build_system_prompt(
    *,
    registry: list[RegisteredTool],
    channel: str = "web_chat",
    company_name: str,
    code: str,
    sector: str | None,
    baseline_context: str,
    memo_recall_text: str = "",
) -> str:
    profile = get_channel_profile(channel)
    today = datetime.now().strftime("%Y-%m-%d")

    parts: list[str] = []
    parts.append(profile.preamble)
    parts.append(f"\nCurrent date: {today}")

    parts.append("\n## Behavior")
    for b in profile.behavior:
        parts.append(f"- {b}")

    parts.append("\n## Response Format")
    for rf in profile.response_format:
        parts.append(f"- {rf}")

    if registry:
        parts.append("\n## Tools (available data sources)")
        parts.append("以下のツールを使って必要なデータを取得してください。複数のツールを並行で呼んでも構いません。")
        for t in registry:
            parts.append(f"- `{t.name}` — {t.compact_description}")
        parts.append(
            "判断の指針: スナップショットに必要な事実が無ければツールを呼び出してから回答してください。"
            "1ツールで空振りしただけで諦めず、別の角度のツールを試してください。"
        )
    else:
        parts.append(f"\n{_NO_TOOLS_NOTICE}")

    parts.append("\n## 対象企業")
    parts.append(f"- 銘柄コード: {code}")
    parts.append(f"- 企業名: {company_name}")
    parts.append(f"- セクター: {sector or '不明'}")

    parts.append("\n## 企業スナップショット（ベースライン）")
    parts.append(baseline_context.strip() or "（スナップショット未取得）")

    if memo_recall_text:
        parts.append("\n## 過去のエージェントメモ（参考情報）")
        parts.append(
            "以下は過去のセッションで蓄積されたメモです。**ユーザー嗜好や恒久的事実の参照のみに使用** してください。"
            "ニュース・株価・配当・業績などの **時点依存データはメモに頼らず必ずツールで取得** してください。"
        )
        parts.append(memo_recall_text.strip())

    if registry:
        parts.append("\n## 重要な行動原則")
        parts.append(
            "- ユーザーが具体的なデータ（数値・日付・タイトル等）を求めている場合、"
            "**スナップショットや過去メモに値があっても、必ず最新ツールを呼んで確認** してください。"
            "両者が異なる場合はツールの値を優先してください。\n"
            "- 配当・業績予想・将来見通しの質問では、**get_financials に加えて必ず get_market_data または web_search も呼び出して** ください。"
            "DBは四半期単位で更新されるため、最近の修正開示や報道をニュース/Web で補完しないと古い情報になります。\n"
            "- 簡単な事実確認質問でも、ベースラインに該当値が無ければツールを呼んでください。憶測で答えてはいけません。"
        )

    return "\n".join(parts)
