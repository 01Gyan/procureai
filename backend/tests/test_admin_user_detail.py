"""T31 MVP-3 Phase 3.6d Step 2 — GET /admin/users/{id} tests.

Read-only. Each test runs inside the shared nested-savepoint
``db_session`` fixture; every row we write rolls back at teardown.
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

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-in-admin-user-detail-tests")


def _mk_user(
    db: Session, *, email: str, status: UserStatus = UserStatus.ACTIVE,
) -> User:
    u = User(email=email, password_hash=_PASSWORD_HASH, status=status.value)
    db.add(u)
    db.flush()
    return u


def _mk_org(
    db: Session, kind: OrganizationKind, *, name: str,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(kind=kind.value, name=name, status=status.value)
    db.add(org)
    db.flush()
    return org


def _mk_membership(
    db: Session, *, user: User, org: Organization, role: MembershipRole,
) -> None:
    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=role.value,
    ))
    db.flush()


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> User:
    admin = _mk_user(db, email=f"admin-{uuid.uuid4()}@example.com")
    plat = _mk_org(
        db, OrganizationKind.PLATFORM, name=f"platform-{uuid.uuid4()}",
    )
    _mk_membership(
        db, user=admin, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=admin.id,
        current_org_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return admin


# ---------- 1. Successful detail -----------------------------------------


def test_1_successful_user_detail(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"target-{uuid.uuid4()}@example.com",
    )
    resp = anonymous_client.get(f"/admin/users/{target.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "id", "email", "status", "created_at", "memberships",
    }
    assert body["id"] == str(target.id)
    assert body["email"] == target.email
    assert body["status"] == "active"
    assert body["memberships"] == []


# ---------- 2. User with multiple memberships ----------------------------


def test_2_user_with_multiple_memberships(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"multi-{uuid.uuid4()}@example.com",
    )
    prefix = f"t31d2-{uuid.uuid4().hex[:8]}-"
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}buyer",
    )
    supplier = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"{prefix}supplier",
    )
    _mk_membership(
        db_session, user=target, org=buyer,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    _mk_membership(
        db_session, user=target, org=supplier,
        role=MembershipRole.SUPPLIER_QUOTATION_USER,
    )

    resp = anonymous_client.get(f"/admin/users/{target.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["memberships"]) == 2
    by_kind = {m["organization_kind"]: m for m in body["memberships"]}
    assert by_kind["buyer"]["organization_id"] == str(buyer.id)
    assert by_kind["buyer"]["organization_name"] == buyer.name
    assert by_kind["buyer"]["role"] == "buyer_owner_admin"
    assert by_kind["supplier"]["organization_id"] == str(supplier.id)
    assert by_kind["supplier"]["role"] == "supplier_quotation_user"
    for m in body["memberships"]:
        assert set(m.keys()) == {
            "organization_id", "organization_name",
            "organization_kind", "role",
        }


# ---------- 3. User with no memberships ---------------------------------


def test_3_user_with_no_memberships(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"orphan-{uuid.uuid4()}@example.com",
        status=UserStatus.SUSPENDED,
    )
    resp = anonymous_client.get(f"/admin/users/{target.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["memberships"] == []
    assert body["status"] == "suspended"


# ---------- 4. Nonexistent user ----------------------------------------


def test_4_nonexistent_user_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    missing = uuid.uuid4()
    resp = anonymous_client.get(f"/admin/users/{missing}")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "user_not_found"}


# ---------- 5. Unauthenticated rejected --------------------------------


def test_5_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.get(f"/admin/users/{uuid.uuid4()}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 6. Non-admin V2 session rejected ---------------------------


def test_6_non_admin_role_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    buyer_user = _mk_user(
        db_session, email=f"buyer-{uuid.uuid4()}@example.com",
    )
    buyer_org = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"buyer-{uuid.uuid4()}",
    )
    _mk_membership(
        db_session, user=buyer_user, org=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=buyer_user.id,
        current_org_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
        username=buyer_user.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    # Any user id — even one that exists — must be rejected with the
    # same generic 403 before the DB lookup happens.
    resp = anonymous_client.get(f"/admin/users/{buyer_user.id}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 7. Password hash never exposed; UUID validation ------------


def test_7_password_hash_never_exposed_and_uuid_validated(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"hash-{uuid.uuid4()}@example.com",
    )
    resp = anonymous_client.get(f"/admin/users/{target.id}")
    assert resp.status_code == 200
    assert "password_hash" not in resp.text
    assert _PASSWORD_HASH not in resp.text

    # Non-UUID path is a 422 from FastAPI's UUID validator.
    bad = anonymous_client.get("/admin/users/not-a-uuid")
    assert bad.status_code == 422

    # V1 legacy session is rejected even for a valid-looking path.
    anonymous_client.cookies.clear()
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    legacy = anonymous_client.get(f"/admin/users/{target.id}")
    assert legacy.status_code == 403
    assert legacy.json() == {"detail": "platform_admin_required"}
