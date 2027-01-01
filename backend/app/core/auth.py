"""Session cookie helpers for the Vetra workspace login."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time

from fastapi import HTTPException, Request, status

from app.core.config import settings

SESSION_COOKIE = "vetra_session"
EMAIL_PATTERN = re.compile(r"^[^@\s|]+@[^@\s|]+\.[^@\s|]+$")


def _b64encode(raw: bytes) -> str:
    """Encode bytes as unpadded URL-safe base64."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    """Decode unpadded URL-safe base64."""
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _sign(payload: str) -> str:
    """Sign a session payload with HMAC-SHA256."""
    return hmac.new(
        settings.session_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_session_token(email: str, now: float | None = None) -> str:
    """Create a signed session token for one email address."""
    issued = int(now if now is not None else time.time())
    claims = {
        "sub": email,
        "iat": issued,
        "exp": issued + int(settings.session_max_age_seconds),
    }
    payload = _b64encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_sign(payload)}"


def verify_session_token(token: str | None, now: float | None = None) -> str | None:
    """Return the email for a valid token, or None when the token is invalid or expired."""
    if not token or "." not in token:
        return None
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        claims = json.loads(_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(claims, dict):
        return None
    try:
        expires = int(claims.get("exp", 0))
    except (TypeError, ValueError):
        return None
    if expires < int(now if now is not None else time.time()):
        return None
    email = claims.get("sub")
    return email if isinstance(email, str) and email else None


def verify_credentials(email: str, password: str) -> str | None:
    """Validate login input and return the normalized email on success."""
    clean_email = (email or "").strip().lower()
    if not EMAIL_PATTERN.match(clean_email):
        return None
    expected = settings.access_password.encode("utf-8")
    supplied = (password or "").encode("utf-8")
    if not hmac.compare_digest(supplied, expected):
        return None
    if settings.access_email and clean_email != settings.access_email.strip().lower():
        return None
    return clean_email


def require_user(request: Request) -> str:
    """FastAPI dependency that returns the signed-in email or raises 401."""
    email = verify_session_token(request.cookies.get(SESSION_COOKIE))
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to access this resource.",
        )
    return email
