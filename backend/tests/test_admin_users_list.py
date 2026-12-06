"""T31 MVP-3 Phase 3.6d Step 1 — GET /admin/users tests.

Read-only list endpoint. Every test runs inside the shared nested-savepoint
``db_session`` fixture; every row we write rolls back at teardown.

Each test case generates a UNIQUE email prefix and filters its own
assertions by that prefix (via ``?q=<prefix>``) so results stay stable
when the disposable ``procureai_t31_dryrun`` DB already carries seeded
rows (e.g. a Phase 3.5 platform tenant and admin).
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
_PASSWORD_HASH = hash_password("unused-in-admin-users-tests")


# ---------- Factories -----------------------------------------------------


def _prefix() -> str:
    return f"t31d-{uuid.uuid4().hex[:10]}-"


def _mk_user(
    db: Session,
    *,
    email: str,
    status: UserStatus = UserStatus.ACTIVE,
) -> User:
    user = User(
        email=email,
        password_hash=_PASSWORD_HASH,
        status=status.value,
    )
    db.add(user)
    db.flush()
    return user


def _mk_org(
    db: Session,
    kind: OrganizationKind,
    *,
    name: str,
    status: OrganizationStatus = OrganizationStatus.ACTIVE,
) -> Organization:
    org = Organization(kind=kind.value, name=name, status=status.value)
    db.add(org)
    db.flush()
    return org


def _mk_membership(
    db: Session, *, user: User, org: Organization, role: MembershipRole,
) -> OrganizationMembership:
    m = OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=role.value,
    )
    db.add(m)
    db.flush()
    return m


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization]:
    user = _mk_user(db, email=f"admin-{uuid.uuid4()}@example.com")
    platform_org = _mk_org(
        db, OrganizationKind.PLATFORM, name=f"platform-{uuid.uuid4()}",
    )
    _mk_membership(
        db, user=user, org=platform_org,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id,
        current_org_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return user, platform_org


def _list(client: TestClient, **params) -> dict:
    resp = client.get("/admin/users", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------- 1. Platform Super Admin can list -----------------------------


def test_1_platform_admin_can_list(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    body = _list(anonymous_client)
    assert set(body.keys()) == {
        "items", "total", "page", "page_size", "total_pages",
    }
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert isinstance(body["items"], list)
    assert isinstance(body["total"], int) and body["total"] >= 0
    for item in body["items"]:
        assert set(item.keys()) == {
            "id", "email", "status", "created_at", "memberships",
        }


# ---------- 2. Unauthenticated rejected ----------------------------------


def test_2_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.get("/admin/users")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 3. V1 legacy session rejected --------------------------------


def test_3_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get("/admin/users")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 4. Non-admin V2 session rejected -----------------------------


def test_4_non_admin_role_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    user = _mk_user(db_session, email=f"buyer-{uuid.uuid4()}@example.com")
    buyer_org = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"buyer-{uuid.uuid4()}",
    )
    _mk_membership(
        db_session, user=user, org=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id,
        current_org_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
        username=user.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    resp = anonymous_client.get("/admin/users")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 5. password_hash never exposed -------------------------------


def test_5_password_hash_never_exposed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    _mk_user(db_session, email=f"{prefix}only@example.com")

    body = _list(anonymous_client, q=prefix)
    assert body["total"] == 1
    item = body["items"][0]
    assert "password_hash" not in item
    assert _PASSWORD_HASH not in anonymous_client.get(
        "/admin/users", params={"q": prefix},
    ).text


# ---------- 6. Search by email is case-insensitive -----------------------


def test_6_search_email_case_insensitive(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    hit = _mk_user(db_session, email=f"{prefix}Mixed@example.com")
    _mk_user(db_session, email=f"noise-{uuid.uuid4().hex[:8]}@example.com")

    body = _list(anonymous_client, q=prefix.upper())
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(hit.id)


# ---------- 7. Status filter --------------------------------------------


def test_7_status_filter(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    _mk_user(
        db_session, email=f"{prefix}a@example.com", status=UserStatus.ACTIVE,
    )
    sus = _mk_user(
        db_session, email=f"{prefix}s@example.com",
        status=UserStatus.SUSPENDED,
    )
    _mk_user(
        db_session, email=f"{prefix}p@example.com",
        status=UserStatus.PENDING_VERIFICATION,
    )

    active = _list(anonymous_client, q=prefix, status="active")
    assert active["total"] == 1
    assert active["items"][0]["status"] == "active"

    suspended = _list(anonymous_client, q=prefix, status="suspended")
    assert suspended["total"] == 1
    assert suspended["items"][0]["id"] == str(sus.id)

    pending = _list(anonymous_client, q=prefix, status="pending_verification")
    assert pending["total"] == 1

    r = anonymous_client.get("/admin/users", params={"status": "bogus"})
    assert r.status_code == 422


# ---------- 8. Organization filter --------------------------------------


def test_8_organization_filter(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    org_a = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}orgA",
    )
    org_b = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"{prefix}orgB",
    )
    u_a = _mk_user(db_session, email=f"{prefix}a@example.com")
    u_b = _mk_user(db_session, email=f"{prefix}b@example.com")
    _mk_user(db_session, email=f"{prefix}orphan@example.com")  # no membership
    _mk_membership(
        db_session, user=u_a, org=org_a,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    _mk_membership(
        db_session, user=u_b, org=org_b,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )

    only_a = _list(
        anonymous_client, q=prefix, organization_id=str(org_a.id),
    )
    assert only_a["total"] == 1
    assert only_a["items"][0]["id"] == str(u_a.id)

    only_b = _list(
        anonymous_client, q=prefix, organization_id=str(org_b.id),
    )
    assert only_b["total"] == 1
    assert only_b["items"][0]["id"] == str(u_b.id)

    # Invalid UUID → 422
    r = anonymous_client.get(
        "/admin/users", params={"organization_id": "not-a-uuid"},
    )
    assert r.status_code == 422


# ---------- 9. Role filter ----------------------------------------------


def test_9_role_filter(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    buyer_org = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}buyer",
    )
    u_owner = _mk_user(db_session, email=f"{prefix}owner@example.com")
    u_officer = _mk_user(db_session, email=f"{prefix}officer@example.com")
    _mk_membership(
        db_session, user=u_owner, org=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    _mk_membership(
        db_session, user=u_officer, org=buyer_org,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )

    owners = _list(anonymous_client, q=prefix, role="buyer_owner_admin")
    assert owners["total"] == 1
    assert owners["items"][0]["id"] == str(u_owner.id)

    officers = _list(anonymous_client, q=prefix, role="procurement_officer")
    assert officers["total"] == 1
    assert officers["items"][0]["id"] == str(u_officer.id)

    r = anonymous_client.get("/admin/users", params={"role": "bogus_role"})
    assert r.status_code == 422


# ---------- 10. Pagination ----------------------------------------------


def test_10_pagination(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    for i in range(3):
        _mk_user(db_session, email=f"{prefix}{i}@example.com")

    p1 = _list(anonymous_client, q=prefix, page=1, page_size=2)
    p2 = _list(anonymous_client, q=prefix, page=2, page_size=2)

    assert p1["total"] == 3
    assert p1["total_pages"] == 2
    assert len(p1["items"]) == 2
    assert p1["page"] == 1 and p1["page_size"] == 2

    assert p2["total"] == 3
    assert len(p2["items"]) == 1
    assert p2["page"] == 2

    p1_ids = {i["id"] for i in p1["items"]}
    p2_ids = {i["id"] for i in p2["items"]}
    assert p1_ids.isdisjoint(p2_ids)

    # Page-size limits
    r = anonymous_client.get("/admin/users", params={"page_size": 0})
    assert r.status_code == 422
    r = anonymous_client.get("/admin/users", params={"page_size": 101})
    assert r.status_code == 422
    r = anonymous_client.get("/admin/users", params={"page": 0})
    assert r.status_code == 422


# ---------- 11. Cross-tenant isolation + memberships shape ----------------


def test_11_cross_tenant_isolation_and_memberships_shape(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    buyer_org = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}buyer",
    )
    supplier_org = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"{prefix}supplier",
    )
    u_buy = _mk_user(db_session, email=f"{prefix}buy@example.com")
    u_sup = _mk_user(db_session, email=f"{prefix}sup@example.com")
    _mk_membership(
        db_session, user=u_buy, org=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    _mk_membership(
        db_session, user=u_sup, org=supplier_org,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )

    # Filtering by the supplier org returns only the supplier user.
    only_sup = _list(
        anonymous_client, q=prefix, organization_id=str(supplier_org.id),
    )
    ids = {i["id"] for i in only_sup["items"]}
    assert ids == {str(u_sup.id)}

    # Membership shape — org name/kind/role accompany the id.
    item = only_sup["items"][0]
    assert len(item["memberships"]) == 1
    m = item["memberships"][0]
    assert set(m.keys()) == {
        "organization_id", "organization_name",
        "organization_kind", "role",
    }
    assert m["organization_id"] == str(supplier_org.id)
    assert m["organization_name"] == supplier_org.name
    assert m["organization_kind"] == "supplier"
    assert m["role"] == "supplier_owner_admin"
