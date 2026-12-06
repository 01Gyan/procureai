"""T31 MVP-3 Phase 3.6d Step 8 — POST /admin/users/{id}/password-reset."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.admin import _PASSWORD_RESET_LIMITER
from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.user import User
from app.security.passwords import hash_password, verify_password

_SECRET = "test-session-secret-0123456789abcdef"
_PASSWORD_HASH = hash_password("admin-seed-pwd")


@pytest.fixture(autouse=True)
def _reset_pw_limiter():
    _PASSWORD_RESET_LIMITER._state.clear()
    _PASSWORD_RESET_LIMITER._last_sweep = (
        _PASSWORD_RESET_LIMITER._now()
        - _PASSWORD_RESET_LIMITER._sweep_cooldown
    )
    yield
    _PASSWORD_RESET_LIMITER._state.clear()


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
    db.commit()
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=admin.id, current_org_id=plat.id,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
        username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return admin


# ---------- 1. Successful reset ---------------------------------------


def test_1_successful_reset_argon2id_hash(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()
    original_hash = target.password_hash

    resp = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "brand-new-pwd-123"},
    )
    assert resp.status_code == 204
    assert resp.text == ""

    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.password_hash.startswith("$argon2id$")
    assert row.password_hash != original_hash
    assert verify_password("brand-new-pwd-123", row.password_hash)


# ---------- 2. Unauthenticated + non-admin rejected -------------------


def test_2_unauth_and_non_admin_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "another-pwd-123"},
    )
    assert r1.status_code == 403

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
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "another-pwd-123"},
    )
    assert r2.status_code == 403
    assert r2.json() == {"detail": "platform_admin_required"}


# ---------- 3. Missing user → 404 -------------------------------------


def test_3_missing_user_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    missing = uuid.uuid4()
    resp = anonymous_client.post(
        f"/admin/users/{missing}/password-reset",
        json={"password": "brand-new-pwd-123"},
    )
    assert resp.status_code == 404
    assert resp.json() == {"detail": "user_not_found"}


# ---------- 4. Invalid / weak password rejected -----------------------


def test_4_invalid_password_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()
    original_hash = target.password_hash

    # Too short.
    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "ab"},
    )
    assert r1.status_code == 422

    # Missing password.
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset", json={},
    )
    assert r2.status_code == 422

    # Extra field.
    r3 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "strong-pwd-123", "email": "hacker@example.com"},
    )
    assert r3.status_code == 422

    # Whitespace-only.
    r4 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "        "},
    )
    assert r4.status_code == 422
    assert r4.json() == {"detail": "password_required"}

    # None of the above wrote to the hash column.
    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.password_hash == original_hash


# ---------- 5. Rate limit → 429 ---------------------------------------


def test_5_rate_limit_returns_429(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    for i in range(5):
        r = anonymous_client.post(
            f"/admin/users/{target.id}/password-reset",
            json={"password": f"pwd-attempt-{i}-xyz"},
        )
        assert r.status_code == 204, f"call {i + 1} unexpected: {r.status_code} {r.text}"

    # 6th call throttled.
    r6 = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "pwd-attempt-6-xyz"},
    )
    assert r6.status_code == 429
    assert r6.json() == {"detail": "too_many_attempts"}


# ---------- 6. Email, status, memberships, hash privacy ---------------


def test_6_other_fields_untouched_and_no_hash_leak(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer_org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(buyer_org)
    db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=target.id, organization_id=buyer_org.id,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    ))
    db_session.commit()
    original_email = target.email
    original_status = target.status

    resp = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": "fresh-secret-value-123"},
    )
    assert resp.status_code == 204
    # 204 has no body.
    assert resp.text == ""
    assert "password" not in resp.text
    assert "$argon2id$" not in resp.text
    assert "fresh-secret-value-123" not in resp.text

    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.email == original_email
    assert row.status == original_status
    # Membership still present with original role.
    mem = db_session.get(
        OrganizationMembership, (target.id, buyer_org.id),
    )
    assert mem is not None
    assert mem.role == "buyer_owner_admin"
