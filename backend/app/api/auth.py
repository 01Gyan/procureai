"""/auth/login, /auth/logout, /auth/me — Phase 1 cookie-session routes.

T31 MVP-3 Phase 3.4 adds ``POST /auth/login/org``: DB-backed login that
authenticates against ``app_user`` + ``organization_membership`` and
issues a V2 session cookie. Legacy env-slot ``/auth/login`` is
untouched.
"""

from __future__ import annotations

import logging
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import (
    SessionUser,
    clear_auth_cookies,
    csrf_token_for,
    require_any_session,
    set_auth_cookies,
    set_auth_cookies_v2,
    verify_password,
)
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User, UserStatus
from app.security.passwords import hash_password
from app.security.passwords import verify_password as argon2_verify
from app.security.rate_limit import FixedWindowRateLimiter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# Per-process login-attempt throttle. 5 attempts / 15 min per
# (normalised email, client IP). The limiter does not share state across
# uvicorn workers or hosts — swap for a shared store (e.g. Redis) once
# deployment scale requires it.
_LOGIN_RATE_LIMITER = FixedWindowRateLimiter(max_attempts=5, window_seconds=900)

# Per-IP throttle for the public platform-org-id lookup. Looser than the
# login limiter (30/min vs 5/15min) because this is an unauthenticated
# read of a single UUID with no password surface. Same per-process caveat
# as the login limiter — swap for Redis once horizontally scaled.
_PLATFORM_ORG_ID_LIMITER = FixedWindowRateLimiter(
    max_attempts=30, window_seconds=60
)

# One random Argon2id hash generated at import. Used in place of a real
# user's hash when the email is unknown, so every login attempt does
# exactly one Argon2 verify — the unknown-email branch cannot be
# distinguished by timing from the wrong-password branch. Never logged.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


# The four sign-in choices on the common /login page. A choice is only a
# FILTER over the user's DB memberships — never proof of a role.
RoleGroup = Literal["super_admin", "admin", "buyer", "supplier"]

ROLE_GROUP: dict[str, str] = {
    MembershipRole.PLATFORM_SUPER_ADMIN.value: "super_admin",
    MembershipRole.SUPPORT_COORDINATION_ADMIN.value: "admin",
    MembershipRole.BUYER_OWNER_ADMIN.value: "buyer",
    MembershipRole.PROCUREMENT_OFFICER.value: "buyer",
    MembershipRole.BUYER_APPROVER.value: "buyer",
    MembershipRole.SUPPLIER_OWNER_ADMIN.value: "supplier",
    MembershipRole.SUPPLIER_QUOTATION_USER.value: "supplier",
}


def _role_mismatch() -> HTTPException:
    """Raised only AFTER email + password + active status all passed, so it
    reveals nothing to someone who does not already hold the password."""
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="role_not_authorized",
    )


def _reject() -> HTTPException:
    """Shared generic 401. Every authentication failure uses this — the
    response body is byte-identical across unknown email, wrong
    password, suspended user, suspended org, missing membership."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="invalid_credentials",
    )


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=400)


class LoginResponse(BaseModel):
    csrf_token: str


class WhoAmIResponse(BaseModel):
    username: str
    csrf_token: str
    shared_credential_warning: str = (
        "Authentication established a signed session, not an individual "
        "reviewer's identity. All logged-in users share one credential."
    )
    # Populated ONLY for V2 (DB-backed) sessions. V1 legacy env-slot
    # sessions emit these as None, and the route uses
    # response_model_exclude_none so the on-the-wire V1 body is
    # byte-identical to the pre-MVP-3 shape.
    role: str | None = None
    organization_id: UUID | None = None


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    if not verify_password(settings, payload.username, payload.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid_credentials",
        )
    # Also returned in the body so cross-origin frontends (Vercel → Render)
    # that cannot read backend-origin cookies via document.cookie can still
    # populate X-CSRF-Token on unsafe requests.
    csrf_token = set_auth_cookies(response, settings, payload.username)
    return LoginResponse(csrf_token=csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    settings: Settings = Depends(get_settings),
    _user: SessionUser = Depends(require_any_session),
) -> Response:
    clear_auth_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


class LoginOrgRequest(BaseModel):
    # extra="forbid" so a client-supplied 'role' (or any other field) is
    # rejected at the schema layer, not silently ignored — the role is a
    # server-side DB lookup and must never come from the request body.
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=400)
    # Optional (Phase 3.6h): when omitted, the backend resolves the
    # user's active memberships and either (a) signs them in to the sole
    # match, or (b) returns 200 with the ``memberships`` list so the
    # client can show a workspace picker and re-POST with a chosen org.
    organization_id: UUID | None = None
    # Optional: the role chosen on the /login page. The server signs in only
    # to a membership whose DB role belongs to this group; a mismatch is 403
    # role_not_authorized. Never trusted as authorization on its own.
    role_group: RoleGroup | None = None


class MembershipOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    organization_name: str
    organization_kind: str
    role: str


class LoginOrgResponse(BaseModel):
    # One response shape for both outcomes. ``select=False`` + csrf_token
    # populated = signed in. ``select=True`` + memberships populated = the
    # client must pick an org and call /auth/login/org again with
    # organization_id set.
    model_config = ConfigDict(extra="forbid")

    csrf_token: str | None = None
    select: bool = False
    memberships: list[MembershipOption] = Field(default_factory=list)


def _active_memberships(db: Session, user_id: UUID) -> list[tuple[OrganizationMembership, Organization]]:
    rows = db.execute(
        select(OrganizationMembership, Organization)
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(
            OrganizationMembership.user_id == user_id,
            Organization.status == OrganizationStatus.ACTIVE.value,
        )
    ).all()
    return [(m, o) for m, o in rows]


@router.post("/login/org", response_model=LoginOrgResponse)
def login_org(
    payload: LoginOrgRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> LoginOrgResponse:
    email_lower = payload.email.strip().lower()
    # request.client.host is uvicorn's own output; X-Forwarded-For is
    # intentionally NOT read here — uvicorn's default
    # forwarded_allow_ips=127.0.0.1 keeps it untrusted from the Docker
    # network peer. Behind a shared reverse proxy, every request shares
    # the proxy's IP, which collapses this key to per-email throttling —
    # still correct, strictly tighter than per-email+per-client.
    client_ip = (request.client.host if request.client else None) or "unknown"
    key = f"login-org:{email_lower}|{client_ip}"
    if not _LOGIN_RATE_LIMITER.allow(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    user = db.scalar(select(User).where(func.lower(User.email) == email_lower))
    # Exactly one Argon2id verify per attempt, regardless of which
    # rejection follows. Unknown email → dummy hash; found user → real
    # hash. This equalises wall-clock cost across every failure path.
    password_hash = user.password_hash if user is not None else _DUMMY_HASH
    password_ok = argon2_verify(payload.password, password_hash)

    if user is None:
        raise _reject()
    if not password_ok:
        raise _reject()
    if user.status != UserStatus.ACTIVE.value:
        raise _reject()

    # Branch: explicit org_id → legacy path, back-compat. Omitted →
    # server resolves active memberships.
    if payload.organization_id is not None:
        org = db.get(Organization, payload.organization_id)
        if org is None or org.status != OrganizationStatus.ACTIVE.value:
            raise _reject()
        membership = db.get(
            OrganizationMembership, (user.id, payload.organization_id)
        )
        if membership is None:
            raise _reject()
        if payload.role_group is not None and ROLE_GROUP.get(membership.role) != payload.role_group:
            raise _role_mismatch()
        _LOGIN_RATE_LIMITER.reset(key)
        csrf_token = set_auth_cookies_v2(
            response,
            settings,
            user_id=user.id,
            current_org_id=org.id,
            role=membership.role,
            username=user.email,
        )
        return LoginOrgResponse(csrf_token=csrf_token)

    # No org_id: resolve active memberships on an active org.
    pairs = _active_memberships(db, user.id)
    if not pairs:
        raise _reject()
    if payload.role_group is not None:
        pairs = [(m, o) for m, o in pairs if ROLE_GROUP.get(m.role) == payload.role_group]
        if not pairs:
            raise _role_mismatch()
    if len(pairs) == 1:
        membership, org = pairs[0]
        _LOGIN_RATE_LIMITER.reset(key)
        csrf_token = set_auth_cookies_v2(
            response,
            settings,
            user_id=user.id,
            current_org_id=org.id,
            role=membership.role,
            username=user.email,
        )
        return LoginOrgResponse(csrf_token=csrf_token)
    # Multiple active memberships. Do NOT issue a session. Let the
    # client show a picker and re-POST with organization_id set.
    _LOGIN_RATE_LIMITER.reset(key)
    return LoginOrgResponse(
        select=True,
        memberships=[
            MembershipOption(
                organization_id=o.id,
                organization_name=o.name,
                organization_kind=o.kind,
                role=m.role,
            )
            for m, o in pairs
        ],
    )


class PlatformOrgIdResponse(BaseModel):
    organization_id: UUID


@router.get("/platform-org-id", response_model=PlatformOrgIdResponse)
def platform_org_id(
    request: Request,
    db: Session = Depends(get_db),
) -> PlatformOrgIdResponse:
    """Public lookup of the single Platform organization's UUID.

    Needed BEFORE Platform Admin login so the admin login page can POST
    to ``/auth/login/org`` without hardcoding a UUID. The response
    carries exactly one field — the UUID — and NEVER a name, kind,
    status, user or membership datum.

    Zero or more than one platform organization both collapse to the
    same generic 503 so a probe cannot tell them apart. The multi-match
    case is also logged at ERROR so operators can detect a
    misconfiguration.
    """
    client_ip = (request.client.host if request.client else None) or "unknown"
    if not _PLATFORM_ORG_ID_LIMITER.allow(f"platform-org-id:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    rows = db.scalars(
        select(Organization.id).where(
            Organization.kind == OrganizationKind.PLATFORM.value
        )
    ).all()
    if len(rows) != 1:
        if len(rows) > 1:
            # Never arbitrarily select one; operator must resolve.
            logger.error(
                "platform organization lookup found %d rows; refusing to pick",
                len(rows),
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="platform_organization_unavailable",
        )
    return PlatformOrgIdResponse(organization_id=rows[0])


@router.get(
    "/me",
    response_model=WhoAmIResponse,
    # V1 sessions have role=None, organization_id=None → excluded from the
    # JSON body so the pre-MVP-3 three-key shape is preserved exactly.
    response_model_exclude_none=True,
)
def whoami(
    user: SessionUser = Depends(require_any_session),
    settings: Settings = Depends(get_settings),
) -> WhoAmIResponse:
    # role and organization_id come straight from the SessionUser the
    # dependency returned — which was built from the HMAC-verified cookie
    # payload only. The /auth/me endpoint takes no body / query / header
    # input that can override them.
    return WhoAmIResponse(
        username=user.username,
        csrf_token=csrf_token_for(settings.procureai_session_secret, user.nonce),
        role=user.role,
        organization_id=user.current_org_id,
    )
