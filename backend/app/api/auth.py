"""/auth/login, /auth/logout, /auth/me — Phase 1 cookie-session routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.auth import (
    SessionUser,
    clear_auth_cookies,
    require_session,
    set_auth_cookies,
    verify_password,
)
from app.config import Settings, get_settings

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=400)


class WhoAmIResponse(BaseModel):
    username: str
    shared_credential_warning: str = (
        "Authentication established a signed session, not an individual "
        "reviewer's identity. All logged-in users share one credential."
    )


@router.post("/login", status_code=status.HTTP_204_NO_CONTENT)
def login(
    payload: LoginRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> Response:
    if not verify_password(settings, payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid_credentials",
        )
    set_auth_cookies(response, settings, payload.username)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    settings: Settings = Depends(get_settings),
    _user: SessionUser = Depends(require_session),
) -> Response:
    clear_auth_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=WhoAmIResponse)
def whoami(user: SessionUser = Depends(require_session)) -> WhoAmIResponse:
    return WhoAmIResponse(username=user.username)
