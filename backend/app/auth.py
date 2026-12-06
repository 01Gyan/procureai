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
import json
import secrets
import time
import uuid
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Response, status

from app.config import Settings, get_settings
from app.models.organization_membership import MembershipRole

SESSION_COOKIE = "procureai_session"
CSRF_COOKIE = "procureai_csrf"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# V2 cookie (T31 MVP-3). A V2 payload always starts with this byte; a V1
# payload always starts with a printable username character. The parser
# dispatches on this prefix before any split/parse work.
_V2_PREFIX = 0x02
# Mirror of the DB-level CHECK on organization_membership.role. Reused here
# so a tampered V2 cookie claiming an unknown role is rejected at parse time.
_ALLOWED_ROLES = frozenset(r.value for r in MembershipRole)
# V2 session payload must carry EXACTLY these keys — missing or extra keys
# are a rejection, both to shrink the forgery surface and to keep the shape
# forward-compatible only through explicit schema changes.
_V2_REQUIRED_KEYS = frozenset(
    {"v", "user_id", "org_id", "role", "iat", "nonce", "legacy"}
)


@dataclass(frozen=True)
class SessionUser:
    """The validated identity attached to a session cookie.

    V1 (legacy env-slot login): ``username`` is the shared login value;
    ``user_id`` / ``current_org_id`` / ``role`` are ``None`` and
    ``legacy_mode`` is ``True``. All existing callers that read only
    ``.username`` keep working unchanged.

    V2 (T31 MVP-3 DB-backed login, to be issued in Phase 3.4): every
    field is set from the signed payload and ``legacy_mode`` is
    ``False``. ``username`` carries the user's email for display only.

    ``role`` and ``current_org_id`` are server-signed cookie fields and
    MUST NEVER be read from any request body, query string or header.
    """

    username: str
    nonce: str
    issued_at: int
    user_id: uuid.UUID | None = None
    current_org_id: uuid.UUID | None = None
    role: str | None = None
    legacy_mode: bool = True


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
    """Return (session_cookie_value, csrf_token, iat). V1 format — used by
    the env-slot legacy login path only. Format is byte-identical to the
    pre-MVP-3 cookie so existing in-flight sessions keep validating."""
    iat = int(time.time())
    nonce = secrets.token_urlsafe(16)
    payload = f"{username}:{iat}:{nonce}".encode("utf-8")
    sig = _sign(secret, payload)
    cookie = f"{_b64url(payload)}.{_b64url(sig)}"
    return cookie, csrf_token_for(secret, nonce), iat


def _issue_session_v2(
    secret: str,
    user_id: uuid.UUID,
    current_org_id: uuid.UUID,
    role: str,
    username: str,
) -> tuple[str, str, int]:
    """Return (session_cookie_value, csrf_token, iat) for a DB-backed
    session. Not called by any production path in Phase 3.3 — wired by
    Phase 3.4's new login endpoint."""
    if role not in _ALLOWED_ROLES:
        raise ValueError(f"unknown role: {role!r}")
    iat = int(time.time())
    nonce = secrets.token_urlsafe(16)
    body = json.dumps(
        {
            "v": 2,
            "user_id": str(user_id),
            "org_id": str(current_org_id),
            "role": role,
            "iat": iat,
            "nonce": nonce,
            "legacy": False,
            "username": username,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload = bytes([_V2_PREFIX]) + body
    sig = _sign(secret, payload)
    cookie = f"{_b64url(payload)}.{_b64url(sig)}"
    return cookie, csrf_token_for(secret, nonce), iat


def _read_v2_payload(
    payload: bytes, ttl_seconds: int, now_ts: int,
) -> SessionUser | None:
    """Strict parser for the V2 payload body (prefix byte already
    consumed). Any deviation from the schema returns ``None``."""
    try:
        obj = json.loads(payload[1:].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(obj, dict):
        return None
    # Exact-match key set. Missing or extra keys → reject.
    if set(obj.keys()) != _V2_REQUIRED_KEYS | {"username"}:
        return None
    if obj.get("v") != 2 or obj.get("legacy") is not False:
        return None
    # iat must be a proper int, not a bool (bool is a subclass of int).
    iat = obj.get("iat")
    if type(iat) is not int:
        return None
    if now_ts - iat > ttl_seconds or now_ts < iat:
        return None
    nonce = obj.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        return None
    role = obj.get("role")
    if not isinstance(role, str) or role not in _ALLOWED_ROLES:
        return None
    username = obj.get("username")
    if not isinstance(username, str) or not username:
        return None
    try:
        user_id = uuid.UUID(str(obj["user_id"]))
        org_id = uuid.UUID(str(obj["org_id"]))
    except (ValueError, TypeError, AttributeError):
        return None
    return SessionUser(
        username=username,
        nonce=nonce,
        issued_at=iat,
        user_id=user_id,
        current_org_id=org_id,
        role=role,
        legacy_mode=False,
    )


def _read_session(
    secret: str, cookie_value: str, ttl_seconds: int, now: int | None = None,
) -> SessionUser | None:
    """Return a SessionUser if the cookie is signed, parseable, and within
    TTL. Returns None otherwise. Never raises on malformed input.

    Dispatches on the first byte of the decoded payload: a V2 payload
    starts with ``_V2_PREFIX`` (0x02) which no V1 username can emit; a
    V1 payload starts with a printable username character.
    """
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
    now_ts = int(time.time()) if now is None else now
    if not payload:
        return None
    if payload[0] == _V2_PREFIX:
        return _read_v2_payload(payload, ttl_seconds, now_ts)
    # V1 path — unchanged from the pre-MVP-3 implementation.
    try:
        username, iat_str, nonce = payload.decode("utf-8").split(":", 2)
        iat = int(iat_str)
    except (UnicodeDecodeError, ValueError):
        return None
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


def set_auth_cookies_v2(
    response: Response,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    current_org_id: uuid.UUID,
    role: str,
    username: str,
) -> str:
    """Issue a V2 (DB-backed) session cookie + CSRF cookie.

    Mirrors ``set_auth_cookies`` (V1): same cookie names, same security
    flags (HttpOnly on session, non-HttpOnly on CSRF, Secure+SameSite
    rules driven by ``app_env``). Returns the CSRF token for the
    response body — cross-origin frontends cannot read backend-origin
    cookies, so the body is the only reliable channel.
    """
    cookie_value, csrf_token, _iat = _issue_session_v2(
        settings.procureai_session_secret,
        user_id=user_id,
        current_org_id=current_org_id,
        role=role,
        username=username,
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


def _parse_request_session(
    request: Request, settings: Settings,
) -> SessionUser | None:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    return _read_session(
        settings.procureai_session_secret,
        cookie,
        settings.procureai_session_ttl_seconds,
    )


def require_legacy_v1_session(
    request: Request, settings: Settings = Depends(get_settings),
) -> SessionUser:
    """Router-level dependency for V1-legacy business routes (T31 MVP-3).

    Explicit boundary marker: every endpoint still protected by this
    dependency is on the **legacy** authentication path — V1 env-slot
    sessions ONLY. A V2 (DB-backed) session is rejected with 401 here;
    V2 becomes usable on a route once that route migrates to
    ``require_v2_tenant_scope`` (see ``app/security/tenant_auth.py``).

    The only endpoints that accept V2 today are the ones explicitly
    wired to ``require_any_session`` (``/auth/me``, ``/auth/logout``).
    """
    user = _parse_request_session(request, settings)
    if user is None or user.legacy_mode is False:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="authentication_required",
        )
    return user


# Backwards-compatible alias: existing business routers import
# ``require_session``. The explicit name above is preferred for new
# code and for comments that need to say "legacy V1 only"; both resolve
# to the same V1-only enforcement.
require_session = require_legacy_v1_session


def require_any_session(
    request: Request, settings: Settings = Depends(get_settings),
) -> SessionUser:
    """Explicit opt-in dependency for the auth endpoints that must work
    for BOTH V1 and V2 cookies (``/auth/me``, ``/auth/logout``).

    This dependency is the only sanctioned way to accept a V2 session
    in Phase 3.3. Do NOT attach it to a business route; business routes
    use ``require_session`` and stay V1-only until MVP-4.
    """
    user = _parse_request_session(request, settings)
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
    # Cookie-issuing auth endpoints: no prior session nonce to double-submit.
    if request.url.path in {"/auth/login", "/auth/login/org"}:
        return await call_next(request)
    # Public self-registration + invitation accept (Phase 3.6h). No
    # session nonce to double-submit; the endpoints have their own
    # per-IP rate limits inside app/api/registration.py.
    if (
        request.url.path == "/register"
        or request.url.path.startswith("/register/invitations/")
    ):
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
    "require_any_session",
    "require_legacy_v1_session",
    "require_session",
    "set_auth_cookies",
    "set_auth_cookies_v2",
    "verify_password",
]
