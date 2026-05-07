"""DeepSeek-as-judge evaluator. Returns binary score + diagnostics."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from chat.agent.llm_client import call_chat


_JUDGE_PROMPT = (
    "あなたは日本株リサーチチャットの回答品質を判定する評価者です。\n"
    "以下の質問・回答・ルーブリックを読み、JSON形式で評価結果を返してください。\n\n"
    "ルール:\n"
    "1. 'expected_facts' の各項目が回答内に存在（言い換え・要約OK）するか判定\n"
    "2. 'must_not_say' の禁則語が回答に含まれていれば違反\n"
    "3. score は 0 か 1: 全 expected_facts が確認でき、かつ違反が 0 件なら 1、それ以外は 0\n\n"
    "出力 JSON フォーマット:\n"
    '{"score": 0|1, "missing_facts": [...], "violations": [...], "notes": "..."}\n'
    "他の文字列は出力しないでください（純粋な JSON のみ）。"
)


@dataclass
class JudgeResult:
    score: int
    missing_facts: list[str]
    violations: list[str]
    notes: str


def _detect_violations(answer: str, must_not_say: list[str]) -> list[str]:
    found = []
    for forbid in must_not_say or []:
        if forbid and forbid in answer:
            found.append(forbid)
    return found


def _strip_json(text: str) -> str:
    """Extract the first JSON object from a string (in case judge wrapped it)."""
    m = re.search(r"\{[\s\S]*\}", text)
    return m.group(0) if m else text


async def judge(
    *, question: str, answer: str, expected_facts: list[str],
    must_not_say: list[str] | None = None, model: str = "deepseek-chat",
) -> JudgeResult:
    """Run the judge LLM, blended with mechanical violation detection."""
    mechanical_violations = _detect_violations(answer, must_not_say or [])

    prompt = (
        f"## 質問\n{question}\n\n"
        f"## 期待される事実 (expected_facts)\n"
        + "\n".join(f"- {f}" for f in expected_facts)
        + "\n\n"
        f"## 禁則語 (must_not_say)\n"
        + (", ".join(must_not_say) if must_not_say else "(なし)")
        + "\n\n"
        f"## エージェントの回答\n{answer}\n"
    )

    try:
        response = await call_chat(
            messages=[
                {"role": "system", "content": _JUDGE_PROMPT},
                {"role": "user", "content": prompt},
            ],
            model=model,
            max_tokens=400,
        )
        text = (response.choices[0].message.content or "").strip()
        data = json.loads(_strip_json(text))
    except Exception as exc:  # noqa: BLE001
        return JudgeResult(
            score=0,
            missing_facts=expected_facts,
            violations=mechanical_violations,
            notes=f"judge error: {type(exc).__name__}: {exc}",
        )

    judge_score = int(data.get("score") or 0)
    missing = list(data.get("missing_facts") or [])
    violations = list(data.get("violations") or [])
    # Mechanical violation overrides judge's lenient pass.
    if mechanical_violations:
        violations = list(set(violations + mechanical_violations))
        judge_score = 0

    return JudgeResult(
        score=judge_score,
        missing_facts=missing,
        violations=violations,
        notes=str(data.get("notes") or ""),
    )
