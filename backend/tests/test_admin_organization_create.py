"""T31 MVP-3 Phase 3.6c Step 3.2 — POST /admin/organizations tests.

Mirrors the Step 1/2 fixture conventions: ``anonymous_client`` +
``db_session`` with nested-savepoint rollback. Per-test unique name
prefix isolates assertions from any pre-existing seeded rows in the
disposable ``procureai_t31_dryrun`` DB. Requires migration 0009
(``uq_organization_name_per_kind``) applied against the target DB.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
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
_PASSWORD_HASH = hash_password("unused-in-admin-org-create-tests")


# ---------- Factories -----------------------------------------------------


def _unique(label: str = "org") -> str:
    return f"t31c-{label}-{uuid.uuid4().hex[:10]}"


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization]:
    user = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    db.add(user)
    platform_org = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"platform-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(platform_org)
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


def _post(client: TestClient, **body) -> dict:
    return client.post("/admin/organizations", json=body)  # type: ignore[return-value]


# ---------- 1. Create buyer ----------------------------------------------


def test_1_create_buyer(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("buy")
    resp = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "id", "name", "kind", "status", "created_at",
    }
    assert body["name"] == name
    assert body["kind"] == "buyer"
    assert body["status"] == "active"
    uuid.UUID(body["id"])  # server-generated UUID


# ---------- 2. Create supplier -------------------------------------------


def test_2_create_supplier(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("sup"), "kind": "supplier"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["kind"] == "supplier"


# ---------- 3. Status always active --------------------------------------


def test_3_status_always_active(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("act"), "kind": "buyer"},
    )
    assert resp.status_code == 201
    # Even if we were to send status, it must be rejected (test 13).
    assert resp.json()["status"] == "active"


# ---------- 4. Name is trimmed -------------------------------------------


def test_4_name_trimmed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    bare = _unique("trim")
    resp = anonymous_client.post(
        "/admin/organizations",
        json={"name": f"   {bare}   ", "kind": "buyer"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == bare


# ---------- 5. Empty / whitespace-only rejected --------------------------


def test_5_empty_or_whitespace_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    # Empty — Pydantic min_length catches this → 422.
    r = anonymous_client.post(
        "/admin/organizations", json={"name": "", "kind": "buyer"},
    )
    assert r.status_code == 422
    # Whitespace-only — Pydantic lets it through, server-side strip catches.
    r = anonymous_client.post(
        "/admin/organizations", json={"name": "   ", "kind": "buyer"},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "organization_name_required"


# ---------- 6. Length cap after trim -------------------------------------


def test_6_length_cap(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    # 200 chars exactly — accepted.
    name_200 = "a" * 200
    r = anonymous_client.post(
        "/admin/organizations", json={"name": name_200, "kind": "buyer"},
    )
    assert r.status_code == 201, r.text
    # 201 chars — rejected by Pydantic max_length → 422.
    r = anonymous_client.post(
        "/admin/organizations",
        json={"name": "b" * 201, "kind": "buyer"},
    )
    assert r.status_code == 422


# ---------- 7. Same-kind duplicate → 409 ---------------------------------


def test_7_same_kind_duplicate(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("dup")
    r1 = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert r1.status_code == 201, r1.text
    r2 = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert r2.status_code == 409
    assert r2.json() == {"detail": "organization_name_taken"}


# ---------- 8. Case-insensitive duplicate → 409 --------------------------


def test_8_case_insensitive_duplicate(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("case")
    r1 = anonymous_client.post(
        "/admin/organizations",
        json={"name": name.lower(), "kind": "supplier"},
    )
    assert r1.status_code == 201, r1.text
    r2 = anonymous_client.post(
        "/admin/organizations",
        json={"name": name.upper(), "kind": "supplier"},
    )
    assert r2.status_code == 409
    assert r2.json()["detail"] == "organization_name_taken"


# ---------- 9. Whitespace-normalized duplicate → 409 ---------------------


def test_9_whitespace_normalized_duplicate(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("ws")
    r1 = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert r1.status_code == 201, r1.text
    r2 = anonymous_client.post(
        "/admin/organizations",
        json={"name": f"  {name}  ", "kind": "buyer"},
    )
    assert r2.status_code == 409


# ---------- 10. Buyer + Supplier may share a name ------------------------


def test_10_buyer_and_supplier_can_share_name(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("shared")
    r1 = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    r2 = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "supplier"},
    )
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 201, r2.text
    assert r1.json()["id"] != r2.json()["id"]


# ---------- 11. Suspended existing org still blocks duplicate -----------


def test_11_suspended_blocks_duplicate(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("sus")
    # Seed a SUSPENDED buyer directly via the ORM (endpoint only creates
    # active rows). Exercises the index predicate including status.
    db_session.add(Organization(
        kind=OrganizationKind.BUYER.value, name=name,
        status=OrganizationStatus.SUSPENDED.value,
    ))
    db_session.flush()

    r = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "organization_name_taken"


# ---------- 12. Platform kind rejected -----------------------------------


def test_12_platform_kind_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    r = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("plat"), "kind": "platform"},
    )
    assert r.status_code == 422


# ---------- 13. Privileged fields rejected -------------------------------


def test_13_privileged_fields_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    for extra in [
        {"status": "suspended"},
        {"id": str(uuid.uuid4())},
        {"organization_id": str(uuid.uuid4())},
        {"role": "platform_super_admin"},
        {"membership": {"user_id": str(uuid.uuid4())}},
        {"created_at": "2020-01-01T00:00:00Z"},
    ]:
        body = {"name": _unique("priv"), "kind": "buyer", **extra}
        r = anonymous_client.post("/admin/organizations", json=body)
        assert r.status_code == 422, (extra, r.text)


# ---------- 14. Unauthenticated → 403 ------------------------------------


def test_14_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    r = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("unauth"), "kind": "buyer"},
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "platform_admin_required"}


# ---------- 15. V1 legacy session → 403 ----------------------------------


def test_15_v1_legacy_session_rejected(
    anonymous_client: TestClient,
) -> None:
    # Set BOTH cookies so the request clears the CSRF middleware (which
    # guards every unsafe method) and reaches require_platform_super_admin.
    # _CsrfTestClient auto-attaches X-CSRF-Token from CSRF_COOKIE.
    cookie, csrf, _iat = _issue_session(_SECRET, "testuser1")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    r = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("v1"), "kind": "buyer"},
    )
    assert r.status_code == 403
    assert r.json() == {"detail": "platform_admin_required"}


# ---------- 16. No membership/owner auto-created -------------------------


def test_16_no_membership_or_user_auto_created(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    users_before = int(db_session.scalar(
        select(func.count()).select_from(User)
    ) or 0)
    memberships_before = int(db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
    ) or 0)

    r = anonymous_client.post(
        "/admin/organizations",
        json={"name": _unique("owner"), "kind": "buyer"},
    )
    assert r.status_code == 201, r.text

    users_after = int(db_session.scalar(
        select(func.count()).select_from(User)
    ) or 0)
    memberships_after = int(db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
    ) or 0)

    assert users_after == users_before
    assert memberships_after == memberships_before


# ---------- 17. DB-level uniqueness is authoritative --------------------


def test_17_db_level_uniqueness_is_authoritative(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """The existing TestClient uses a single shared savepoint, so true
    concurrency can't be exercised here. We instead confirm the unique
    constraint lives at the DB layer by inserting a duplicate directly
    via the ORM (bypassing the endpoint's Python-side strip) and
    asserting Postgres raises IntegrityError on flush."""
    _mk_platform_admin_session(anonymous_client, db_session)
    name = _unique("dblevel")
    r = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
    )
    assert r.status_code == 201, r.text

    db_session.add(Organization(
        kind=OrganizationKind.BUYER.value,
        # Different case + padding — the functional index normalises both.
        name=f"  {name.upper()}  ",
        status=OrganizationStatus.ACTIVE.value,
    ))
    try:
        db_session.flush()
    except IntegrityError:
        db_session.rollback()
    else:
        raise AssertionError(
            "DB accepted a case-/whitespace-variant duplicate — "
            "uq_organization_name_per_kind is not enforcing per-kind "
            "uniqueness at the database layer."
        )
