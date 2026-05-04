"""FastAPI dependencies for auth, tier gating, and quota enforcement.

Usage:
    from auth.deps import require_user, require_admin, require_tier, enforce_quota

    @app.get("/api/watchlist")
    async def watchlist(user: dict = Depends(require_user)):
        ...

    @app.post("/api/agents/deep-research/{code}/generate")
    async def generate(
        code: str,
        user: dict = Depends(require_tier("trial")),
        _quota: None = Depends(enforce_quota("deep_research")),
    ):
        ...
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request

from auth.sessions import lookup_session, read_session_cookie
from auth.tiers import TIER_LIMITS, QuotaKind, Tier, tier_at_least
from pipeline.pg import get_connection


# --- user loaders ----------------------------------------------------------


def _load_user(user_id: str) -> Optional[dict]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, email, name, tier, role, stripe_customer_id,
                          email_verified_at, auth_provider
                   FROM users WHERE id = %s""",
                (user_id,),
            )
            row = cur.fetchone()
    if not row:
        return None
    cols = [
        "id", "email", "name", "tier", "role", "stripe_customer_id",
        "email_verified_at", "auth_provider",
    ]
    return dict(zip(cols, row))


def get_current_user(request: Request) -> Optional[dict]:
    """Optional — returns None if no valid session. Never raises."""
    token = read_session_cookie(request)
    if not token:
        return None
    sess = lookup_session(token)
    if not sess:
        return None
    return _load_user(sess["user_id"])


def require_user(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        raise HTTPException(
            status_code=401,
            detail={"code": "login_required", "message": "ログインが必要です"},
        )
    return user


def require_admin(request: Request) -> dict:
    user = require_user(request)
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=403,
            detail={"code": "admin_required", "message": "管理者権限が必要です"},
        )
    return user


# --- tier / subscription ----------------------------------------------------


def _effective_tier(user: dict) -> Tier:
    """Resolve the user's *current* tier from their subscription mirror.

    Precedence: subscriptions.status (trialing|active → pro; past_due with ≤3d grace
    → pro; else fall through to users.tier which is 'free' by default).
    """
    stored: Tier = user.get("tier") or "free"  # type: ignore[assignment]
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT status, current_period_end, trial_end
                   FROM subscriptions WHERE user_id = %s""",
                (user["id"],),
            )
            row = cur.fetchone()
    if not row:
        return stored
    status, cpe, trial_end = row
    now = datetime.now(timezone.utc)
    if status in ("trialing", "active"):
        return "pro" if status == "active" else "trial"
    if status == "past_due" and cpe is not None:
        # 3-day grace after period end
        if (now - cpe).days <= 3:
            return "pro"
    return "free"


def require_tier(min_tier: Tier) -> Callable[[Request], dict]:
    """Dependency factory. Returns a dependency that raises 402 if tier too low."""

    def _dep(request: Request) -> dict:
        user = get_current_user(request)
        if not user:
            # anon — check if 'anon' itself satisfies (rare)
            if tier_at_least("anon", min_tier):
                return {"id": None, "tier": "anon", "role": None, "email": None}
            raise HTTPException(
                status_code=401,
                detail={"code": "login_required", "message": "ログインが必要です"},
            )
        effective = _effective_tier(user)
        user["_effective_tier"] = effective
        if not tier_at_least(effective, min_tier):
            raise HTTPException(
                status_code=402,
                detail={
                    "code": "payment_required",
                    "message": "このコンテンツの閲覧にはサブスクリプションが必要です",
                    "required_tier": min_tier,
                    "current_tier": effective,
                },
            )
        return user

    return _dep


# --- quota enforcement -----------------------------------------------------


def _tier_for_quota(request: Request) -> tuple[Tier, str | None]:
    user = get_current_user(request)
    if not user:
        return "anon", None
    return _effective_tier(user), user["id"]


def enforce_quota(kind: QuotaKind) -> Callable[[Request], None]:
    """Dependency factory. Raises 429 if user has exceeded their tier's window quota."""

    def _dep(request: Request) -> None:
        tier, user_id = _tier_for_quota(request)
        window = TIER_LIMITS[tier][kind]
        if window.unlimited():
            return
        if window.limit == 0:
            raise HTTPException(
                status_code=402,
                detail={
                    "code": "payment_required",
                    "message": "この機能はサブスクリプション限定です",
                    "kind": kind,
                    "current_tier": tier,
                },
            )
        # Count usage in window.
        with get_connection() as conn:
            with conn.cursor() as cur:
                if user_id:
                    cur.execute(
                        f"""SELECT count(*) FROM usage_events
                            WHERE user_id = %s AND kind = %s
                              AND created_at > NOW() - INTERVAL %s""",
                        (user_id, kind, window.window),
                    )
                else:
                    ip = request.client.host if request.client else None
                    cur.execute(
                        f"""SELECT count(*) FROM usage_events
                            WHERE user_id IS NULL AND kind = %s
                              AND metadata->>'ip' = %s
                              AND created_at > NOW() - INTERVAL %s""",
                        (kind, ip, window.window),
                    )
                used = cur.fetchone()[0]
        if used >= window.limit:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "quota_exceeded",
                    "message": "本日の利用回数上限に達しました",
                    "kind": kind,
                    "limit": window.limit,
                    "window": window.window,
                    "current_tier": tier,
                },
            )
        return

    return _dep


def record_usage(user_id: str | None, kind: QuotaKind, resource_id: str | None = None,
                 metadata: dict | None = None) -> None:
    import json as _json
    from uuid import uuid4

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO usage_events (id, user_id, kind, resource_id, metadata, created_at)
                   VALUES (%s, %s, %s, %s, %s::jsonb, NOW())""",
                (str(uuid4()), user_id, kind, resource_id,
                 _json.dumps(metadata or {}, ensure_ascii=False)),
            )
        conn.commit()
