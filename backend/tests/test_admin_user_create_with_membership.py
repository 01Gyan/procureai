"""T31 MVP-3 Phase 3.6d Step 7 — POST /admin/users with optional
``initial_membership``. Step 3 tests still cover the no-membership path;
these tests focus on the new atomic create-with-membership flow.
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
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("unused-admin-seat")


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> None:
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
    db.commit()
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=admin.id, current_org_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


def _user_count_for(db: Session, email: str) -> int:
    return int(db.scalar(
        select(func.count()).select_from(User).where(User.email == email)
    ) or 0)


# ---------- 1. No-membership path still works (backward compatible) ----


def test_1_without_membership_still_works(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    email = f"solo-{uuid.uuid4().hex[:8]}@example.com"
    resp = anonymous_client.post(
        "/admin/users", json={"email": email, "password": "strong-pwd-123"},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["memberships"] == []


# ---------- 2. Valid initial_membership creates both rows --------------


def test_2_with_valid_initial_membership(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    buyer = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(buyer)
    db_session.commit()
    email = f"with-{uuid.uuid4().hex[:8]}@example.com"

    resp = anonymous_client.post(
        "/admin/users",
        json={
            "email": email,
            "password": "strong-pwd-123",
            "initial_membership": {
                "organization_id": str(buyer.id),
                "role": "buyer_owner_admin",
            },
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == email
    assert len(body["memberships"]) == 1
    m = body["memberships"][0]
    assert m["organization_id"] == str(buyer.id)
    assert m["role"] == "buyer_owner_admin"
    assert m["organization_kind"] == "buyer"

    # Both rows actually persisted.
    db_session.expire_all()
    new_uid = uuid.UUID(body["id"])
    assert db_session.get(User, new_uid) is not None
    assert db_session.get(OrganizationMembership, (new_uid, buyer.id)) is not None


# ---------- 3. Invalid role↔kind rolls back the user -------------------


def test_3_role_kind_mismatch_rolls_back_user(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    supplier = Organization(
        kind=OrganizationKind.SUPPLIER.value,
        name=f"s-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(supplier)
    db_session.commit()
    email = f"bad-{uuid.uuid4().hex[:8]}@example.com"

    resp = anonymous_client.post(
        "/admin/users",
        json={
            "email": email,
            "password": "strong-pwd-123",
            "initial_membership": {
                "organization_id": str(supplier.id),
                "role": "buyer_owner_admin",  # buyer role on supplier org
            },
        },
    )
    assert resp.status_code == 400
    assert resp.json() == {"detail": "role_organization_kind_mismatch"}

    # No user and no membership row left behind.
    db_session.expire_all()
    assert _user_count_for(db_session, email) == 0
    mem_count = db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == supplier.id)
    )
    assert mem_count == 0


# ---------- 4. Missing organization rolls back the user ----------------


def test_4_missing_org_rolls_back_user(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    email = f"ghost-{uuid.uuid4().hex[:8]}@example.com"

    resp = anonymous_client.post(
        "/admin/users",
        json={
            "email": email,
            "password": "strong-pwd-123",
            "initial_membership": {
                "organization_id": str(uuid.uuid4()),
                "role": "buyer_owner_admin",
            },
        },
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "organization_not_found"}

    db_session.expire_all()
    assert _user_count_for(db_session, email) == 0


# ---------- 5. Duplicate email still 409, rolls back membership too ---


def test_5_duplicate_email_rolls_back_membership(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    buyer = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(buyer)
    db_session.commit()
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"

    # Seed the user (no initial membership).
    first = anonymous_client.post(
        "/admin/users", json={"email": email, "password": "strong-pwd-123"},
    )
    assert first.status_code == 201
    mem_before = db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == buyer.id)
    )

    # Repeat with initial_membership → must 409 and leave membership count untouched.
    again = anonymous_client.post(
        "/admin/users",
        json={
            "email": email,
            "password": "another-pwd-456",
            "initial_membership": {
                "organization_id": str(buyer.id),
                "role": "procurement_officer",
            },
        },
    )
    assert again.status_code == 409
    assert again.json() == {"detail": "email_taken"}

    db_session.expire_all()
    mem_after = db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == buyer.id)
    )
    assert mem_after == mem_before
