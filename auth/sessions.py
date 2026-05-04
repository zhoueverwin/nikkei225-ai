"""Server-side sessions stored in Postgres, delivered via httpOnly cookie.

Cookie name is `n225_sid`. Value is a 64-byte URL-safe random token (the session id).
We never expose user_id in the cookie — lookups go through `sessions` table.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Request, Response

from config import (
    SESSION_COOKIE_DOMAIN,
    SESSION_COOKIE_NAME,
    SESSION_COOKIE_SECURE,
    SESSION_TTL_DAYS,
)
from pipeline.pg import get_connection


def _new_token() -> str:
    return secrets.token_urlsafe(48)  # ~64 chars


def create_session(
    user_id: str,
    user_agent: str | None = None,
    ip: str | None = None,
) -> str:
    token = _new_token()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_TTL_DAYS)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO sessions (id, user_id, created_at, expires_at, user_agent, ip)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (token, user_id, now, expires, user_agent, ip),
            )
        conn.commit()
    return token


def lookup_session(token: str) -> Optional[dict]:
    """Return {user_id, expires_at} if session is valid; else None."""
    if not token:
        return None
    now = datetime.now(timezone.utc)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT user_id, expires_at, revoked_at
                   FROM sessions WHERE id = %s""",
                (token,),
            )
            row = cur.fetchone()
    if not row:
        return None
    user_id, expires_at, revoked_at = row
    if revoked_at is not None:
        return None
    if expires_at is not None and expires_at < now:
        return None
    return {"user_id": user_id, "expires_at": expires_at}


def revoke_session(token: str) -> None:
    if not token:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE sessions SET revoked_at = NOW() WHERE id = %s AND revoked_at IS NULL",
                (token,),
            )
        conn.commit()


def revoke_all_sessions(user_id: str) -> None:
    """Used on password change or account lockdown."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE sessions SET revoked_at = NOW() WHERE user_id = %s AND revoked_at IS NULL",
                (user_id,),
            )
        conn.commit()


# --- Cookie plumbing -------------------------------------------------------


def set_session_cookie(response: Response, token: str) -> None:
    kwargs = dict(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_DAYS * 24 * 3600,
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    if SESSION_COOKIE_DOMAIN:
        kwargs["domain"] = SESSION_COOKIE_DOMAIN
    response.set_cookie(**kwargs)


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        domain=SESSION_COOKIE_DOMAIN or None,
    )


def read_session_cookie(request: Request) -> str | None:
    return request.cookies.get(SESSION_COOKIE_NAME)
