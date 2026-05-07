"""Memory flush — extract durable facts at end-of-session and persist to
agent_memos.

Port of dexter/src/memory/flush.ts, adapted to write into our SQLite
agent_memos table (memo_type='chat_session') rather than dexter's daily
markdown files. Triggered when the chat session is meaningful enough
(>= MIN_TURNS user-assistant pairs).
"""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from datetime import datetime

from agents.data_layer.memo_store import save_memo
from agents.shared.types import MemoContent, MemoNode
from chat.agent.llm_client import call_chat


MIN_TURNS = 2  # Don't bother flushing trivially short sessions
MAX_HISTORY_CHARS = 18000  # cap before LLM call

_FLUSH_TOKEN = "NO_MEMORY_TO_FLUSH"

_FLUSH_PROMPT = (
    "あなたはチャット履歴から、将来のセッションで再利用すべき "
    "**永続的な事実・ユーザーの好み・確定的な判断** を抽出するメモエージェントです。\n\n"
    "## 抽出対象（あれば）\n"
    "- ユーザーの投資方針（長期/短期、配当重視/成長重視、リスク許容度など）\n"
    "- ユーザーの保有銘柄・ポートフォリオ言及\n"
    "- 特定銘柄に対するユーザーの強い見解（売却済・追加購入意向など）\n"
    "- ユーザーが繰り返し関心を示しているテーマ（AI、半導体、配当 etc）\n"
    "- セッション内で確定した重要な数値・事実（決算結果、開示など）\n\n"
    "## 抽出対象外\n"
    "- 一過性のニュース・株価\n"
    "- ツール結果の詳細データ（別途DBにある）\n"
    "- 雑談\n\n"
    f"出力は短い箇条書きMarkdown。何も保存すべきでない場合は **{_FLUSH_TOKEN}** とだけ出力してください。"
)


def _format_history(messages: list[dict]) -> str:
    """Render a list of OpenAI-shaped messages as a compact dialogue transcript."""
    lines: list[str] = []
    for m in messages:
        role = m.get("role")
        content = m.get("content") or ""
        if role == "user":
            lines.append(f"USER: {content}")
        elif role == "assistant":
            if content:
                lines.append(f"ASSISTANT: {content}")
        # tool / system messages skipped — too noisy
    text = "\n\n".join(lines)
    if len(text) > MAX_HISTORY_CHARS:
        text = text[-MAX_HISTORY_CHARS:]
    return text


def _count_user_turns(messages: list[dict]) -> int:
    return sum(1 for m in messages if m.get("role") == "user")


async def maybe_flush(
    *,
    code: str,
    company_name: str,
    messages: list[dict],
    model: str = "deepseek-chat",
    parent_memo_id: str | None = None,
) -> str | None:
    """Run the memory flush if the session is substantive enough.

    Returns the new memo id if a memo was saved, else None.
    Best-effort — caller should not let exceptions propagate.
    """
    if _count_user_turns(messages) < MIN_TURNS:
        return None

    history_text = _format_history(messages)
    if not history_text.strip():
        return None

    user_prompt = (
        f"対象企業: {company_name}（{code}）\n"
        f"日時: {datetime.utcnow().strftime('%Y-%m-%d')}\n\n"
        f"## チャット履歴\n{history_text}"
    )
    try:
        response = await call_chat(
            messages=[
                {"role": "system", "content": _FLUSH_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            model=model,
            max_tokens=600,
        )
    except Exception:
        return None

    text = (response.choices[0].message.content or "").strip()
    if not text or _FLUSH_TOKEN in text:
        return None

    # Pull simple bullet items as key_findings; keep the full text in raw_text.
    findings = [
        re.sub(r"^[-*•]\s*", "", line.strip())
        for line in text.splitlines()
        if line.strip().startswith(("-", "*", "•"))
    ]
    findings = [f for f in findings if f]

    memo = MemoNode(
        id=str(uuid.uuid4()),
        memo_type="chat_session",
        company_ticker=code,
        fiscal_period=None,
        content=MemoContent(
            executive_summary=findings[0] if findings else text[:240],
            key_findings=findings[:8],
            themes=[],
            open_questions=[],
            raw_text=text,
        ),
        agent_id="chat_memory_flush",
        parent_memo_id=parent_memo_id,
    )

    try:
        await asyncio.to_thread(save_memo, memo)
    except Exception:
        return None
    return memo.id
