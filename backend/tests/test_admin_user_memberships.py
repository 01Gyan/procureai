"""T31 MVP-3 Phase 3.6d Step 6 — user ↔ organization membership tests."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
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


def _mk_org(
    db: Session, kind: OrganizationKind, *, name: str,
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
    admin = _mk_user(db, email=f"admin-{uuid.uuid4()}@example.com")
    plat = _mk_org(
        db, OrganizationKind.PLATFORM, name=f"platform-{uuid.uuid4()}",
    )
    _mk_membership(
        db, user=admin, org=plat, role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    db.commit()
    _login_as(
        client, user=admin, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )
    return admin, plat


def _wipe_platform_admins(db: Session) -> None:
    db.execute(
        text(
            "DELETE FROM organization_membership "
            "WHERE role = :r AND organization_id IN "
            "(SELECT id FROM organization WHERE kind = 'platform')"
        ),
        {"r": MembershipRole.PLATFORM_SUPER_ADMIN.value},
    )
    db.commit()


# ---------- 1. Successful create ----------------------------------------


def test_1_successful_membership_create(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.commit()

    resp = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "buyer_owner_admin",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["memberships"]) == 1
    m = body["memberships"][0]
    assert m["organization_id"] == str(buyer.id)
    assert m["role"] == "buyer_owner_admin"
    assert m["organization_kind"] == "buyer"


# ---------- 2. Successful remove ---------------------------------------


def test_2_successful_membership_remove(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    supplier = _mk_org(
        db_session, OrganizationKind.SUPPLIER,
        name=f"s-{uuid.uuid4().hex[:8]}",
    )
    _mk_membership(
        db_session, user=target, org=supplier,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN,
    )
    db_session.commit()

    resp = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{supplier.id}",
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["memberships"] == []
    db_session.expire_all()
    count = db_session.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(
            OrganizationMembership.user_id == target.id,
            OrganizationMembership.organization_id == supplier.id,
        )
    )
    assert count == 0


# ---------- 3. Duplicate → 409 -----------------------------------------


def test_3_duplicate_membership_409(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    _mk_membership(
        db_session, user=target, org=buyer,
        role=MembershipRole.PROCUREMENT_OFFICER,
    )
    db_session.commit()

    # Same pair with same role.
    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "procurement_officer",
        },
    )
    assert r1.status_code == 409
    assert r1.json() == {"detail": "membership_exists"}

    # Same pair with a different (valid-for-kind) role is still a PK
    # collision — composite PK is (user, org); role is not in PK.
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "buyer_approver",
        },
    )
    assert r2.status_code == 409
    assert r2.json() == {"detail": "membership_exists"}


# ---------- 4. Role ↔ kind matrix --------------------------------------


def test_4_role_kind_matrix_enforced(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    supplier = _mk_org(
        db_session, OrganizationKind.SUPPLIER,
        name=f"s-{uuid.uuid4().hex[:8]}",
    )
    plat = _mk_org(
        db_session, OrganizationKind.PLATFORM,
        name=f"p-{uuid.uuid4().hex[:8]}",
    )
    db_session.commit()

    # platform_super_admin on a buyer org → rejected.
    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "platform_super_admin",
        },
    )
    assert r1.status_code == 400
    assert r1.json() == {"detail": "role_organization_kind_mismatch"}

    # buyer_owner_admin on a supplier org → rejected.
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(supplier.id),
            "role": "buyer_owner_admin",
        },
    )
    assert r2.status_code == 400

    # supplier_quotation_user on a platform org → rejected.
    r3 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(plat.id),
            "role": "supplier_quotation_user",
        },
    )
    assert r3.status_code == 400

    # Matching combination accepted.
    r4 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "buyer_approver",
        },
    )
    assert r4.status_code == 201

    # Unknown role string → schema 422.
    r5 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "not_a_role",
        },
    )
    assert r5.status_code == 422


# ---------- 5. Missing user / org --------------------------------------


def test_5_missing_user_and_org_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.commit()

    # Missing user.
    r1 = anonymous_client.post(
        f"/admin/users/{uuid.uuid4()}/memberships",
        json={"organization_id": str(buyer.id), "role": "buyer_owner_admin"},
    )
    assert r1.status_code == 404
    assert r1.json() == {"detail": "user_not_found"}

    # Missing org.
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(uuid.uuid4()),
            "role": "buyer_owner_admin",
        },
    )
    assert r2.status_code == 404
    assert r2.json() == {"detail": "organization_not_found"}

    # Membership that doesn't exist on DELETE.
    r3 = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{buyer.id}",
    )
    assert r3.status_code == 404
    assert r3.json() == {"detail": "membership_not_found"}

    # Missing user on DELETE.
    r4 = anonymous_client.delete(
        f"/admin/users/{uuid.uuid4()}/memberships/{buyer.id}",
    )
    assert r4.status_code == 404
    assert r4.json() == {"detail": "user_not_found"}


# ---------- 6. Last admin cannot be removed ----------------------------


def test_6_last_platform_admin_cannot_be_removed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _wipe_platform_admins(db_session)
    admin, plat = _mk_platform_admin_session(anonymous_client, db_session)

    resp = anonymous_client.delete(
        f"/admin/users/{admin.id}/memberships/{plat.id}",
    )
    assert resp.status_code == 409
    assert resp.json() == {"detail": "last_platform_admin"}

    db_session.expire_all()
    still_there = db_session.get(OrganizationMembership, (admin.id, plat.id))
    assert still_there is not None


# ---------- 7. One of multiple admins can be removed -------------------


def test_7_one_of_multiple_admins_can_be_removed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _wipe_platform_admins(db_session)
    admin, plat = _mk_platform_admin_session(anonymous_client, db_session)
    second = _mk_user(
        db_session, email=f"sec-{uuid.uuid4().hex[:8]}@example.com",
    )
    _mk_membership(
        db_session, user=second, org=plat,
        role=MembershipRole.PLATFORM_SUPER_ADMIN,
    )
    db_session.commit()

    r1 = anonymous_client.delete(
        f"/admin/users/{second.id}/memberships/{plat.id}",
    )
    assert r1.status_code == 200
    assert r1.json()["memberships"] == []

    # Now admin is last → refused.
    r2 = anonymous_client.delete(
        f"/admin/users/{admin.id}/memberships/{plat.id}",
    )
    assert r2.status_code == 409
    assert r2.json() == {"detail": "last_platform_admin"}


# ---------- 8. Unauth + non-admin --------------------------------------


def test_8_unauth_and_non_admin_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.commit()

    # No session.
    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={"organization_id": str(buyer.id), "role": "buyer_owner_admin"},
    )
    assert r1.status_code == 403
    r2 = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{buyer.id}",
    )
    assert r2.status_code == 403

    # Non-admin session.
    buyer_user = _mk_user(
        db_session, email=f"b-{uuid.uuid4().hex[:8]}@example.com",
    )
    _mk_membership(
        db_session, user=buyer_user, org=buyer,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    db_session.commit()
    _login_as(
        anonymous_client, user=buyer_user, org=buyer,
        role=MembershipRole.BUYER_OWNER_ADMIN.value,
    )
    r3 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={"organization_id": str(buyer.id), "role": "procurement_officer"},
    )
    assert r3.status_code == 403
    assert r3.json() == {"detail": "platform_admin_required"}


# ---------- 9. Unrelated memberships + user fields untouched ----------


def test_9_other_state_untouched(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer1 = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b1-{uuid.uuid4().hex[:8]}",
    )
    buyer2 = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b2-{uuid.uuid4().hex[:8]}",
    )
    _mk_membership(
        db_session, user=target, org=buyer1,
        role=MembershipRole.BUYER_OWNER_ADMIN,
    )
    db_session.commit()
    original_email = target.email
    original_hash = target.password_hash
    original_status = target.status

    # Add second membership.
    r1 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer2.id),
            "role": "procurement_officer",
        },
    )
    assert r1.status_code == 201

    # Remove ONLY buyer1 — buyer2 must remain.
    r2 = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{buyer1.id}",
    )
    assert r2.status_code == 200
    body = r2.json()
    assert len(body["memberships"]) == 1
    assert body["memberships"][0]["organization_id"] == str(buyer2.id)
    assert body["email"] == original_email
    assert body["status"] == original_status
    assert "password" not in r2.text
    assert original_hash not in r2.text

    db_session.expire_all()
    row = db_session.scalar(select(User).where(User.id == target.id))
    assert row.email == original_email
    assert row.password_hash == original_hash
    assert row.status == original_status


# ---------- 10. UUID / payload validation + idempotency ---------------


def test_10_uuid_and_payload_validation_and_idempotency(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin_session(anonymous_client, db_session)
    target = _mk_user(
        db_session, email=f"t-{uuid.uuid4().hex[:8]}@example.com",
    )
    buyer = _mk_org(
        db_session, OrganizationKind.BUYER,
        name=f"b-{uuid.uuid4().hex[:8]}",
    )
    db_session.commit()

    # Invalid user UUID in path.
    r1 = anonymous_client.post(
        "/admin/users/not-a-uuid/memberships",
        json={"organization_id": str(buyer.id), "role": "buyer_owner_admin"},
    )
    assert r1.status_code == 422

    # Invalid org UUID in body.
    r2 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={"organization_id": "not-a-uuid", "role": "buyer_owner_admin"},
    )
    assert r2.status_code == 422

    # Extra field.
    r3 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={
            "organization_id": str(buyer.id),
            "role": "buyer_owner_admin",
            "sneaky": "status=suspended",
        },
    )
    assert r3.status_code == 422

    # Missing role.
    r4 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={"organization_id": str(buyer.id)},
    )
    assert r4.status_code == 422

    # Create then DELETE twice — second DELETE is a clean 404
    # (strict non-idempotent delete; the first succeeds).
    r5 = anonymous_client.post(
        f"/admin/users/{target.id}/memberships",
        json={"organization_id": str(buyer.id), "role": "buyer_owner_admin"},
    )
    assert r5.status_code == 201
    r6 = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{buyer.id}",
    )
    assert r6.status_code == 200
    r7 = anonymous_client.delete(
        f"/admin/users/{target.id}/memberships/{buyer.id}",
    )
    assert r7.status_code == 404
    assert r7.json() == {"detail": "membership_not_found"}
