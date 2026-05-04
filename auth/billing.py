"""/api/billing/* — Stripe Checkout, Customer Portal, Subscription mirror, Webhook.

Stripe is configured via env vars (config.STRIPE_*). If keys are missing, the
module still imports and the routes return 503 with a clear "stripe_not_configured"
code — frontend can render a "Coming soon" CTA in that state.

Webhook is idempotent: writes to `webhook_events` with ON CONFLICT DO NOTHING.
Subscription mirror in `subscriptions` is the source of truth on the hot path;
deps.py reads from it on every paywalled request.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from auth.deps import require_user
from config import (
    BASE_URL,
    FRONTEND_URL,
    STRIPE_PRICE_ID_MONTHLY,
    STRIPE_PRICE_ID_YEARLY,
    STRIPE_SECRET_KEY,
    STRIPE_WEBHOOK_SECRET,
)
from pipeline.pg import get_connection

router = APIRouter(prefix="/api/billing", tags=["billing"])

stripe.api_key = STRIPE_SECRET_KEY or ""

_CONFIGURED = bool(STRIPE_SECRET_KEY and STRIPE_PRICE_ID_MONTHLY)


def _require_stripe_configured() -> None:
    if not _CONFIGURED:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "stripe_not_configured",
                "message": "決済機能は現在準備中です。しばらくお待ちください。",
            },
        )


# --- schemas ---------------------------------------------------------------


class CheckoutRequest(BaseModel):
    plan: str = "monthly"  # 'monthly' | 'yearly'


class SubscriptionOut(BaseModel):
    status: str | None = None
    price_id: str | None = None
    current_period_end: datetime | None = None
    trial_end: datetime | None = None
    cancel_at_period_end: bool = False


# --- helpers ---------------------------------------------------------------


def _ensure_stripe_customer(user: dict) -> str:
    """Idempotently create a Stripe Customer for this user; cache id on users row."""
    if user.get("stripe_customer_id"):
        return user["stripe_customer_id"]
    customer = stripe.Customer.create(
        email=user["email"],
        name=user.get("name") or None,
        metadata={"user_id": user["id"]},
    )
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET stripe_customer_id = %s, updated_at = NOW() WHERE id = %s",
                (customer.id, user["id"]),
            )
        conn.commit()
    return customer.id


def _upsert_subscription(sub: Any) -> None:
    """Mirror a Stripe subscription into our `subscriptions` table.

    `sub` is either a stripe.Subscription object or a dict (webhook payload).
    """

    def _g(key: str, default=None):
        return sub.get(key, default) if isinstance(sub, dict) else getattr(sub, key, default)

    customer_id = _g("customer")
    sub_id = _g("id")
    status = _g("status")
    cpe = _g("current_period_end")
    te = _g("trial_end")
    cape = _g("cancel_at_period_end", False)
    items = _g("items") or {}
    data = items.get("data") if isinstance(items, dict) else getattr(items, "data", [])
    price_id = None
    if data:
        first = data[0]
        price = first.get("price") if isinstance(first, dict) else getattr(first, "price", None)
        price_id = (price.get("id") if isinstance(price, dict) else getattr(price, "id", None)) if price else None

    def _ts(v):
        return datetime.fromtimestamp(v, tz=timezone.utc) if isinstance(v, (int, float)) else v

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE stripe_customer_id = %s", (customer_id,))
            row = cur.fetchone()
            if not row:
                return
            user_id = row[0]
            cur.execute(
                """INSERT INTO subscriptions
                   (id, user_id, stripe_subscription_id, status, price_id,
                    current_period_end, trial_end, cancel_at_period_end, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                   ON CONFLICT (user_id) DO UPDATE SET
                     stripe_subscription_id = EXCLUDED.stripe_subscription_id,
                     status = EXCLUDED.status,
                     price_id = EXCLUDED.price_id,
                     current_period_end = EXCLUDED.current_period_end,
                     trial_end = EXCLUDED.trial_end,
                     cancel_at_period_end = EXCLUDED.cancel_at_period_end,
                     updated_at = NOW()""",
                (
                    str(uuid4()), user_id, sub_id, status, price_id,
                    _ts(cpe), _ts(te), bool(cape),
                ),
            )
            # Mirror tier onto users table for cheap reads.
            tier = "pro" if status in ("active", "trialing") else "free"
            cur.execute(
                "UPDATE users SET tier = %s, updated_at = NOW() WHERE id = %s",
                (tier, user_id),
            )
        conn.commit()


def _price_for(plan: str) -> str:
    if plan == "yearly":
        if not STRIPE_PRICE_ID_YEARLY:
            raise HTTPException(400, {"code": "plan_unavailable"})
        return STRIPE_PRICE_ID_YEARLY
    return STRIPE_PRICE_ID_MONTHLY


# --- routes ---------------------------------------------------------------


@router.post("/checkout")
async def create_checkout(body: CheckoutRequest, user: dict = Depends(require_user)):
    _require_stripe_configured()
    customer_id = _ensure_stripe_customer(user)
    session = stripe.checkout.Session.create(
        mode="subscription",
        customer=customer_id,
        line_items=[{"price": _price_for(body.plan), "quantity": 1}],
        subscription_data={"trial_period_days": 7},
        payment_method_collection="always",
        success_url=f"{FRONTEND_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{FRONTEND_URL}/billing/cancel",
        locale="ja",
    )
    return {"url": session.url}


@router.post("/portal")
async def create_portal(user: dict = Depends(require_user)):
    _require_stripe_configured()
    if not user.get("stripe_customer_id"):
        raise HTTPException(400, {"code": "no_customer"})
    session = stripe.billing_portal.Session.create(
        customer=user["stripe_customer_id"],
        return_url=f"{FRONTEND_URL}/account",
        locale="ja",
    )
    return {"url": session.url}


@router.get("/me", response_model=SubscriptionOut)
async def my_subscription(user: dict = Depends(require_user)):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT status, price_id, current_period_end, trial_end, cancel_at_period_end
                   FROM subscriptions WHERE user_id = %s""",
                (user["id"],),
            )
            row = cur.fetchone()
    if not row:
        return SubscriptionOut()
    status, price_id, cpe, te, cape = row
    return SubscriptionOut(
        status=status,
        price_id=price_id,
        current_period_end=cpe,
        trial_end=te,
        cancel_at_period_end=bool(cape),
    )


@router.post("/webhook")
async def webhook(request: Request):
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(503, {"code": "stripe_webhook_not_configured"})
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.error.SignatureVerificationError):
        raise HTTPException(400, {"code": "invalid_signature"})

    # Idempotency — record event, bail if duplicate.
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO webhook_events (stripe_event_id, type, received_at, payload)
                   VALUES (%s, %s, NOW(), %s::jsonb)
                   ON CONFLICT (stripe_event_id) DO NOTHING""",
                (event["id"], event["type"], json.dumps(event["data"])),
            )
            duplicated = cur.rowcount == 0
        conn.commit()
    if duplicated:
        return {"received": True, "duplicate": True}

    etype = event["type"]
    obj = event["data"]["object"]

    if etype == "checkout.session.completed":
        # Link customer to user if not already. Subscription object will arrive via subsequent event.
        pass

    elif etype in ("customer.subscription.created",
                   "customer.subscription.updated",
                   "customer.subscription.deleted"):
        _upsert_subscription(obj)

    elif etype == "invoice.payment_failed":
        # Do not downgrade immediately — past_due + 3-day grace in deps._effective_tier.
        pass

    elif etype == "charge.dispute.created":
        customer_id = obj.get("customer")
        if customer_id:
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE users SET tier = 'free', role = 'disputed', updated_at = NOW() WHERE stripe_customer_id = %s",
                        (customer_id,),
                    )
                conn.commit()

    return {"received": True}
