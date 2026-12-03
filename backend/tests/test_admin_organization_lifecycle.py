"""T31 MVP-3 Phase 3.6c Step 3.4 — organization suspend/activate tests.

Mirrors Step 3.2 / 3.3 fixture conventions: ``anonymous_client`` +
``db_session`` with nested-savepoint rollback. Per-test unique prefix
isolates assertions from any pre-existing seeded rows.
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

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-in-admin-lifecycle-tests")


# ---------- Factories ----------------------------------------------------


def _unique(label: str = "org") -> str:
    return f"t31c-{label}-{uuid.uuid4().hex[:10]}"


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


# ---------- 1. Suspend an active Buyer ----------------------------------


def test_1_suspend_active_buyer(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("b"))
    r = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "suspended"


# ---------- 2. Suspend an active Supplier -------------------------------


def test_2_suspend_active_supplier(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.SUPPLIER, name=_unique("s"))
    r = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "suspended"
    assert r.json()["kind"] == "supplier"


# ---------- 3. Activate a suspended Buyer -------------------------------


def test_3_activate_suspended_buyer(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(
        db_session, OrganizationKind.BUYER, name=_unique("b"),
        status=OrganizationStatus.SUSPENDED,
    )
    r = anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"


# ---------- 4. Activate a suspended Supplier ---------------------------


def test_4_activate_suspended_supplier(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=_unique("s"),
        status=OrganizationStatus.SUSPENDED,
    )
    r = anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    assert r.json()["kind"] == "supplier"


# ---------- 5. Repeated suspend is idempotent --------------------------


def test_5_repeated_suspend_is_idempotent(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("idem"))
    db_session.commit()  # survive handler-level rollbacks across calls.
    r1 = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    r2 = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    assert r1.status_code == 200 and r1.json()["status"] == "suspended"
    assert r2.status_code == 200 and r2.json()["status"] == "suspended"
    # Same id each time — no new row created.
    assert r1.json()["id"] == r2.json()["id"] == str(org.id)


# ---------- 6. Repeated activate is idempotent -------------------------


def test_6_repeated_activate_is_idempotent(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(
        db_session, OrganizationKind.BUYER, name=_unique("idem"),
        status=OrganizationStatus.SUSPENDED,
    )
    db_session.commit()
    r1 = anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    r2 = anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    assert r1.status_code == 200 and r1.json()["status"] == "active"
    assert r2.status_code == 200 and r2.json()["status"] == "active"


# ---------- 7. Platform UUID → generic 404 (both endpoints) -------------


def test_7_platform_uuid_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform_org = _mk_platform_admin_session(anonymous_client, db_session)
    for action in ("suspend", "activate"):
        r = anonymous_client.patch(
            f"/admin/organizations/{platform_org.id}/{action}"
        )
        assert r.status_code == 404
        assert r.json() == {"detail": "organization_not_found"}


# ---------- 8. Nonexistent UUID → generic 404 (both endpoints) ---------


def test_8_nonexistent_uuid_returns_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    for action in ("suspend", "activate"):
        r = anonymous_client.patch(
            f"/admin/organizations/{uuid.uuid4()}/{action}"
        )
        assert r.status_code == 404
        assert r.json() == {"detail": "organization_not_found"}


# ---------- 9. UUID / name / kind / created_at unchanged ---------------


def test_9_identity_preserved(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("id"))
    before = {
        "id": str(org.id),
        "name": org.name,
        "kind": org.kind,
        "created_at": org.created_at.isoformat(),
    }
    db_session.commit()

    r = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == before["id"]
    assert body["name"] == before["name"]
    assert body["kind"] == before["kind"]
    assert body["created_at"].startswith(before["created_at"][:19])
    assert body["status"] == "suspended"

    r = anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == before["id"]
    assert body["name"] == before["name"]
    assert body["kind"] == before["kind"]
    assert body["created_at"].startswith(before["created_at"][:19])
    assert body["status"] == "active"


# ---------- 10. V1 legacy session rejected on BOTH endpoints -----------


def test_10_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    cookie, csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    for action in ("suspend", "activate"):
        r = anonymous_client.patch(
            f"/admin/organizations/{uuid.uuid4()}/{action}"
        )
        assert r.status_code == 403
        assert r.json() == {"detail": "platform_admin_required"}


# ---------- 11. No request body is required ----------------------------


def test_11_no_request_body_required(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org = _mk_org(db_session, OrganizationKind.BUYER, name=_unique("nobody"))
    # Explicitly send NO body (no json, no content).
    r = anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")
    assert r.status_code == 200, r.text
    # Empty-dict body should also work (FastAPI ignores it with no schema).
    r = anonymous_client.patch(
        f"/admin/organizations/{org.id}/activate", json={},
    )
    assert r.status_code == 200, r.text


# ---------- 12. list + detail reflect updated status -------------------


def test_12_list_and_detail_reflect_status(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("flow")
    org = _mk_org(db_session, OrganizationKind.BUYER, name=name)
    db_session.commit()

    anonymous_client.patch(f"/admin/organizations/{org.id}/suspend")

    # Detail reflects the new status.
    r = anonymous_client.get(f"/admin/organizations/{org.id}")
    assert r.status_code == 200 and r.json()["status"] == "suspended"

    # List with the explicit suspended filter picks it up.
    r = anonymous_client.get(
        "/admin/organizations", params={"q": name, "status": "suspended"},
    )
    assert r.status_code == 200
    ids = {item["id"] for item in r.json()["items"]}
    assert str(org.id) in ids

    # Activating moves it back.
    anonymous_client.patch(f"/admin/organizations/{org.id}/activate")
    r = anonymous_client.get(f"/admin/organizations/{org.id}")
    assert r.json()["status"] == "active"
    r = anonymous_client.get(
        "/admin/organizations", params={"q": name, "status": "active"},
    )
    ids = {item["id"] for item in r.json()["items"]}
    assert str(org.id) in ids
