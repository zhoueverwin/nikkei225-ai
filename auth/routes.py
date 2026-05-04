"""/api/auth/* routes: signup, login, logout, me, email verification, password reset."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field

from auth.deps import get_current_user, require_user
from auth.email import send_password_reset_email, send_verification_email
from auth.password import hash_password, verify_password
from auth.sessions import (
    clear_session_cookie,
    create_session,
    read_session_cookie,
    revoke_all_sessions,
    revoke_session,
    set_session_cookie,
)
from auth.tokens import (
    make_email_verify_token,
    make_password_reset_token,
    parse_email_verify_token,
    parse_password_reset_token,
)
from chat.threads import claim_anon_threads, read_anon_session
from pipeline.pg import get_connection

router = APIRouter(prefix="/api/auth", tags=["auth"])


# --- schemas ---------------------------------------------------------------


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class ForgotRequest(BaseModel):
    email: EmailStr


class ResetRequest(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=200)


class UserOut(BaseModel):
    id: str
    email: str
    name: str | None = None
    tier: str
    role: str
    email_verified: bool
    auth_provider: str


def _user_to_out(user: dict) -> UserOut:
    return UserOut(
        id=user["id"],
        email=user["email"],
        name=user.get("name"),
        tier=user.get("tier") or "free",
        role=user.get("role") or "user",
        email_verified=user.get("email_verified_at") is not None,
        auth_provider=user.get("auth_provider") or "password",
    )


# --- helpers --------------------------------------------------------------


_EMAIL_RX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    ip = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    return ip, ua


# --- routes ---------------------------------------------------------------


@router.post("/signup", status_code=201)
async def signup(body: SignupRequest, request: Request, response: Response):
    email = _normalize_email(body.email)
    if not _EMAIL_RX.match(email):
        raise HTTPException(400, {"code": "invalid_email"})

    uid = str(uuid4())
    pwd_hash = hash_password(body.password)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE LOWER(email) = %s", (email,))
            if cur.fetchone():
                raise HTTPException(409, {"code": "email_taken"})
            cur.execute(
                """INSERT INTO users (id, email, name, tier, role, auth_provider, password_hash)
                   VALUES (%s, %s, %s, 'free', 'user', 'password', %s)""",
                (uid, email, body.name, pwd_hash),
            )
        conn.commit()

    # Email verification
    token = make_email_verify_token(uid)
    expires = datetime.now(timezone.utc) + timedelta(hours=24)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO email_verifications (token, user_id, expires_at) VALUES (%s, %s, %s)",
                (token, uid, expires),
            )
        conn.commit()
    send_verification_email(email, token)

    # Auto-login: create session so the user lands logged-in.
    ip, ua = _client_meta(request)
    sid = create_session(uid, user_agent=ua, ip=ip)
    set_session_cookie(response, sid)

    # Carry their anon chat threads over so they don't lose conversation
    # context created before they signed up.
    anon = read_anon_session(request)
    claimed = claim_anon_threads(anon_session=anon, user_id=uid) if anon else 0

    return {"ok": True, "user_id": uid, "email": email, "claimed_threads": claimed}


@router.post("/login")
async def login(body: LoginRequest, request: Request, response: Response):
    email = _normalize_email(body.email)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, password_hash FROM users
                   WHERE LOWER(email) = %s""",
                (email,),
            )
            row = cur.fetchone()
    if not row:
        raise HTTPException(401, {"code": "invalid_credentials"})
    uid, pwd_hash = row
    if not verify_password(body.password, pwd_hash):
        raise HTTPException(401, {"code": "invalid_credentials"})

    ip, ua = _client_meta(request)
    sid = create_session(uid, user_agent=ua, ip=ip)
    set_session_cookie(response, sid)

    # Re-key any anon-cookie chat threads to this user so their prior
    # conversation survives the login boundary.
    anon = read_anon_session(request)
    claimed = claim_anon_threads(anon_session=anon, user_id=uid) if anon else 0

    return {"ok": True, "claimed_threads": claimed}


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = read_session_cookie(request)
    if token:
        revoke_session(token)
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut | None)
async def me(request: Request):
    user = get_current_user(request)
    if not user:
        return None
    return _user_to_out(user)


@router.get("/verify")
async def verify_email(token: str):
    uid = parse_email_verify_token(token)
    if not uid:
        raise HTTPException(400, {"code": "invalid_or_expired_token"})
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT consumed_at FROM email_verifications
                   WHERE token = %s AND user_id = %s""",
                (token, uid),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(400, {"code": "invalid_or_expired_token"})
            if row[0] is not None:
                return {"ok": True, "already_verified": True}
            cur.execute(
                "UPDATE email_verifications SET consumed_at = NOW() WHERE token = %s",
                (token,),
            )
            cur.execute(
                "UPDATE users SET email_verified_at = NOW() WHERE id = %s",
                (uid,),
            )
        conn.commit()
    return {"ok": True}


@router.post("/forgot")
async def forgot_password(body: ForgotRequest):
    email = _normalize_email(body.email)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE LOWER(email) = %s", (email,))
            row = cur.fetchone()
    # Always succeed to avoid account enumeration.
    if not row:
        return {"ok": True}
    uid = row[0]
    token = make_password_reset_token(uid)
    expires = datetime.now(timezone.utc) + timedelta(hours=1)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO password_resets (token, user_id, expires_at) VALUES (%s, %s, %s)",
                (token, uid, expires),
            )
        conn.commit()
    send_password_reset_email(email, token)
    return {"ok": True}


@router.post("/reset")
async def reset_password(body: ResetRequest):
    uid = parse_password_reset_token(body.token)
    if not uid:
        raise HTTPException(400, {"code": "invalid_or_expired_token"})

    new_hash = hash_password(body.password)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT consumed_at FROM password_resets
                   WHERE token = %s AND user_id = %s""",
                (body.token, uid),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(400, {"code": "invalid_or_expired_token"})
            if row[0] is not None:
                raise HTTPException(400, {"code": "token_already_used"})
            cur.execute(
                "UPDATE password_resets SET consumed_at = NOW() WHERE token = %s",
                (body.token,),
            )
            cur.execute(
                "UPDATE users SET password_hash = %s, updated_at = NOW() WHERE id = %s",
                (new_hash, uid),
            )
        conn.commit()

    # Revoke all sessions so other devices are logged out.
    revoke_all_sessions(uid)
    return {"ok": True}
