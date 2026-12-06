"""T31 MVP-3 Phase 3.6e Step 2 — ``require_v2_tenant_scope`` unit tests.

The factory is exercised as a plain function with a stub Request +
Settings and the real nested-savepoint ``db_session`` fixture (same
pattern as ``test_admin_auth.py``). Every write rolls back at teardown.

Rejection cases must emit the generic 401 ``authentication_required``
for session problems and the generic 403 ``forbidden`` for authenticated
but unauthorised access — any detail variation would be a tenant /
user enumeration leak.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.auth import SESSION_COOKIE, _issue_session, _issue_session_v2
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
from app.security.passwords import hash_password
from app.security.tenant_auth import (
    TenantContext,
    require_v2_tenant_scope,
)

_SECRET = "test-session-secret-0123456789abcdef"
_TTL = 28800
_PASSWORD_HASH = hash_password("unused-in-tenant-auth-tests")


class _Req:
    """Only ``.cookies`` is read by ``_parse_request_session``."""

    def __init__(self, cookies: dict[str, str] | None = None) -> None:
        self.cookies = cookies or {}


class _Settings:
    procureai_session_secret = _SECRET
    procureai_session_ttl_seconds = _TTL


# ---------- Factories ------------------------------------------------------


def _mk_org(
    db: Session,
    kind: OrganizationKind,
    *,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(
        kind=kind.value,
        name=f"{kind.value}-{uuid.uuid4()}",
        status=status.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_user(
    db: Session,
    *,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    u = User(
        email=f"u-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
        status=status.value,
    )
    db.add(u)
    db.flush()
    return u


def _mk_membership(
    db: Session,
    *,
    user: User,
    organization: Organization,
    role: MembershipRole,
) -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role=role.value,
    )
    db.add(m)
    db.flush()
    return m


def _v2_cookie(
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    role: str,
) -> str:
    cookie, _csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user_id,
        current_org_id=org_id,
        role=role,
        username=f"{user_id}@example.com",
    )
    return cookie


def _call(dep, req: _Req, db_session: Session):
    return dep(req, _Settings(), db_session)  # type: ignore[arg-type]


def _expect_401(dep, req: _Req, db_session: Session) -> None:
    with pytest.raises(HTTPException) as exc:
        _call(dep, req, db_session)
    assert exc.value.status_code == 401
    assert exc.value.detail == "authentication_required"


def _expect_403(dep, req: _Req, db_session: Session) -> None:
    with pytest.raises(HTTPException) as exc:
        _call(dep, req, db_session)
    assert exc.value.status_code == 403
    assert exc.value.detail == "forbidden"


# ---------- 1. Valid V2 buyer membership ----------------------------------


def test_1_valid_buyer_membership_accepted(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    dep = require_v2_tenant_scope()
    ctx = _call(dep, req, db_session)
    assert isinstance(ctx, TenantContext)
    assert ctx.user_id == user.id
    assert ctx.organization_id == org.id
    assert ctx.organization_kind == "buyer"
    assert ctx.role == "procurement_officer"


# ---------- 2. Valid V2 supplier membership -------------------------------


def test_2_valid_supplier_membership_accepted(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.SUPPLIER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.SUPPLIER_QUOTATION_USER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.SUPPLIER_QUOTATION_USER.value,
    )})
    dep = require_v2_tenant_scope()
    ctx = _call(dep, req, db_session)
    assert ctx.organization_kind == "supplier"
    assert ctx.role == "supplier_quotation_user"


# ---------- 3. Platform Super Admin — denied without opt-in ---------------


def test_3_platform_super_admin_denied_by_default(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.PLATFORM)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )})

    # Default gate: allow_platform=False → 403.
    _expect_403(require_v2_tenant_scope(), req, db_session)

    # Opt-in: allow_platform=True → accepted; the resolved role is still
    # platform_super_admin and ``organization_kind`` is ``platform``.
    ctx = _call(require_v2_tenant_scope(allow_platform=True), req, db_session)
    assert ctx.organization_kind == "platform"
    assert ctx.role == "platform_super_admin"


# ---------- 4. Support Coordination Admin — denied without opt-in --------


def test_4_support_coord_admin_denied_by_default(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.PLATFORM)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.SUPPORT_COORDINATION_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.SUPPORT_COORDINATION_ADMIN.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)
    ctx = _call(require_v2_tenant_scope(allow_platform=True), req, db_session)
    assert ctx.role == "support_coordination_admin"


# ---------- 5. Missing / malformed session → 401 --------------------------


def test_5_missing_or_malformed_session_rejected(db_session: Session) -> None:
    dep = require_v2_tenant_scope()
    _expect_401(dep, _Req({}), db_session)
    _expect_401(dep, _Req({SESSION_COOKIE: ""}), db_session)
    _expect_401(dep, _Req({SESSION_COOKIE: "not-a-valid-cookie"}), db_session)
    # Well-formed b64 but signature fails HMAC check.
    _expect_401(
        dep, _Req({SESSION_COOKIE: "aGVsbG8.d29ybGQ"}), db_session,
    )


# ---------- 6. V1 legacy session → 401 ------------------------------------


def test_6_v1_legacy_session_rejected(db_session: Session) -> None:
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    _expect_401(
        require_v2_tenant_scope(),
        _Req({SESSION_COOKIE: cookie}),
        db_session,
    )


# ---------- 7. Suspended user → 403 ---------------------------------------


def test_7_suspended_user_rejected(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session, status=UserStatus.SUSPENDED)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


# ---------- 8. Suspended organization → 403 -------------------------------


def test_8_suspended_org_rejected(db_session: Session) -> None:
    org = _mk_org(
        db_session, OrganizationKind.BUYER,
        status=OrganizationStatus.SUSPENDED,
    )
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


# ---------- 9. Missing / revoked membership → 403 -------------------------


def test_9_missing_membership_rejected(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    # No membership row created.
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


def test_9b_revoked_membership_rejected(db_session: Session) -> None:
    """Session was issued while the membership existed, then the row was
    deleted (revocation). The dep must reject on the very next request."""
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    m = _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    cookie = _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )
    # Revoke.
    db_session.delete(m)
    db_session.flush()
    _expect_403(
        require_v2_tenant_scope(),
        _Req({SESSION_COOKIE: cookie}),
        db_session,
    )


# ---------- 10. Role changed in DB after session issued → 403 -------------


def test_10_role_changed_in_db_rejects_cookie_role(
    db_session: Session,
) -> None:
    """Cookie claims ``procurement_officer`` but the DB now has
    ``buyer_approver`` — the dep must reject because the two disagree,
    not silently upgrade to the DB role."""
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    m = _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    cookie = _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )
    # Flip the role after the cookie is minted.
    m.role = MembershipRole.BUYER_APPROVER.value
    db_session.flush()
    _expect_403(
        require_v2_tenant_scope(),
        _Req({SESSION_COOKIE: cookie}),
        db_session,
    )


# ---------- 11. Buyer / supplier kind mismatch → 403 ---------------------


def test_11_buyer_role_on_supplier_org_rejected(db_session: Session) -> None:
    """Hand-inserted corrupt state: a buyer role on a supplier org. The
    PK uniqueness check on ``_ROLE_KIND`` lives in admin.py; this
    dependency's defence-in-depth check must catch it."""
    org = _mk_org(db_session, OrganizationKind.SUPPLIER)
    user = _mk_user(db_session)
    # Direct insert — bypasses admin.py's matrix check (as a malicious
    # SQL write would). Session claims the same bad pair so the role /
    # cookie check passes; the dep's own matrix check must still fail.
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.BUYER_OWNER_ADMIN.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


def test_11b_supplier_role_on_buyer_org_rejected(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.SUPPLIER_QUOTATION_USER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.SUPPLIER_QUOTATION_USER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


# ---------- 12. Platform role on buyer/supplier org → 403 -----------------


def test_12_platform_role_on_non_platform_org_rejected(
    db_session: Session,
) -> None:
    """Even with ``allow_platform=True`` the role↔kind matrix fails this
    one — a platform role must live on a platform org."""
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )})
    _expect_403(
        require_v2_tenant_scope(allow_platform=True), req, db_session,
    )


# ---------- 13. Allow-list default-deny ----------------------------------


def test_13_role_allow_list_rejects_other_roles(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    # Allow only buyer_approver — procurement_officer is denied.
    dep_restricted = require_v2_tenant_scope(
        roles=[MembershipRole.BUYER_APPROVER],
    )
    _expect_403(dep_restricted, req, db_session)
    # And when PO is in the list it passes.
    dep_ok = require_v2_tenant_scope(
        roles=[MembershipRole.PROCUREMENT_OFFICER, MembershipRole.BUYER_APPROVER],
    )
    ctx = _call(dep_ok, req, db_session)
    assert ctx.role == "procurement_officer"


# ---------- 14. Nonexistent user_id in cookie → 403 ----------------------


def test_14_nonexistent_user_in_cookie_rejected(db_session: Session) -> None:
    """Someone forges nothing — they just have a stale cookie referencing
    a user the admin has since hard-deleted. Membership + user lookups
    both return None; the dep must not surface which one is missing."""
    org = _mk_org(db_session, OrganizationKind.BUYER)
    ghost_user_id = uuid.uuid4()
    req = _Req({SESSION_COOKIE: _v2_cookie(
        ghost_user_id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


# ---------- M1. allow_platform=True without roles restricts to platform --


def test_M1_allow_platform_without_roles_rejects_buyer(db_session: Session) -> None:
    """A dep declared as ``require_v2_tenant_scope(allow_platform=True)``
    with no explicit ``roles`` list must NOT admit a buyer_owner_admin —
    the gate collapses to the platform role set so a cross-tenant audit
    endpoint written as a one-liner is safe by default."""
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.BUYER_OWNER_ADMIN.value,
    )})
    _expect_403(require_v2_tenant_scope(allow_platform=True), req, db_session)


def test_M1_allow_platform_without_roles_accepts_platform(db_session: Session) -> None:
    """The flip side: a platform_super_admin still passes the same dep."""
    org = _mk_org(db_session, OrganizationKind.PLATFORM)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )})
    ctx = _call(require_v2_tenant_scope(allow_platform=True), req, db_session)
    assert ctx.role == "platform_super_admin"


# ---------- L1. Role↔kind matrix equal across modules --------------------


def test_L1_expected_kind_matches_admin_role_kind() -> None:
    """The role↔kind matrix is duplicated in admin.py (write path) and
    tenant_auth.py (read path). A silent divergence between them would
    let a writes-correct row read-fail or vice versa. Lock equality."""
    from app.api import admin as admin_api
    from app.security.tenant_auth import _EXPECTED_KIND

    assert _EXPECTED_KIND == dict(admin_api._ROLE_KIND)


# ---------- L2. Pending user / pending org states rejected ---------------


def test_L2_pending_verification_user_rejected(db_session: Session) -> None:
    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session, status=UserStatus.PENDING_VERIFICATION)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


def test_L2_pending_org_rejected(db_session: Session) -> None:
    org = _mk_org(
        db_session, OrganizationKind.BUYER,
        status=OrganizationStatus.PENDING,
    )
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    req = _Req({SESSION_COOKIE: _v2_cookie(
        user.id, org.id, MembershipRole.PROCUREMENT_OFFICER.value,
    )})
    _expect_403(require_v2_tenant_scope(), req, db_session)


# ---------- L3. TTL-expired V2 cookie → dep returns 401 ------------------


def test_L3_ttl_expired_v2_cookie_rejected(db_session: Session) -> None:
    """``_read_v2_payload`` already enforces TTL; this case locks the
    behaviour at the dep boundary so a future parser refactor that moves
    TTL handling elsewhere can't quietly accept expired cookies."""
    import time

    from app.auth import _issue_session_v2

    org = _mk_org(db_session, OrganizationKind.BUYER)
    user = _mk_user(db_session)
    _mk_membership(
        db_session, user=user, organization=org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    # Craft a cookie whose iat is well beyond TTL in the past by
    # monkey-patching time.time just for the issuance; everything else
    # uses real time, so the parser treats it as expired on read.
    real_time = time.time
    try:
        time.time = lambda: real_time() - (_TTL + 60)  # type: ignore[assignment]
        stale_cookie, _csrf, _iat = _issue_session_v2(
            _SECRET,
            user_id=user.id,
            current_org_id=org.id,
            role=MembershipRole.PROCUREMENT_OFFICER.value,
            username="stale@example.com",
        )
    finally:
        time.time = real_time  # type: ignore[assignment]
    req = _Req({SESSION_COOKIE: stale_cookie})
    _expect_401(require_v2_tenant_scope(), req, db_session)
