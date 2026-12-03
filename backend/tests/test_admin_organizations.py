"""T31 MVP-3 Phase 3.6c Step 1 — GET /admin/organizations tests.

Read-only list endpoint. All tests run inside the shared nested-savepoint
``db_session`` fixture; every row we write rolls back at teardown.

Each test case generates a UNIQUE name prefix and filters its own
assertions by that prefix (via ``?q=<prefix>``) so results stay stable
when the disposable ``procureai_t31_dryrun`` DB already holds seeded
rows (e.g. a Phase 3.5 platform tenant).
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
_PASSWORD_HASH = hash_password("unused-in-admin-orgs-tests")


# ---------- Factories -----------------------------------------------------


def _prefix() -> str:
    """A collision-resistant prefix used both in the org name and in the
    ``?q=`` filter so each test sees only its own rows even when the DB
    already carries seeded data."""
    return f"t31c-{uuid.uuid4().hex[:10]}-"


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
    """Attach a valid Platform Super Admin V2 cookie to ``client``."""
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


def _list(client: TestClient, **params) -> dict:
    resp = client.get("/admin/organizations", params=params)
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
    # Every item must have the full summary shape and MUST NOT be platform.
    for item in body["items"]:
        assert set(item.keys()) == {
            "id", "name", "kind", "status", "created_at",
        }
        assert item["kind"] in ("buyer", "supplier")


# ---------- 2. Unauthenticated rejected ----------------------------------


def test_2_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.get("/admin/organizations")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 3. V1 legacy session rejected --------------------------------


def test_3_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    cookie, _csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    resp = anonymous_client.get("/admin/organizations")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 4. Platform tenant always excluded ---------------------------


def test_4_platform_tenant_excluded(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    plat = _mk_org(db_session, OrganizationKind.PLATFORM, name=f"{prefix}plat")
    buyer = _mk_org(db_session, OrganizationKind.BUYER, name=f"{prefix}buy")

    body = _list(anonymous_client, q=prefix)
    ids = {item["id"] for item in body["items"]}
    assert str(buyer.id) in ids
    assert str(plat.id) not in ids
    assert all(item["kind"] != "platform" for item in body["items"])
    assert body["total"] == 1

    # Even with an explicit (invalid) kind=platform the server ignores it
    # — the Literal query validator rejects it as 422.
    resp = anonymous_client.get(
        "/admin/organizations", params={"kind": "platform"},
    )
    assert resp.status_code == 422


# ---------- 5. Buyer and Supplier filters work ---------------------------


def test_5_kind_filter(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    _mk_org(db_session, OrganizationKind.BUYER, name=f"{prefix}b1")
    _mk_org(db_session, OrganizationKind.BUYER, name=f"{prefix}b2")
    _mk_org(db_session, OrganizationKind.SUPPLIER, name=f"{prefix}s1")

    all_rows = _list(anonymous_client, q=prefix)
    assert all_rows["total"] == 3

    buyers = _list(anonymous_client, q=prefix, kind="buyer")
    assert buyers["total"] == 2
    assert all(i["kind"] == "buyer" for i in buyers["items"])

    suppliers = _list(anonymous_client, q=prefix, kind="supplier")
    assert suppliers["total"] == 1
    assert all(i["kind"] == "supplier" for i in suppliers["items"])


# ---------- 6. Active and suspended filters work -------------------------


def test_6_status_filter(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}a",
        status=OrganizationStatus.ACTIVE,
    )
    _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}sus",
        status=OrganizationStatus.SUSPENDED,
    )

    active = _list(anonymous_client, q=prefix, status="active")
    assert active["total"] == 1
    assert active["items"][0]["status"] == "active"

    sus = _list(anonymous_client, q=prefix, status="suspended")
    assert sus["total"] == 1
    assert sus["items"][0]["status"] == "suspended"

    # Pending is not an allowed filter value.
    resp = anonymous_client.get(
        "/admin/organizations", params={"status": "pending"},
    )
    assert resp.status_code == 422


# ---------- 7. Search works ----------------------------------------------


def test_7_search(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    hit1 = _mk_org(db_session, OrganizationKind.BUYER, name=f"{prefix}alpha")
    hit2 = _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"{prefix}bravo",
    )
    # Noise row whose name does NOT contain the prefix.
    _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"noise-{uuid.uuid4().hex[:8]}",
    )

    body = _list(anonymous_client, q=prefix)
    ids = {item["id"] for item in body["items"]}
    assert ids == {str(hit1.id), str(hit2.id)}
    assert body["total"] == 2

    # Case-insensitive.
    body_upper = _list(anonymous_client, q=prefix.upper())
    assert body_upper["total"] == 2


# ---------- 8. Pagination works ------------------------------------------


def test_8_pagination(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    for i in range(3):
        _mk_org(db_session, OrganizationKind.BUYER, name=f"{prefix}{i}")

    p1 = _list(anonymous_client, q=prefix, page=1, page_size=2)
    p2 = _list(anonymous_client, q=prefix, page=2, page_size=2)

    assert p1["total"] == 3
    assert p1["total_pages"] == 2
    assert len(p1["items"]) == 2
    assert p1["page"] == 1 and p1["page_size"] == 2

    assert p2["total"] == 3
    assert len(p2["items"]) == 1
    assert p2["page"] == 2

    # No overlap between pages.
    p1_ids = {i["id"] for i in p1["items"]}
    p2_ids = {i["id"] for i in p2["items"]}
    assert p1_ids.isdisjoint(p2_ids)


# ---------- 9. Page-size limits enforced ---------------------------------


def test_9_page_size_limits(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)

    # Below minimum.
    r = anonymous_client.get(
        "/admin/organizations", params={"page_size": 0},
    )
    assert r.status_code == 422

    # Above maximum.
    r = anonymous_client.get(
        "/admin/organizations", params={"page_size": 101},
    )
    assert r.status_code == 422

    # Page < 1.
    r = anonymous_client.get(
        "/admin/organizations", params={"page": 0},
    )
    assert r.status_code == 422

    # Boundary accepted.
    r = anonymous_client.get(
        "/admin/organizations", params={"page_size": 1},
    )
    assert r.status_code == 200
    r = anonymous_client.get(
        "/admin/organizations", params={"page_size": 100},
    )
    assert r.status_code == 200


# ---------- 10. Empty results -------------------------------------------


def test_10_empty_results(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    body = _list(anonymous_client, q=f"no-match-{uuid.uuid4().hex}")
    assert body["items"] == []
    assert body["total"] == 0
    assert body["total_pages"] == 0
    assert body["page"] == 1
    assert body["page_size"] == 20


# ---------- 11. Combined filters + pagination ---------------------------


def test_11_combined_filters(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = _prefix()
    # 3 active buyers (target), 1 suspended buyer, 1 active supplier — all
    # share the prefix so q narrows us to this test's rows only.
    for i in range(3):
        _mk_org(
            db_session, OrganizationKind.BUYER, name=f"{prefix}active-b-{i}",
        )
    _mk_org(
        db_session, OrganizationKind.BUYER, name=f"{prefix}sus-b",
        status=OrganizationStatus.SUSPENDED,
    )
    _mk_org(
        db_session, OrganizationKind.SUPPLIER, name=f"{prefix}active-s",
    )

    body = _list(
        anonymous_client,
        q=prefix, kind="buyer", status="active", page=1, page_size=2,
    )
    assert body["total"] == 3
    assert body["total_pages"] == 2
    assert len(body["items"]) == 2
    assert all(i["kind"] == "buyer" for i in body["items"])
    assert all(i["status"] == "active" for i in body["items"])
