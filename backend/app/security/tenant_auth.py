"""V2 tenant-scoped authorization dependency (T31 MVP-3 Phase 3.6e Step 2).

A FastAPI dependency *factory* for future business routes. It admits a
request iff:

  * the request carries a valid V2 (DB-backed) session cookie — V1
    legacy sessions are rejected outright;
  * the current DB rows for ``user``, ``organization`` and
    ``organization_membership`` all still agree with the signed cookie
    (status, role, tenant binding);
  * the membership's role↔organization-kind pair is consistent with the
    matrix already enforced on membership creation
    (``_ROLE_KIND`` in ``backend/app/api/admin.py``), as defence-in-depth;
  * the caller's resolved role is in the explicit ``roles`` allow-list
    (when one is given) — default-deny.

Platform-identity roles (``platform_super_admin``,
``support_coordination_admin``) are **rejected on business routes by
default**; a specific endpoint can set ``allow_platform=True`` to opt
them in. Even when opted in they only pass this gate — router-level
read-only enforcement is still the caller's responsibility (e.g. gating
to GETs only).

Role / organization claims are **never** read from the request body,
headers or query string: the ``role`` attached to ``TenantContext`` is
the DB value as of this request, not the cookie value. This is the
only sanctioned way to authorise a business route for Phase 3.6e; do
NOT wire it into routers in this step — that comes in Step 3.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import _parse_request_session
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

# Mirror of the authoritative matrix in ``backend/app/api/admin.py``
# (``_ROLE_KIND``). Duplicated here deliberately so this dependency does
# not import from a router module — layering stays services↔security.
# If one is ever changed the other MUST change too; both are covered by
# tests in this file and in test_admin_user_memberships.py.
_PLATFORM_ROLES: Final[frozenset[str]] = frozenset({
    MembershipRole.PLATFORM_SUPER_ADMIN.value,
    MembershipRole.SUPPORT_COORDINATION_ADMIN.value,
})
_BUYER_ROLES: Final[frozenset[str]] = frozenset({
    MembershipRole.BUYER_OWNER_ADMIN.value,
    MembershipRole.PROCUREMENT_OFFICER.value,
    MembershipRole.BUYER_APPROVER.value,
})
_SUPPLIER_ROLES: Final[frozenset[str]] = frozenset({
    MembershipRole.SUPPLIER_OWNER_ADMIN.value,
    MembershipRole.SUPPLIER_QUOTATION_USER.value,
})
_EXPECTED_KIND: Final[dict[str, str]] = {
    **{r: OrganizationKind.PLATFORM.value for r in _PLATFORM_ROLES},
    **{r: OrganizationKind.BUYER.value for r in _BUYER_ROLES},
    **{r: OrganizationKind.SUPPLIER.value for r in _SUPPLIER_ROLES},
}
# Role sets that are write-capable on tenant data (buyer + supplier).
# Platform roles are platform-identity only on business routes —
# ``allow_platform`` is read-only in practice because routers using it
# should only register GET endpoints with it.
_TENANT_ROLES: Final[frozenset[str]] = _BUYER_ROLES | _SUPPLIER_ROLES


_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="authentication_required",
)
# Every authenticated-but-unauthorised path collapses to this single
# response so a caller cannot tell which check rejected them (no tenant,
# user, or role enumeration surface).
_FORBIDDEN = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="forbidden",
)


@dataclass(frozen=True)
class TenantContext:
    """Validated authorization context for a business-route request.

    Routers MUST read these fields from the dependency's return value
    rather than from the cookie, body, headers, or query string — the
    ``role`` and ``organization_id`` here come from a live DB check, not
    from client-controllable input.

    ``user_id`` / ``role`` are ``None`` only on audit-attribution
    contexts built for public (unauthenticated) actions — e.g. a
    self-registration submit. Business-route deps always populate both.
    """

    organization_id: UUID
    organization_kind: str
    user_id: UUID | None = None
    role: str | None = None


def require_v2_tenant_scope(
    *,
    roles: Iterable[MembershipRole] | None = None,
    allow_platform: bool = False,
) -> Callable[..., TenantContext]:
    """Return a FastAPI dependency that enforces V2 tenant-scoped auth.

    Args:
        roles: If given, only these ``MembershipRole`` values pass this
            gate. ``None`` means "no role allow-list" — every other
            check still runs (default-deny still applies for
            platform-identity roles unless ``allow_platform=True``).
        allow_platform: Whether platform-identity roles may pass this
            gate. Default ``False`` — a business route rejects
            ``platform_super_admin`` / ``support_coordination_admin``.
            Set ``True`` on the few cross-tenant read-only endpoints the
            Step 1 matrix admits them for. **When ``True`` and ``roles``
            is ``None``, the dep implicitly restricts access to the
            platform role set** (buyer/supplier roles are rejected); to
            broaden beyond platform roles, pass ``roles=[…]`` explicitly.

    Failure modes:
        * 401 ``authentication_required`` — missing, malformed, expired,
          or V1-only session cookie.
        * 403 ``forbidden`` — authenticated but fails any later check.
          The detail is intentionally generic.
    """
    # M1 (Phase 3.6e-05): when a caller opts platform identity in without
    # naming a role allow-list, implicitly restrict to the platform role
    # set. A bare ``allow_platform=True`` with ``roles=None`` must not
    # silently admit buyer/supplier roles — the gate collapses to
    # "platform roles only" so a cross-tenant audit endpoint written as a
    # one-liner stays safe. Pass ``roles=[…]`` explicitly to broaden.
    allowed_roles: frozenset[str] | None
    if roles is not None:
        allowed_roles = frozenset(r.value for r in roles)
    elif allow_platform:
        allowed_roles = _PLATFORM_ROLES
    else:
        allowed_roles = None

    def dep(
        request: Request,
        settings: Settings = Depends(get_settings),
        db: Session = Depends(get_db),
    ) -> TenantContext:
        session = _parse_request_session(request, settings)

        # 1. The cookie must parse into a V2 session.
        if session is None:
            raise _UNAUTHENTICATED
        if session.legacy_mode is True:
            raise _UNAUTHENTICATED
        if (
            session.user_id is None
            or session.current_org_id is None
            or session.role is None
        ):
            # ``_read_v2_payload`` already enforces this at parse time;
            # defence-in-depth guards against a future parser change.
            raise _UNAUTHENTICATED

        try:
            return resolve_tenant(
                db,
                user_id=session.user_id,
                organization_id=session.current_org_id,
                claimed_role=session.role,
                allowed_roles=allowed_roles,
                allow_platform=allow_platform,
            )
        except TenantAccessDenied:
            raise _FORBIDDEN from None

    return dep


class TenantAccessDenied(Exception):
    """A signed identity no longer authorises access. Deliberately carries
    no detail: callers collapse every cause into one generic response."""


def resolve_tenant(
    db: Session,
    *,
    user_id: UUID,
    organization_id: UUID,
    claimed_role: str,
    allowed_roles: frozenset[str] | None,
    allow_platform: bool,
) -> TenantContext:
    """Steps 2–7 of the V2 tenant gate, shared by the session-cookie
    dependency and the MCP token gate (``app.mcp.tenant``) so both
    channels enforce identical rules. ``user_id`` / ``organization_id`` /
    ``claimed_role`` must come from a server-signed credential.
    """
    # 2. User must still exist and be active.
    user = db.get(User, user_id)
    if user is None or user.status != UserStatus.ACTIVE.value:
        raise TenantAccessDenied

    # 3. Organization must still exist and be active.
    org = db.get(Organization, organization_id)
    if org is None or org.status != OrganizationStatus.ACTIVE.value:
        raise TenantAccessDenied

    # 4. Membership must still exist AND its role must match the role
    #    claimed by the signed credential. A DB role change immediately
    #    revokes the session / token (no rotation required).
    membership = db.get(OrganizationMembership, (user_id, organization_id))
    if membership is None or membership.role != claimed_role:
        raise TenantAccessDenied

    role_db = membership.role

    # 5. Role↔kind matrix defence-in-depth. A hand-inserted or corrupted
    #    row that places e.g. a buyer role on a supplier org must not be
    #    allowed to cross-access.
    expected_kind = _EXPECTED_KIND.get(role_db)
    if expected_kind is None or org.kind != expected_kind:
        raise TenantAccessDenied

    # 6. Platform-identity roles pass only when the caller opts in.
    if role_db in _PLATFORM_ROLES and not allow_platform:
        raise TenantAccessDenied

    # 7. Allow-list (default-deny).
    if allowed_roles is not None and role_db not in allowed_roles:
        raise TenantAccessDenied

    return TenantContext(
        user_id=user_id,
        organization_id=organization_id,
        organization_kind=org.kind,
        role=role_db,
    )


__all__ = [
    "TenantAccessDenied",
    "TenantContext",
    "require_v2_tenant_scope",
    "resolve_tenant",
]
