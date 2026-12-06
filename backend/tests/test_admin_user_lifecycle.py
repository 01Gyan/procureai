"""T31 MVP-3 Phase 3.6d Step 5 — suspend / activate user tests."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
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
_PASSWORD_HASH = hash_password("unused-admin-seat")


def _mk_user(
    db: Session, *, email: str, status: UserStatus = UserStatus.ACTIVE,
) -> User:
    u = User(email=email, password_hash=_PASSWORD_HASH, status=status.value)
    db.add(u)
    db.flush()
    return u


def _mk_platform_org(db: Session) -> Organization:
    org = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"platform-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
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


def _login_as(client: TestClient, *, user: User, org: Organization, role: str) -> None:
    cookie, csrf, _iat = _issue_session_v2(
        _SECRET,
        user_id=user.id, current_org_id=org.id,
        role=role, username=user.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


def _mk_platform_admin_session(
    client: TestClient, db: Session,
) -> tuple[User, Organization]:
    """Create a platform tenant + one platform-super-admin + attach cookies.
    Commits so the handler's own tx boundary doesn't drop the fixture."""
    admin = _mk_user(db, email=f"admin-{uuid.uuid4()}@example.com")
    plat = _mk_platform_org(db)
    _mk_membership(
        db, user=admin, org=plat, role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    db.commit()
    _login_as(
        client, user=admin, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )
    return admin, plat


# ---------- 1. Suspend active user, activate suspended user ------------


def test_1_successful_suspend_then_activate(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"tgt-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    r1 = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert r1.status_code == 200, r1.text
    assert r1.json()["status"] == "suspended"

    r2 = anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert r2.status_code == 200
    assert r2.json()["status"] == "active"


# ---------- 2. Idempotent ---------------------------------------------


def test_2_idempotent(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"tgt-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    # Already active → activate is a no-op success.
    r1 = anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert r1.status_code == 200
    assert r1.json()["status"] == "active"

    # Suspend, then suspend again.
    r2 = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert r2.status_code == 200
    r3 = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert r3.status_code == 200
    assert r3.json()["status"] == "suspended"


# ---------- 3. Missing user → 404 -------------------------------------


def test_3_nonexistent_user_returns_generic_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    missing = uuid.uuid4()
    r1 = anonymous_client.patch(f"/admin/users/{missing}/suspend")
    assert r1.status_code == 404
    assert r1.json() == {"detail": "user_not_found"}
    r2 = anonymous_client.patch(f"/admin/users/{missing}/activate")
    assert r2.status_code == 404
    assert r2.json() == {"detail": "user_not_found"}


# ---------- 4. Last platform admin CANNOT be suspended ----------------


def test_4_last_platform_admin_cannot_be_suspended(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """The acting admin IS the only active platform-super-admin — the
    handler must refuse self-suspend with 409 last_platform_admin.
    ``_hide_pre_seeded_platform_rows`` isn't in this file; the Phase 3.5
    seeded admin would otherwise count as another admin, so the fixture
    deletes any existing platform admins inside the savepoint before
    creating its own."""
    db_session.execute(
        text(
            "DELETE FROM organization_membership "
            "WHERE role = :r AND organization_id IN "
            "(SELECT id FROM organization WHERE kind = 'platform')"
        ),
        {"r": MembershipRole.PLATFORM_SUPER_ADMIN.value},
    )
    db_session.commit()
    admin, _plat = _mk_platform_admin_session(anonymous_client, db_session)

    resp = anonymous_client.patch(f"/admin/users/{admin.id}/suspend")
    assert resp.status_code == 409
    assert resp.json() == {"detail": "last_platform_admin"}

    # Admin row still active.
    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == admin.id))
    assert row.status == "active"


# ---------- 5. One of multiple platform admins CAN be suspended -------


def test_5_one_of_multiple_admins_can_be_suspended(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    db_session.execute(
        text(
            "DELETE FROM organization_membership "
            "WHERE role = :r AND organization_id IN "
            "(SELECT id FROM organization WHERE kind = 'platform')"
        ),
        {"r": MembershipRole.PLATFORM_SUPER_ADMIN.value},
    )
    db_session.commit()
    admin, plat = _mk_platform_admin_session(anonymous_client, db_session)
    second = _mk_user(
        db_session, email=f"sec-{uuid.uuid4().hex[:8]}@example.com",
    )
    _mk_membership(
        db_session, user=second, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    db_session.commit()

    # Suspend the second admin — allowed, one admin remains.
    r = anonymous_client.patch(f"/admin/users/{second.id}/suspend")
    assert r.status_code == 200
    assert r.json()["status"] == "suspended"

    # Now the acting admin IS the last → self-suspend refused.
    r2 = anonymous_client.patch(f"/admin/users/{admin.id}/suspend")
    assert r2.status_code == 409
    assert r2.json() == {"detail": "last_platform_admin"}


# ---------- 6. Unauth + non-admin -------------------------------------


def test_6_unauth_and_non_admin_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    db_session.commit()

    # No session → 403.
    r1 = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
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
    _mk_membership(
        db_session, user=buyer, org=org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    db_session.commit()
    _login_as(
        anonymous_client, user=buyer, org=org,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    )
    r2 = anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert r2.status_code == 403
    assert r2.json() == {"detail": "platform_admin_required"}


# ---------- 7. Other fields untouched ---------------------------------


def test_7_other_fields_untouched(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"fix-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer_org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"buy-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(buyer_org)
    db_session.flush()
    _mk_membership(
        db_session, user=target, org=buyer_org,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    db_session.commit()
    original_hash = target.password_hash
    original_email = target.email

    resp = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "suspended"
    assert body["email"] == original_email
    assert len(body["memberships"]) == 1
    assert body["memberships"][0]["role"] == "buyer_owner_admin"
    assert "password" not in resp.text
    assert original_hash not in resp.text

    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.password_hash == original_hash
    assert row.email == original_email


# ---------- 8. Concurrency protection ---------------------------------


def test_8_concurrent_suspend_cannot_zero_out_admins(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Two concurrent suspend calls targeting the only two remaining
    active platform super admins must not both succeed. The advisory
    lock inside ``suspend_user`` serialises the last-admin check; the
    second request runs against DB state that already reflects the
    first commit, sees itself as the last, and is refused.

    TestClient runs requests synchronously, so this does not prove
    *parallel* safety by itself; it does prove the correctness invariant
    (never zero admins) holds when the DB state mutates between calls.
    True parallel exercise would need a multi-connection harness that
    this repo does not ship.
    """
    db_session.execute(
        text(
            "DELETE FROM organization_membership "
            "WHERE role = :r AND organization_id IN "
            "(SELECT id FROM organization WHERE kind = 'platform')"
        ),
        {"r": MembershipRole.PLATFORM_SUPER_ADMIN.value},
    )
    db_session.commit()
    admin_a, plat = _mk_platform_admin_session(anonymous_client, db_session)
    admin_b = _mk_user(
        db_session, email=f"b-{uuid.uuid4().hex[:8]}@example.com",
    )
    _mk_membership(
        db_session, user=admin_b, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    db_session.commit()

    # First call: admin_b suspended (admin_a remains).
    r1 = anonymous_client.patch(f"/admin/users/{admin_b.id}/suspend")
    assert r1.status_code == 200

    # Second call: admin_a is now the last → refused.
    r2 = anonymous_client.patch(f"/admin/users/{admin_a.id}/suspend")
    assert r2.status_code == 409
    assert r2.json() == {"detail": "last_platform_admin"}

    # DB invariant: at least one active platform-super-admin remains.
    db_session.expire_all()
    remaining = db_session.scalar(text(
        "SELECT COUNT(*) FROM organization_membership m "
        "JOIN organization o ON o.id = m.organization_id "
        "JOIN app_user u ON u.id = m.user_id "
        "WHERE m.role = :r AND o.kind = 'platform' "
        "AND o.status = 'active' AND u.status = 'active'"
    ), {"r": MembershipRole.PLATFORM_SUPER_ADMIN.value})
    assert remaining >= 1
