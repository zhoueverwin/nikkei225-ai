"""itsdangerous signed tokens for email verification, password reset, and OAuth state."""

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import SESSION_SECRET


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(SESSION_SECRET, salt=salt)


def make_email_verify_token(user_id: str) -> str:
    return _serializer("email-verify").dumps({"uid": user_id})


def parse_email_verify_token(token: str, max_age_seconds: int = 60 * 60 * 24) -> str | None:
    try:
        payload = _serializer("email-verify").loads(token, max_age=max_age_seconds)
        return payload.get("uid")
    except (BadSignature, SignatureExpired):
        return None


def make_password_reset_token(user_id: str) -> str:
    return _serializer("password-reset").dumps({"uid": user_id})


def parse_password_reset_token(token: str, max_age_seconds: int = 60 * 60) -> str | None:
    try:
        payload = _serializer("password-reset").loads(token, max_age=max_age_seconds)
        return payload.get("uid")
    except (BadSignature, SignatureExpired):
        return None


def make_oauth_state(nonce: str, redirect_to: str = "/") -> str:
    return _serializer("oauth-state").dumps({"n": nonce, "r": redirect_to})


def parse_oauth_state(token: str, max_age_seconds: int = 600) -> dict | None:
    try:
        return _serializer("oauth-state").loads(token, max_age=max_age_seconds)
    except (BadSignature, SignatureExpired):
        return None
