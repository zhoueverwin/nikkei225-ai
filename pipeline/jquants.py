"""
J-Quants API client (JPX official market data API).

Free plan: 4 years of historical daily prices for all listed Japanese stocks.
Registration: https://jpx-jquants.com/

Auth flow (2-step):
  1. POST /v1/token/auth_user (mailaddress + password) → refreshToken (1 week TTL)
  2. POST /v1/token/auth_refresh (refreshToken) → idToken (24 hour TTL)

Then use Authorization: Bearer {idToken} for all data requests.
"""

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import requests

from config import JQUANTS_MAIL_ADDRESS, JQUANTS_PASSWORD, BASE_DIR
try:
    from config import JQUANTS_REFRESH_TOKEN
except ImportError:
    JQUANTS_REFRESH_TOKEN = ""

API_BASE = "https://api.jquants.com/v1"
TOKEN_CACHE_PATH = BASE_DIR / "data" / ".jquants_tokens.json"


def _load_tokens() -> dict:
    if TOKEN_CACHE_PATH.exists():
        try:
            return json.loads(TOKEN_CACHE_PATH.read_text())
        except Exception:
            return {}
    return {}


def _save_tokens(data: dict):
    TOKEN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_CACHE_PATH.write_text(json.dumps(data))


def _get_refresh_token() -> Optional[str]:
    """Step 1: Get refreshToken using email + password (valid 1 week).

    If JQUANTS_REFRESH_TOKEN is set in config, use it directly (skip auth_user).
    """
    # Prefer pre-configured refresh token (no email/password needed)
    if JQUANTS_REFRESH_TOKEN:
        return JQUANTS_REFRESH_TOKEN

    if not JQUANTS_MAIL_ADDRESS or not JQUANTS_PASSWORD:
        return None

    cache = _load_tokens()
    rt = cache.get("refreshToken")
    rt_expires = cache.get("refreshTokenExpires", 0)

    if rt and rt_expires > time.time() + 3600:  # at least 1hr remaining
        return rt

    resp = requests.post(
        f"{API_BASE}/token/auth_user",
        json={"mailaddress": JQUANTS_MAIL_ADDRESS, "password": JQUANTS_PASSWORD},
        timeout=15,
    )
    if resp.status_code != 200:
        print(f"  J-Quants auth_user failed: {resp.status_code} {resp.text[:200]}")
        return None

    rt = resp.json().get("refreshToken")
    if rt:
        cache["refreshToken"] = rt
        cache["refreshTokenExpires"] = time.time() + 7 * 86400 - 3600  # 1 week minus 1hr buffer
        _save_tokens(cache)
    return rt


def _get_id_token() -> Optional[str]:
    """Step 2: Get idToken (valid 24 hours) using refreshToken."""
    cache = _load_tokens()
    it = cache.get("idToken")
    it_expires = cache.get("idTokenExpires", 0)

    if it and it_expires > time.time() + 60:  # at least 1 min remaining
        return it

    rt = _get_refresh_token()
    if not rt:
        return None

    resp = requests.post(
        f"{API_BASE}/token/auth_refresh",
        params={"refreshtoken": rt},
        timeout=15,
    )
    if resp.status_code != 200:
        print(f"  J-Quants auth_refresh failed: {resp.status_code} {resp.text[:200]}")
        return None

    it = resp.json().get("idToken")
    if it:
        cache["idToken"] = it
        cache["idTokenExpires"] = time.time() + 24 * 3600 - 300  # 24hr minus 5min buffer
        _save_tokens(cache)
    return it


def is_configured() -> bool:
    """Check if J-Quants credentials are set (either token or email+password)."""
    return bool(JQUANTS_REFRESH_TOKEN or (JQUANTS_MAIL_ADDRESS and JQUANTS_PASSWORD))


def get_daily_prices(code: str, days: int = 90) -> list[dict]:
    """Fetch daily OHLCV for a stock code. Returns list of dicts.

    Free plan returns up to 4 years of history. We slice to `days`.
    """
    token = _get_id_token()
    if not token:
        return []

    # J-Quants requires 5-digit code (4-digit code + "0" suffix for primary listing)
    code_5 = code if len(code) == 5 else f"{code}0"

    from_date = (datetime.now() - timedelta(days=days * 2)).strftime("%Y-%m-%d")  # buffer for weekends

    headers = {"Authorization": f"Bearer {token}"}
    params = {"code": code_5, "from": from_date}

    all_quotes = []
    pagination_key = None

    while True:
        if pagination_key:
            params["pagination_key"] = pagination_key

        resp = requests.get(
            f"{API_BASE}/prices/daily_quotes",
            headers=headers,
            params=params,
            timeout=15,
        )

        if resp.status_code == 401:
            # Token expired mid-request, retry once
            token = _get_id_token()
            if not token:
                return []
            headers = {"Authorization": f"Bearer {token}"}
            continue

        if resp.status_code != 200:
            print(f"  J-Quants daily_quotes {code} failed: {resp.status_code} {resp.text[:200]}")
            return []

        data = resp.json()
        quotes = data.get("daily_quotes", [])
        all_quotes.extend(quotes)

        pagination_key = data.get("pagination_key")
        if not pagination_key:
            break

    # Convert to standard format
    result = []
    for q in all_quotes[-days:]:
        result.append({
            "date": q.get("Date", ""),
            "open": q.get("Open"),
            "high": q.get("High"),
            "low": q.get("Low"),
            "close": q.get("Close"),
            "volume": int(q.get("Volume", 0)) if q.get("Volume") else 0,
        })
    return result


def get_listed_info(code: str = None) -> list[dict]:
    """Get listed company info. If code is None, returns all listed."""
    token = _get_id_token()
    if not token:
        return []

    headers = {"Authorization": f"Bearer {token}"}
    params = {}
    if code:
        params["code"] = code if len(code) == 5 else f"{code}0"

    resp = requests.get(
        f"{API_BASE}/listed/info",
        headers=headers,
        params=params,
        timeout=15,
    )
    if resp.status_code != 200:
        return []
    return resp.json().get("info", [])
