"""T31 MVP-3 Phase 3.6c Step 2 — GET /admin/organizations/{id} tests.

Read-only detail endpoint. All tests run inside the shared
nested-savepoint ``db_session`` fixture; every row we write rolls back
at teardown. We create our own rows per test and never assume the DB
is empty — the suite works against the disposable
``procureai_t31_dryrun`` DB that already carries seeded data.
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
from app.models.user import User
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"  # matches conftest.py
_PASSWORD_HASH = hash_password("unused-in-admin-org-detail-tests")


# ---------- Factories ----------------------------------------------------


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


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization]:
    user = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    db.add(user)
    platform_org = _mk_org(
        db, OrganizationKind.PLATFORM, name=f"platform-{uuid.uuid4()}",
    )
    db.flush()
    db.add(OrganizationMembership(
        user_id=user.id,
        organization_id=platform_org.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    ))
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
    return user, platform_org


# ---------- 1. Retrieve Buyer -------------------------------------------


def test_1_platform_admin_can_get_buyer(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER, name=f"buy-{uuid.uuid4()}",
    )
    resp = anonymous_client.get(f"/admin/organizations/{buyer.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "id", "name", "kind", "status", "created_at",
    }
    assert body["id"] == str(buyer.id)
    assert body["name"] == buyer.name
    assert body["kind"] == "buyer"
    assert body["status"] == "active"
    assert isinstance(body["created_at"], str)


# ---------- 2. Retrieve Supplier ----------------------------------------


def test_2_platform_admin_can_get_supplier(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    sup = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"sup-{uuid.uuid4()}",
    )
    resp = anonymous_client.get(f"/admin/organizations/{sup.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == str(sup.id)
    assert body["kind"] == "supplier"


# ---------- 3. Nonexistent UUID → 404 -----------------------------------


def test_3_nonexistent_uuid_returns_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.get(f"/admin/organizations/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "organization_not_found"}


# ---------- 4. Platform UUID returns the SAME 404 -----------------------


def test_4_platform_uuid_returns_same_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform_org = _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.get(f"/admin/organizations/{platform_org.id}")
    assert resp.status_code == 404
    # Identical body — no disclosure that the id matched a platform row.
    assert resp.json() == {"detail": "organization_not_found"}


# ---------- 5. Unauthenticated → 403 ------------------------------------


def test_5_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.get(f"/admin/organizations/{uuid.uuid4()}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 6. V1 legacy session rejected -------------------------------


def test_6_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get(f"/admin/organizations/{uuid.uuid4()}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 7. Suspended organization visible ---------------------------


def test_7_suspended_org_visible(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    sus = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"sus-{uuid.uuid4()}",
        status=OrganizationStatus.SUSPENDED,
    )
    resp = anonymous_client.get(f"/admin/organizations/{sus.id}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == str(sus.id)
    assert body["status"] == "suspended"


# ---------- 8. Invalid UUID → 422 ---------------------------------------


def test_8_invalid_uuid_returns_422(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    # The router-level auth dep runs before the path validator, so the
    # session must be valid for FastAPI's UUID converter to be reached.
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.get("/admin/organizations/not-a-uuid")
    assert resp.status_code == 422
