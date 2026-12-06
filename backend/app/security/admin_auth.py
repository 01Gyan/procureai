"""Platform authorization dependencies (T31 MVP-3 Phase 3.6a).

Role hierarchy on the one platform organization:

* ``platform_super_admin`` (Super Admin, exactly one) —
  ``require_platform_super_admin`` admits ONLY this role. Every endpoint that
  changes organizations, users or memberships keeps this gate.
* ``support_coordination_admin`` (Admin) — ``require_platform_admin`` admits
  Super Admin OR Admin. Used only for explicitly delegated operations:
  read-only admin views and buyer/supplier registration review + invitations.

Both admit only an active platform user holding a valid V2 session cookie. Every failure path collapses to the
same generic 403 so a caller cannot enumerate which gate rejected them.

The dependency re-reads the user, organization, and membership rows on
every call so a revoked Platform Super Admin stops working on the very
next request — privilege revocation is immediate, not bounded by cookie
TTL.

Role and organization_id are taken ONLY from the server-signed V2
cookie. They are never read from the request body, query string, or
header — a tampered client cannot elevate itself.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import SessionUser, _parse_request_session
from app.config import Settings, get_settings
from app.db.session import get_db
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User, UserStatus

# Fail-closed generic rejection. Identical body for every failure branch so
# a caller cannot tell which check rejected them (no user / role / org /
# membership enumeration surface).
_REJECT = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="platform_admin_required",
)


SUPER_ADMIN_ROLES = frozenset({MembershipRole.PLATFORM_SUPER_ADMIN.value})
PLATFORM_ADMIN_ROLES = frozenset({
    MembershipRole.PLATFORM_SUPER_ADMIN.value,
    MembershipRole.SUPPORT_COORDINATION_ADMIN.value,
})


def require_platform_super_admin(
    request: Request,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> SessionUser:
    """Admit the request iff the signed V2 session AND the current DB
    state agree that the caller is an active Platform Super Admin of the
    one platform organization."""
    return _require_platform_role(request, settings, db, SUPER_ADMIN_ROLES)


def require_platform_admin(
    request: Request,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> SessionUser:
    """Admit an active Super Admin OR Admin (``support_coordination_admin``)
    of the platform organization. Never admits buyer or supplier roles."""
    return _require_platform_role(request, settings, db, PLATFORM_ADMIN_ROLES)


def _require_platform_role(
    request: Request, settings: Settings, db: Session, allowed: frozenset[str],
) -> SessionUser:
    """Order of checks is deliberate: cheap signature / schema checks first,
    then the three DB lookups (user, org, membership). Each check that
    fails raises the same generic 403.
    """
    user = _parse_request_session(request, settings)

    # 1. Signed session must parse.
    if user is None:
        raise _REJECT
    # 2. V1 (legacy env-slot) sessions are refused outright.
    if user.legacy_mode is True:
        raise _REJECT
    # 3. Role from the SIGNED cookie must be one of the allowed platform roles.
    if user.role not in allowed:
        raise _REJECT
    # 4. V2 must carry both identifiers. _read_v2_payload already enforces
    #    this at parse time; this is defence-in-depth.
    if user.user_id is None or user.current_org_id is None:
        raise _REJECT

    # 5. Organization must exist, be the one platform tenant, and be active.
    org = db.get(Organization, user.current_org_id)
    if (
        org is None
        or org.kind != OrganizationKind.PLATFORM.value
        or org.status != OrganizationStatus.ACTIVE.value
    ):
        raise _REJECT

    # 6. User must exist and be active.
    db_user = db.get(User, user.user_id)
    if db_user is None or db_user.status != UserStatus.ACTIVE.value:
        raise _REJECT

    # 7. Membership must still exist, bind THIS (user, org), and carry the
    #    SAME role the cookie was signed with. A role change without session
    #    revocation is caught here.
    membership = db.get(
        OrganizationMembership, (user.user_id, user.current_org_id)
    )
    if (
        membership is None
        or membership.user_id != user.user_id
        or membership.organization_id != user.current_org_id
        or membership.role != user.role
    ):
        raise _REJECT

    return user


__all__ = [
    "PLATFORM_ADMIN_ROLES",
    "SUPER_ADMIN_ROLES",
    "require_platform_admin",
    "require_platform_super_admin",
]
