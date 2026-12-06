"""T31 MVP-3 Phase 3.6d Step 4 — PATCH /admin/users/{id} tests."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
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


def _mk_user(db: Session, *, email: str) -> User:
    u = User(email=email, password_hash=_PASSWORD_HASH)
    db.add(u)
    db.flush()
    return u


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> User:
    admin = _mk_user(db, email=f"admin-{uuid.uuid4()}@example.com")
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
    db.commit()  # release savepoint so handler commits/rollbacks don't drop fixtures
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=admin.id, current_org_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return admin


def _patch(client: TestClient, user_id, email: str):
    return client.patch(f"/admin/users/{user_id}", json={"email": email})


# ---------- 1. Successful update ----------------------------------------


def test_1_successful_email_update(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"old-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()
    new_email = f"new-{uuid.uuid4().hex[:8]}@example.com"
    resp = _patch(anonymous_client, target.id, new_email)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == str(target.id)
    assert body["email"] == new_email
    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.email == new_email


# ---------- 2. Email normalization --------------------------------------


def test_2_email_normalized_lowercase(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"base-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()
    mixed = f"MixED-{uuid.uuid4().hex[:8]}@Example.COM"
    resp = _patch(anonymous_client, target.id, "  " + mixed + "  ")
    assert resp.status_code == 200, resp.text
    assert resp.json()["email"] == mixed.strip().lower()


# ---------- 3. Duplicate email → 409 ------------------------------------


def test_3_duplicate_email_returns_409(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    held_email = f"held-{uuid.uuid4().hex[:8]}@example.com"
    _mk_user(db_session, email=held_email)
    target = _mk_user(
        db_session, email=f"target-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    # Exact match.
    r1 = _patch(anonymous_client, target.id, held_email)
    assert r1.status_code == 409
    assert r1.json() == {"detail": "email_taken"}

    # Case-insensitive match.
    r2 = _patch(anonymous_client, target.id, held_email.upper())
    assert r2.status_code == 409

    # Target's own email unchanged after failed attempts.
    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.email == target.email


# ---------- 4. Nonexistent user → generic 404 ---------------------------


def test_4_nonexistent_user_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    missing = uuid.uuid4()
    resp = _patch(
        anonymous_client, missing, f"x-{uuid.uuid4()}@example.com",
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "user_not_found"}


# ---------- 5. Unauthenticated + non-admin rejected ---------------------


def test_5_unauthenticated_and_non_admin_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    # No session → 403 (CSRF middleware runs on PATCH BEFORE the auth dep;
    # however the TestClient _CsrfTestClient attaches the CSRF header only
    # when a CSRF cookie is set, so an anonymous PATCH is a 403 from the
    # CSRF layer. Either generic 403 is acceptable here; we only assert
    # the request is refused.)
    r1 = anonymous_client.patch(
        f"/admin/users/{target.id}",
        json={"email": f"new-{uuid.uuid4()}@example.com"},
    )
    assert r1.status_code == 403

    # Non-admin V2 session.
    buyer = _mk_user(
        db_session, email=f"b-{uuid.uuid4().hex[:8]}@example.com",
    )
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
    r2 = _patch(anonymous_client, target.id,
                f"n-{uuid.uuid4()}@example.com")
    assert r2.status_code == 403
    assert r2.json() == {"detail": "platform_admin_required"}


# ---------- 6. Other fields untouched; unchanged email is a no-op -------


def test_6_other_fields_untouched_and_unchanged_is_noop(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    prefix = f"iso-{uuid.uuid4().hex[:6]}-"
    target = _mk_user(
        db_session, email=f"{prefix}target@example.com",
    )
    buyer_org = Organization(
        kind=OrganizationKind.BUYER.value, name=f"{prefix}buyer",
    )
    db_session.add(buyer_org)
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=target.id, organization_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    ))
    db_session.commit()
    original_hash = target.password_hash
    original_status = target.status
    original_created = target.created_at

    # Rename.
    new_email = f"{prefix}renamed@example.com"
    resp = _patch(anonymous_client, target.id, new_email)
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == new_email
    assert body["status"] == original_status
    # Memberships preserved and complete.
    assert len(body["memberships"]) == 1
    m = body["memberships"][0]
    assert m["organization_id"] == str(buyer_org.id)
    assert m["role"] == "buyer_owner_admin"
    # Password hash never leaks.
    assert "password" not in resp.text
    assert original_hash not in resp.text

    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.password_hash == original_hash
    assert row.status == original_status
    assert row.created_at == original_created

    # Unchanged email (case-insensitive) is a successful no-op.
    noop = _patch(anonymous_client, target.id, new_email.upper())
    assert noop.status_code == 200
    assert noop.json()["email"] == new_email


# ---------- 7. Invalid email + unexpected fields rejected ---------------


def test_7_invalid_email_and_unexpected_fields_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"v-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    # Not an email.
    r1 = anonymous_client.patch(
        f"/admin/users/{target.id}", json={"email": "not-an-email"},
    )
    assert r1.status_code == 422

    # Extra field rejected (extra="forbid").
    r2 = anonymous_client.patch(
        f"/admin/users/{target.id}",
        json={
            "email": f"ok-{uuid.uuid4()}@example.com",
            "status": "suspended",
        },
    )
    assert r2.status_code == 422

    # Empty body — missing required field.
    r3 = anonymous_client.patch(f"/admin/users/{target.id}", json={})
    assert r3.status_code == 422

    # Non-UUID path.
    r4 = anonymous_client.patch(
        "/admin/users/not-a-uuid",
        json={"email": f"n-{uuid.uuid4()}@example.com"},
    )
    assert r4.status_code == 422

    # Password / memberships / role in body → forbidden.
    r5 = anonymous_client.patch(
        f"/admin/users/{target.id}",
        json={
            "email": f"p-{uuid.uuid4()}@example.com",
            "password": "trying-to-change-pwd",
        },
    )
    assert r5.status_code == 422
