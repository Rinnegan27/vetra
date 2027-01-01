"""Login, logout, and session status routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.core.auth import (
    SESSION_COOKIE,
    create_session_token,
    require_user,
    verify_credentials,
)
from app.core.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    """Login form payload."""

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class AuthUser(BaseModel):
    """Signed-in user returned to the frontend."""

    email: str


class AuthConfig(BaseModel):
    """Public login page hints."""

    demo_hint: bool


@router.get("/config", response_model=AuthConfig)
def auth_config() -> AuthConfig:
    """Return whether the default local demo password is active."""
    return AuthConfig(demo_hint=settings.access_password == "vetra-demo")


@router.post("/login", response_model=AuthUser)
def login(payload: LoginRequest, response: Response) -> AuthUser:
    """Validate credentials and set an HTTP-only session cookie."""
    email = verify_credentials(payload.email, payload.password)
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_session_token(email),
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path="/",
    )
    return AuthUser(email=email)


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    """Clear the session cookie."""
    response.delete_cookie(key=SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me", response_model=AuthUser)
def me(email: str = Depends(require_user)) -> AuthUser:
    """Return the signed-in user."""
    return AuthUser(email=email)
