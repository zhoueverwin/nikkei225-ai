"""
Memo store — SQLite-backed storage for agent memos with BM25 search.

Uses the ``agent_memos`` table (created by AGENT_BUILD_PLAN.md setup).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Ensure project root is on sys.path for pipeline imports
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from pipeline.db import get_connection

from agents.shared.types import MemoContent, MemoNode


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------

def save_memo(memo: MemoNode) -> str:
    """Insert a MemoNode into the agent_memos table.

    The ``content`` field is serialised as JSON (MemoContent model).

    Args:
        memo: Fully populated MemoNode.

    Returns:
        The memo id.
    """
    conn = get_connection()
    try:
        content_json = memo.content.model_dump_json()
        conn.execute(
            """INSERT INTO agent_memos
               (id, memo_type, company_id, fiscal_period, content, parent_memo_id, agent_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                memo.id,
                memo.memo_type,
                memo.company_ticker,
                memo.fiscal_period,
                content_json,
                memo.parent_memo_id,
                memo.agent_id,
                memo.generated_at.strftime("%Y-%m-%dT%H:%M:%S"),
            ),
        )
        conn.commit()
        return memo.id
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

def _row_to_memo(row: dict) -> MemoNode:
    """Convert a raw agent_memos row dict to a MemoNode."""
    content_data = json.loads(row["content"])
    content = MemoContent(**content_data)
    return MemoNode(
        id=row["id"],
        memo_type=row["memo_type"],
        company_ticker=row.get("company_id"),
        fiscal_period=row.get("fiscal_period"),
        content=content,
        generated_at=row.get("created_at", ""),
        agent_id=row.get("agent_id", ""),
        parent_memo_id=row.get("parent_memo_id"),
    )


def get_memos_for_company(
    code: str,
    memo_type: str | None = None,
    limit: int = 20,
) -> list[MemoNode]:
    """Retrieve memos for a given company, optionally filtered by type.

    Args:
        code: Company ticker (e.g. "9984").
        memo_type: Optional memo_type filter (e.g. "rapid_rating").
        limit: Maximum results.

    Returns:
        List of MemoNode objects ordered by created_at DESC.
    """
    conn = get_connection()
    try:
        if memo_type:
            rows = conn.execute(
                """SELECT * FROM agent_memos
                   WHERE company_id = ? AND memo_type = ?
                   ORDER BY created_at DESC LIMIT ?""",
                (code, memo_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT * FROM agent_memos
                   WHERE company_id = ?
                   ORDER BY created_at DESC LIMIT ?""",
                (code, limit),
            ).fetchall()
        return [_row_to_memo(dict(r)) for r in rows]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# BM25 search
# ---------------------------------------------------------------------------

def search_memos(
    query: str,
    company: str | None = None,
    k: int = 5,
) -> list[MemoNode]:
    """BM25 search over memo content text.

    Tokenises all memos' raw_text by whitespace, builds a BM25Okapi index,
    and returns the top-k results.

    Args:
        query: Free-text search query.
        company: Optional company ticker to pre-filter memos.
        k: Number of results to return.

    Returns:
        Top-k MemoNode objects ranked by BM25 score.
    """
    from rank_bm25 import BM25Okapi

    conn = get_connection()
    try:
        if company:
            rows = conn.execute(
                "SELECT * FROM agent_memos WHERE company_id = ? ORDER BY created_at DESC",
                (company,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_memos ORDER BY created_at DESC"
            ).fetchall()

        if not rows:
            return []

        memos: list[MemoNode] = []
        corpus: list[list[str]] = []

        for row in rows:
            memo = _row_to_memo(dict(row))
            memos.append(memo)
            # Build searchable text from all content fields
            text_parts = [
                memo.content.executive_summary,
                memo.content.raw_text,
                " ".join(memo.content.key_findings),
                " ".join(memo.content.themes),
            ]
            tokens = " ".join(text_parts).split()
            corpus.append(tokens)

        # Build BM25 index and query
        bm25 = BM25Okapi(corpus)
        query_tokens = query.split()
        scores = bm25.get_scores(query_tokens)

        # Rank and return top-k
        scored = sorted(
            zip(scores, memos),
            key=lambda x: x[0],
            reverse=True,
        )
        return [memo for _score, memo in scored[:k]]
    finally:
        conn.close()
