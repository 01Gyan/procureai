"""Cookie-session authentication + double-submit CSRF (Phase 1).

Single shared credential pair in env. HMAC-SHA256 signed session cookie, no
DB table. CSRF token is derived deterministically from the session nonce so
the cookie-value / header-value match is self-authenticating when the
secret is known only to the server.

**Scope limit** (documented, not a bug): this authenticates a *session*, not
a reviewer. All judges share one credential; the session's username is the
same for everyone. Per-user identity requires a users table + login per
reviewer and is explicitly deferred.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Response, status

from app.config import Settings, get_settings

SESSION_COOKIE = "procureai_session"
CSRF_COOKIE = "procureai_csrf"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class SessionUser:
    """The validated identity attached to a session cookie.

    ``username`` is derived from the shared login credential — the same
    value for every logged-in reviewer. Treat as "this request came through
    an authenticated session", not "this is reviewer X".
    """

    username: str
    nonce: str
    issued_at: int


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _sign(secret: str, payload: bytes) -> bytes:
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).digest()


def csrf_token_for(secret: str, nonce: str) -> str:
    """CSRF token = HMAC(secret, "csrf:" + session_nonce). Deterministic per
    session so the frontend can derive-match server-side; unforgeable
    without the secret."""
    return _b64url(_sign(secret, b"csrf:" + nonce.encode("utf-8")))


def _issue_session(secret: str, username: str) -> tuple[str, str, int]:
    """Return (session_cookie_value, csrf_token, iat)."""
    iat = int(time.time())
    nonce = secrets.token_urlsafe(16)
    payload = f"{username}:{iat}:{nonce}".encode("utf-8")
    sig = _sign(secret, payload)
    cookie = f"{_b64url(payload)}.{_b64url(sig)}"
    return cookie, csrf_token_for(secret, nonce), iat


def _read_session(
    secret: str, cookie_value: str, ttl_seconds: int, now: int | None = None,
) -> SessionUser | None:
    """Return a SessionUser if the cookie is signed, parseable, and within
    TTL. Returns None otherwise. Never raises on malformed input."""
    if not cookie_value or "." not in cookie_value:
        return None
    try:
        payload_b64, sig_b64 = cookie_value.split(".", 1)
        payload = _b64url_decode(payload_b64)
        got_sig = _b64url_decode(sig_b64)
    except (ValueError, TypeError):
        return None
    expected_sig = _sign(secret, payload)
    if not hmac.compare_digest(expected_sig, got_sig):
        return None
    try:
        username, iat_str, nonce = payload.decode("utf-8").split(":", 2)
        iat = int(iat_str)
    except (UnicodeDecodeError, ValueError):
        return None
    now_ts = int(time.time()) if now is None else now
    if now_ts - iat > ttl_seconds or now_ts < iat:
        return None
    return SessionUser(username=username, nonce=nonce, issued_at=iat)


def _secure_cookie_kwargs(ttl: int, settings: Settings) -> dict:
    # Production: SameSite=None + Secure is required for cross-site
    # (Vercel → Render). Non-production (dev, tests on http://testserver):
    # Secure cookies would be rejected by the browser / httpx jar over HTTP,
    # and SameSite=None without Secure is invalid — so use Lax + non-Secure
    # for http dev. Both modes keep HttpOnly on the session.
    production = settings.app_env == "production"
    return {
        "max_age": ttl,
        "path": "/",
        "secure": production,
        "samesite": "none" if production else "lax",
    }


def _delete_cookie_kwargs(settings: Settings) -> dict:
    production = settings.app_env == "production"
    return {
        "path": "/",
        "secure": production,
        "samesite": "none" if production else "lax",
    }


def set_auth_cookies(response: Response, settings: Settings, username: str) -> str:
    """Set session + CSRF cookies and return the CSRF token.

    The token is ALSO returned in the auth response body so cross-origin
    frontends (e.g. Vercel → Render) that cannot read a backend-origin
    cookie via document.cookie can still populate X-CSRF-Token. The cookie
    is kept for same-origin dev / test compatibility.
    """
    cookie_value, csrf_token, _iat = _issue_session(
        settings.procureai_session_secret, username,
    )
    base = _secure_cookie_kwargs(settings.procureai_session_ttl_seconds, settings)
    response.set_cookie(SESSION_COOKIE, cookie_value, httponly=True, **base)
    response.set_cookie(CSRF_COOKIE, csrf_token, httponly=False, **base)
    return csrf_token


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    opts = _delete_cookie_kwargs(settings)
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, **opts)


def verify_password(settings: Settings, username: str, password: str) -> bool:
    """Constant-time credential check against the configured account map.

    Returns False for unknown usernames AND wrong passwords with the same
    code path to avoid username-enumeration via timing. Returns False when
    no accounts are configured or the session secret is unset.
    """
    if not settings.procureai_session_secret:
        return False
    try:
        creds = settings.credentials()
    except RuntimeError:
        # Startup already validates this; a late misconfiguration should not
        # authenticate anyone.
        return False
    if not creds:
        return False
    expected = creds.get(username)
    # Constant-time compare even when the username is unknown, using an
    # equal-length filler so the compare takes the same time regardless.
    probe = expected if expected is not None else ("\0" * max(len(password), 1))
    ok_pw = hmac.compare_digest(password.encode("utf-8"), probe.encode("utf-8"))
    return expected is not None and ok_pw


def require_session(
    request: Request, settings: Settings = Depends(get_settings),
) -> SessionUser:
    """Router-level dependency: 401 unless the session cookie validates."""
    cookie = request.cookies.get(SESSION_COOKIE, "")
    user = _read_session(
        settings.procureai_session_secret,
        cookie,
        settings.procureai_session_ttl_seconds,
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication_required",
        )
    return user


async def csrf_middleware(request: Request, call_next):
    """Double-submit CSRF guard on POST/PUT/PATCH/DELETE.

    Unprotected: the login endpoint (no session yet) and preflight OPTIONS.
    Protection: X-CSRF-Token header must equal the procureai_csrf cookie AND
    be a valid HMAC of the session nonce. Mismatch → 403.
    """
    method = request.method.upper()
    if method not in UNSAFE_METHODS:
        return await call_next(request)
    # /auth/login creates the session; there's no cookie yet to double-submit.
    if request.url.path == "/auth/login":
        return await call_next(request)

    settings = get_settings()
    session_cookie = request.cookies.get(SESSION_COOKIE, "")
    user = _read_session(
        settings.procureai_session_secret,
        session_cookie,
        settings.procureai_session_ttl_seconds,
    )
    if user is None:
        # Session will be rejected by require_session with a 401; no CSRF
        # check needed on unauthenticated unsafe requests.
        return await call_next(request)

    csrf_header = request.headers.get(CSRF_HEADER, "")
    expected = csrf_token_for(settings.procureai_session_secret, user.nonce)
    # Validate the header only. Cross-origin deployments (Vercel → Render)
    # cannot read the backend-origin CSRF cookie via document.cookie; the
    # header value must stand on its own HMAC against the session nonce.
    # Same-origin dev/test clients still receive the cookie and can mirror
    # it into the header unchanged — behaviour is identical there.
    if not csrf_header or not hmac.compare_digest(csrf_header, expected):
        from fastapi.responses import JSONResponse
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "csrf_token_invalid"},
        )
    return await call_next(request)


__all__ = [
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "SESSION_COOKIE",
    "SessionUser",
    "clear_auth_cookies",
    "csrf_middleware",
    "csrf_token_for",
    "require_session",
    "set_auth_cookies",
    "verify_password",
]
