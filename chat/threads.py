"""Chat thread + message persistence.

Schema is in pipeline/migrations/versions/003_chat_history.py. Tables live in
Postgres alongside users/sessions, so a thread can join naturally with the
authenticated owner.

A thread is owned by *either* a user_id (logged in) or an anon_session
(anonymous cookie). Threads never silently swap owners — on login we run a
one-shot claim that re-keys an anon's threads to their new user_id. That claim
logic lives here (`claim_anon_threads`).
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import Request, Response
from psycopg.types.json import Json

from pipeline.pg import get_connection

ANON_CHAT_COOKIE = "n225_chat_anon"
ANON_COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days


# ---------------------------------------------------------------------------
# Anon session cookie
# ---------------------------------------------------------------------------

def read_anon_session(request: Request) -> str | None:
    return request.cookies.get(ANON_CHAT_COOKIE)


def ensure_anon_session(request: Request, response: Response) -> str:
    """Read-or-create the anon cookie. Writes a new cookie on response when
    one wasn't present."""
    existing = read_anon_session(request)
    if existing:
        return existing
    token = secrets.token_urlsafe(24)
    response.set_cookie(
        key=ANON_CHAT_COOKIE,
        value=token,
        max_age=ANON_COOKIE_MAX_AGE,
        httponly=True,
        secure=False,  # Dev-friendly; set from config in production.
        samesite="lax",
        path="/",
    )
    return token


# ---------------------------------------------------------------------------
# Thread CRUD
# ---------------------------------------------------------------------------

def _thread_row_to_dict(row: tuple) -> dict:
    cols = [
        "id", "user_id", "anon_session", "code", "title",
        "created_at", "updated_at", "last_message_at", "archived_at",
    ]
    d = dict(zip(cols, row))
    for k in ("created_at", "updated_at", "last_message_at", "archived_at"):
        if isinstance(d[k], datetime):
            d[k] = d[k].astimezone(timezone.utc).isoformat()
    return d


def create_thread(*, code: str, user_id: str | None, anon_session: str | None,
                  title: str | None = None) -> dict:
    assert (user_id is None) != (anon_session is None), \
        "thread owner must be exactly one of user_id or anon_session"
    thread_id = str(uuid4())
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chat_threads
                   (id, user_id, anon_session, code, title)
                   VALUES (%s, %s, %s, %s, %s)
                   RETURNING id, user_id, anon_session, code, title,
                             created_at, updated_at, last_message_at, archived_at""",
                (thread_id, user_id, anon_session, code, title),
            )
            row = cur.fetchone()
        conn.commit()
    return _thread_row_to_dict(row)


def list_threads(*, code: str | None, user_id: str | None, anon_session: str | None,
                 limit: int = 20) -> list[dict]:
    where = ["archived_at IS NULL"]
    params: list[Any] = []
    if user_id:
        where.append("user_id = %s")
        params.append(user_id)
    elif anon_session:
        where.append("anon_session = %s")
        params.append(anon_session)
    else:
        return []
    if code:
        where.append("code = %s")
        params.append(code)
    params.append(limit)
    sql = f"""SELECT id, user_id, anon_session, code, title,
                     created_at, updated_at, last_message_at, archived_at
              FROM chat_threads
              WHERE {' AND '.join(where)}
              ORDER BY updated_at DESC
              LIMIT %s"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
    return [_thread_row_to_dict(r) for r in rows]


def get_thread(thread_id: str) -> dict | None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, user_id, anon_session, code, title,
                          created_at, updated_at, last_message_at, archived_at
                   FROM chat_threads WHERE id = %s""",
                (thread_id,),
            )
            row = cur.fetchone()
    return _thread_row_to_dict(row) if row else None


def assert_thread_owner(thread: dict, *, user_id: str | None,
                        anon_session: str | None) -> bool:
    """Return True iff the caller is allowed to read/write this thread."""
    if user_id and thread["user_id"] == user_id:
        return True
    if anon_session and thread["anon_session"] == anon_session:
        return True
    return False


def rename_thread(thread_id: str, title: str) -> None:
    title = (title or "").strip()[:64]
    if not title:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE chat_threads SET title = %s, updated_at = NOW()
                   WHERE id = %s AND archived_at IS NULL""",
                (title, thread_id),
            )
        conn.commit()


def archive_thread(thread_id: str) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE chat_threads SET archived_at = NOW() WHERE id = %s",
                (thread_id,),
            )
        conn.commit()


def bump_thread(thread_id: str) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE chat_threads
                   SET updated_at = NOW(), last_message_at = NOW()
                   WHERE id = %s""",
                (thread_id,),
            )
        conn.commit()


def claim_anon_threads(*, anon_session: str, user_id: str) -> int:
    """On login, migrate an anon cookie's threads to the authenticated user.

    Idempotent — safe to call on every login. Returns count of reassigned
    threads so the UI can surface a banner.
    """
    if not anon_session or not user_id:
        return 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE chat_threads
                   SET user_id = %s, anon_session = NULL, updated_at = NOW()
                   WHERE anon_session = %s AND user_id IS NULL""",
                (user_id, anon_session),
            )
            moved = cur.rowcount
        conn.commit()
    return moved or 0


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

def list_messages(thread_id: str, *, before: str | None = None,
                  limit: int = 50) -> list[dict]:
    params: list[Any] = [thread_id]
    clause = ""
    if before:
        clause = "AND created_at < %s"
        params.append(before)
    params.append(limit)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""SELECT id, role, content, blocks, token_count, model, created_at
                    FROM chat_messages
                    WHERE thread_id = %s {clause}
                    ORDER BY created_at ASC
                    LIMIT %s""",
                tuple(params),
            )
            rows = cur.fetchall()
    out = []
    for r in rows:
        created = r[6]
        out.append({
            "id": r[0],
            "role": r[1],
            "content": r[2] or "",
            "blocks": r[3] or [],
            "token_count": r[4],
            "model": r[5],
            "created_at": created.astimezone(timezone.utc).isoformat() if isinstance(created, datetime) else created,
        })
    return out


def insert_message(*, thread_id: str, role: str, content: str,
                   blocks: list[dict] | None = None,
                   token_count: int | None = None,
                   model: str | None = None) -> dict:
    assert role in ("user", "assistant", "system")
    mid = str(uuid4())
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO chat_messages
                   (id, thread_id, role, content, blocks, token_count, model)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   RETURNING created_at""",
                (mid, thread_id, role, content, Json(blocks or []), token_count, model),
            )
            created = cur.fetchone()[0]
            cur.execute(
                """UPDATE chat_threads
                   SET updated_at = NOW(), last_message_at = NOW()
                   WHERE id = %s""",
                (thread_id,),
            )
        conn.commit()
    return {
        "id": mid,
        "thread_id": thread_id,
        "role": role,
        "content": content,
        "blocks": blocks or [],
        "token_count": token_count,
        "model": model,
        "created_at": created.astimezone(timezone.utc).isoformat()
            if isinstance(created, datetime) else str(created),
    }


def recent_messages_for_prompt(thread_id: str, *, max_chars: int = 20_000) -> list[dict]:
    """Return the tail of a thread as Anthropic-shaped messages.

    We send only `role`/`content` — tool-use blocks from prior turns are left
    out intentionally (the caller re-runs tools each turn for the current
    user question; prior tool results are encoded in the assistant's final
    prose that Claude already wrote).
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT role, content FROM chat_messages
                   WHERE thread_id = %s AND role IN ('user','assistant')
                     AND content IS NOT NULL AND content != ''
                   ORDER BY created_at DESC LIMIT 20""",
                (thread_id,),
            )
            rows = cur.fetchall()
    total = 0
    kept: list[dict] = []
    for role, content in rows:
        c = content or ""
        if total + len(c) > max_chars:
            break
        kept.append({"role": role, "content": c})
        total += len(c)
    kept.reverse()
    return kept
