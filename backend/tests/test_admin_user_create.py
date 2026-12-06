"""T31 MVP-3 Phase 3.6d Step 3 — POST /admin/users tests.

Create user with no membership. All tests run inside the shared
nested-savepoint ``db_session`` fixture; every INSERT rolls back at
teardown.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User
from app.security.passwords import hash_password, verify_password

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-admin-seat")


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> User:
    admin = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    db.add(admin)
    plat = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"platform-{uuid.uuid4()}",
    )
    db.add(plat)
    db.flush()
    db.add(OrganizationMembership(
        user_id=admin.id, organization_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    ))
    db.commit()  # release savepoint so handler's own commit doesn't nest-rollback fixtures
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=admin.id, current_org_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return admin


def _create(client: TestClient, email: str, password: str = "strong-pwd-123"):
    return client.post(
        "/admin/users",
        json={"email": email, "password": password},
    )


# ---------- 1. Successful create -----------------------------------------


def test_1_successful_create(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    email = f"new-{uuid.uuid4().hex[:10]}@example.com"
    resp = _create(anonymous_client, email)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert set(body.keys()) == {
        "id", "email", "status", "created_at", "memberships",
    }
    assert body["email"] == email
    assert body["status"] == "active"
    assert body["memberships"] == []
    # Row actually persisted + password stored as Argon2id hash, not plaintext.
    row = db_session.scalar(select(User).where(User.id == uuid.UUID(body["id"])))
    assert row is not None
    assert row.password_hash.startswith("$argon2id$")
    assert verify_password("strong-pwd-123", row.password_hash)


# ---------- 2. Email normalization ---------------------------------------


def test_2_email_normalized_lowercase(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    mixed = f"MixED-{uuid.uuid4().hex[:8]}@Example.COM"
    resp = _create(anonymous_client, "  " + mixed + "  ")
    assert resp.status_code == 201, resp.text
    assert resp.json()["email"] == mixed.strip().lower()


# ---------- 3. Duplicate email → 409 -------------------------------------


def test_3_duplicate_email_returns_409(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    email = f"dup-{uuid.uuid4().hex[:10]}@example.com"
    first = _create(anonymous_client, email)
    assert first.status_code == 201

    # Exact repeat.
    again = _create(anonymous_client, email)
    assert again.status_code == 409
    assert again.json() == {"detail": "email_taken"}

    # Case-insensitive collision.
    upper = _create(anonymous_client, email.upper())
    assert upper.status_code == 409
    assert upper.json() == {"detail": "email_taken"}


# ---------- 4. Invalid email → 422 ---------------------------------------


def test_4_invalid_email_returns_422(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    resp = anonymous_client.post(
        "/admin/users", json={"email": "not-an-email", "password": "abc12"},
    )
    assert resp.status_code == 422


# ---------- 5. Missing / invalid request fields --------------------------


def test_5_missing_fields_and_short_password(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    # Missing password.
    r1 = anonymous_client.post(
        "/admin/users", json={"email": f"m-{uuid.uuid4()}@example.com"},
    )
    assert r1.status_code == 422

    # Password too short.
    r2 = anonymous_client.post(
        "/admin/users",
        json={"email": f"s-{uuid.uuid4()}@example.com", "password": "ab"},
    )
    assert r2.status_code == 422

    # Extra field rejected (extra="forbid").
    r3 = anonymous_client.post(
        "/admin/users",
        json={
            "email": f"x-{uuid.uuid4()}@example.com",
            "password": "strong-pwd-123",
            "status": "suspended",
        },
    )
    assert r3.status_code == 422

    # Whitespace-only password.
    r4 = anonymous_client.post(
        "/admin/users",
        json={"email": f"w-{uuid.uuid4()}@example.com", "password": "     "},
    )
    assert r4.status_code == 422
    assert r4.json() == {"detail": "password_required"}


# ---------- 6. Unauthenticated rejected ----------------------------------


def test_6_unauthenticated_rejected(
    anonymous_client: TestClient,
) -> None:
    resp = anonymous_client.post(
        "/admin/users",
        json={
            "email": f"a-{uuid.uuid4()}@example.com",
            "password": "strong-pwd-123",
        },
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 7. Non-admin role rejected -----------------------------------


def test_7_non_admin_role_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    buyer = User(
        email=f"buyer-{uuid.uuid4()}@example.com",
        password_hash=_PASSWORD_HASH,
    )
    db_session.add(buyer)
    org = Organization(
        kind=OrganizationKind.BUYER.value, name=f"b-{uuid.uuid4()}",
    )
    db_session.add(org)
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=buyer.id, organization_id=org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    ))
    db_session.commit()
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=buyer.id, current_org_id=org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
        username=buyer.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    resp = _create(anonymous_client, f"n-{uuid.uuid4()}@example.com")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "platform_admin_required"}


# ---------- 8. No org or membership created; no sensitive fields --------


def test_8_no_side_effects_and_no_sensitive_fields(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    org_before = int(
        db_session.scalar(select(func.count()).select_from(Organization)) or 0
    )
    mem_before = int(
        db_session.scalar(
            select(func.count()).select_from(OrganizationMembership)
        ) or 0
    )
    email = f"iso-{uuid.uuid4().hex[:10]}@example.com"
    resp = _create(anonymous_client, email, password="longer-pwd-xyz")
    assert resp.status_code == 201

    # No new organization.
    org_after = int(
        db_session.scalar(select(func.count()).select_from(Organization)) or 0
    )
    assert org_after == org_before

    # No membership for the new user.
    new_uid = uuid.UUID(resp.json()["id"])
    their_memberships = db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.user_id == new_uid)
    )
    assert their_memberships == 0
    # Total memberships unchanged.
    mem_after = int(
        db_session.scalar(
            select(func.count()).select_from(OrganizationMembership)
        ) or 0
    )
    assert mem_after == mem_before

    # Response carries no credentials.
    text = resp.text
    assert "password" not in text
    assert "password_hash" not in text
    assert "longer-pwd-xyz" not in text
    assert "$argon2id$" not in text
