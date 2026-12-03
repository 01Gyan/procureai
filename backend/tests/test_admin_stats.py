"""T31 MVP-3 Phase 3.6b — GET /admin/stats tests.

Exercises the endpoint through the shared ``anonymous_client`` fixture
(nested-savepoint DB session — every write rolls back at teardown).
All counts are asserted as DELTAS against a pre-fixture snapshot, so
the suite works correctly against a DB that already carries rows
(e.g. the Phase 3.5 seeded Platform tenant + admin user in the
``procureai_t31_dryrun`` disposable DB).

The approved counting rules:
  - organizations_total:      kind IN (buyer, supplier) AND status=active
  - organizations_buyer:      kind=buyer                AND status=active
  - organizations_supplier:   kind=supplier             AND status=active
  - users_total:              status=active
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session, _issue_session_v2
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

_SECRET = "test-session-secret-0123456789abcdef"  # matches conftest.py
_PASSWORD_HASH = hash_password("unused-in-admin-stats-tests")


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
    db: Session, *, status: UserStatus = UserStatus.ACTIVE,
) -> User:
    user = User(
        email=f"u-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
        status=status.value,
    )
    db.add(user)
    db.flush()
    return user


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization, OrganizationMembership]:
    """Create a valid Platform Super Admin + V2 cookie on `client`."""
    user = _mk_user(db)
    platform_org = _mk_org(db, OrganizationKind.PLATFORM)
    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )
    db.add(membership)
    db.flush()
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id,
        current_org_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return user, platform_org, membership


def _snapshot_stats(client: TestClient) -> dict[str, int]:
    resp = client.get("/admin/stats")
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------- 1. Platform Super Admin accepted ------------------------------


def test_1_platform_admin_can_access_endpoint(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.get("/admin/stats")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "organizations_total",
        "organizations_buyer",
        "organizations_supplier",
        "users_total",
    }
    for v in body.values():
        assert isinstance(v, int)
        assert v >= 0


# ---------- 2. Unauthenticated rejected -----------------------------------


def test_2_unauthenticated_request_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.get("/admin/stats")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 3a. Buyer role rejected ---------------------------------------


def test_3a_buyer_role_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    buyer_user = _mk_user(db_session)
    buyer_org = _mk_org(db_session, OrganizationKind.BUYER)
    db_session.add(OrganizationMembership(
        user_id=buyer_user.id,
        organization_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    ))
    db_session.flush()
    cookie, _csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=buyer_user.id, current_org_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
        username=buyer_user.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get("/admin/stats")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 3b. Supplier role rejected ------------------------------------


def test_3b_supplier_role_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    sup_user = _mk_user(db_session)
    sup_org = _mk_org(db_session, OrganizationKind.SUPPLIER)
    db_session.add(OrganizationMembership(
        user_id=sup_user.id,
        organization_id=sup_org.id,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN.value,
    ))
    db_session.flush()
    cookie, _csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=sup_user.id, current_org_id=sup_org.id,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN.value,
        username=sup_user.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get("/admin/stats")
    assert resp.status_code == 403


# ---------- 3c. V1 legacy session rejected --------------------------------


def test_3c_legacy_v1_session_rejected(
    anonymous_client: TestClient,
) -> None:
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get("/admin/stats")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 4. Counts follow approved rules (active buyer + supplier) ----


def test_4_counts_follow_approved_rules(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    # The _mk_platform_admin_session adds exactly ONE active user and ONE
    # platform org — platform org must NOT inflate the totals.
    before = _snapshot_stats(anonymous_client)

    # Add fresh fixtures that MUST move specific counters.
    _mk_org(db_session, OrganizationKind.BUYER)   # +1 buyer, +1 total
    _mk_org(db_session, OrganizationKind.BUYER)   # +1 buyer, +1 total
    _mk_org(db_session, OrganizationKind.SUPPLIER)  # +1 supplier, +1 total
    _mk_user(db_session)                           # +1 user
    _mk_user(db_session)                           # +1 user

    after = _snapshot_stats(anonymous_client)

    assert after["organizations_buyer"] - before["organizations_buyer"] == 2
    assert (
        after["organizations_supplier"] - before["organizations_supplier"] == 1
    )
    assert after["organizations_total"] - before["organizations_total"] == 3
    assert after["users_total"] - before["users_total"] == 2


# ---------- 5a. Platform org excluded ------------------------------------


def test_5a_platform_org_not_counted(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    before = _snapshot_stats(anonymous_client)

    # Adding a second platform org must not move any of the four counts.
    _mk_org(db_session, OrganizationKind.PLATFORM)
    after = _snapshot_stats(anonymous_client)
    for key in (
        "organizations_total",
        "organizations_buyer",
        "organizations_supplier",
    ):
        assert after[key] == before[key], f"{key} moved: {before[key]}→{after[key]}"


# ---------- 5b. Suspended organisations excluded -------------------------


def test_5b_suspended_orgs_not_counted(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    before = _snapshot_stats(anonymous_client)

    _mk_org(db_session, OrganizationKind.BUYER, status=OrganizationStatus.SUSPENDED)
    _mk_org(db_session, OrganizationKind.SUPPLIER, status=OrganizationStatus.SUSPENDED)
    _mk_org(db_session, OrganizationKind.BUYER, status=OrganizationStatus.PENDING)

    after = _snapshot_stats(anonymous_client)
    for key in (
        "organizations_total",
        "organizations_buyer",
        "organizations_supplier",
    ):
        assert after[key] == before[key], f"{key} moved: {before[key]}→{after[key]}"


# ---------- 5c. Suspended + pending-verification users excluded ---------


def test_5c_non_active_users_not_counted(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    before = _snapshot_stats(anonymous_client)

    _mk_user(db_session, status=UserStatus.SUSPENDED)
    _mk_user(db_session, status=UserStatus.PENDING_VERIFICATION)

    after = _snapshot_stats(anonymous_client)
    assert after["users_total"] == before["users_total"]


# ---------- 5d. Endpoint takes no client input ---------------------------


def test_5d_endpoint_ignores_any_client_role_hint(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    # Attempt to inject role / org_id via query + header; the handler
    # takes no such input and must return the normal 200 result.
    resp = anonymous_client.get(
        "/admin/stats",
        params={
            "role": "platform_super_admin",
            "organization_id": str(uuid.uuid4()),
        },
        headers={"X-Role": "platform_super_admin"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {
        "organizations_total", "organizations_buyer",
        "organizations_supplier", "users_total",
    }
