"""T31 Phase 3.6h — self-registration + approval + invitation.

Covers:
 - buyer/supplier public submit (happy + enumeration-safe duplicate)
 - public submit rejects platform-role injection / arbitrary org_id
 - admin approve creates org+user+membership atomically with 3 audits
 - admin reject sets status + emits audit; forbidden substring in
   reason triggers rollback
 - invitation create → preview → accept flow
 - invitation role↔kind matrix enforcement
 - invitation is single-use and time-limited

Runs under SAVEPOINT on procureai_t31_migration_test.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.api.registration import _hash_invitation_token
from app.models.audit_event import AuditEvent
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
)
from app.models.organization_registration import (
    OrganizationRegistration,
    RegistrationStatus,
)
from app.models.user import User, UserStatus
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PW = hash_password("unused")
_PSA = MembershipRole.PLATFORM_SUPER_ADMIN.value


def _mk_platform_admin(client: TestClient, db: Session
                       ) -> tuple[User, Organization]:
    platform = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"platform-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(platform); db.flush()
    admin = User(
        email=f"admin-{uuid.uuid4()}@example.com",
        password_hash=_PW, status=UserStatus.ACTIVE.value,
    )
    db.add(admin); db.flush()
    db.add(OrganizationMembership(
        user_id=admin.id, organization_id=platform.id, role=_PSA,
    ))
    db.flush()
    cookie, csrf, _ = _issue_session_v2(
        _SECRET, user_id=admin.id, current_org_id=platform.id,
        role=_PSA, username=admin.email,
    )
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)
    return admin, platform


def _ensure_platform_org(db: Session) -> Organization:
    existing = db.scalar(
        select(Organization).where(
            Organization.kind == OrganizationKind.PLATFORM.value,
            Organization.status == OrganizationStatus.ACTIVE.value,
        )
    )
    if existing:
        return existing
    p = Organization(
        kind=OrganizationKind.PLATFORM.value,
        name=f"platform-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(p); db.flush()
    return p


# -----------------------------------------------------------------------
# Public /register
# -----------------------------------------------------------------------


def test_public_register_buyer_creates_pending_row(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _ensure_platform_org(db_session)
    email = f"buyer-{uuid.uuid4().hex[:8]}@example.com"
    org_name = f"buyer-org-{uuid.uuid4().hex[:8]}"
    resp = anonymous_client.post("/register", json={
        "kind": "buyer",
        "organization_name": org_name,
        "full_name": "Buyer Owner",
        "email": email,
        "password": "correcthorse",
    })
    assert resp.status_code == 202, resp.text
    assert resp.json() == {
        "status": "submitted",
        "message": resp.json()["message"],
    } or resp.json()["status"] == "submitted"

    rows = db_session.scalars(
        select(OrganizationRegistration).where(
            OrganizationRegistration.applicant_email == email.lower()
        )
    ).all()
    assert len(rows) == 1
    r = rows[0]
    assert r.status == RegistrationStatus.PENDING.value
    assert r.kind == "buyer"
    assert r.organization_name == org_name
    assert r.applicant_password_hash  # hashed
    assert r.applicant_password_hash != "correcthorse"
    # Audit row for registration.submitted on the platform org.
    audits = db_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "registration.submitted")
    ).all()
    assert any(a.entity_id == r.id for a in audits)


def test_public_register_supplier_creates_pending_row(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _ensure_platform_org(db_session)
    email = f"sup-{uuid.uuid4().hex[:8]}@example.com"
    org_name = f"sup-org-{uuid.uuid4().hex[:8]}"
    resp = anonymous_client.post("/register", json={
        "kind": "supplier",
        "organization_name": org_name,
        "full_name": "Supplier Owner",
        "email": email,
        "password": "correcthorse",
    })
    assert resp.status_code == 202
    r = db_session.scalar(
        select(OrganizationRegistration).where(
            OrganizationRegistration.applicant_email == email.lower()
        )
    )
    assert r and r.kind == "supplier"


def test_public_register_rejects_platform_role(
    anonymous_client: TestClient,
) -> None:
    """Public registration cannot opt into platform roles — Literal
    enum rejects anything outside buyer/supplier."""
    resp = anonymous_client.post("/register", json={
        "kind": "platform",
        "organization_name": "evil",
        "full_name": "e",
        "email": "e@example.com",
        "password": "correcthorse",
    })
    assert resp.status_code == 422


def test_public_register_rejects_extra_fields(
    anonymous_client: TestClient,
) -> None:
    """extra='forbid' blocks client-supplied organization_id / role."""
    resp = anonymous_client.post("/register", json={
        "kind": "buyer",
        "organization_name": "e",
        "full_name": "e",
        "email": "e@example.com",
        "password": "correcthorse",
        "role": "platform_super_admin",  # NOT ALLOWED
    })
    assert resp.status_code == 422


def test_public_register_duplicate_email_is_opaque(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Second submit with same pending email returns the SAME 202 body —
    no enumeration surface."""
    _ensure_platform_org(db_session)
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
    body = {
        "kind": "buyer",
        "organization_name": f"n-{uuid.uuid4().hex[:8]}",
        "full_name": "x",
        "email": email,
        "password": "correcthorse",
    }
    r1 = anonymous_client.post("/register", json=body)
    body2 = {**body, "organization_name": f"other-{uuid.uuid4().hex[:8]}"}
    r2 = anonymous_client.post("/register", json=body2)
    assert r1.status_code == 202
    assert r2.status_code == 202
    assert r1.json() == r2.json()

    # Only one pending row exists for that email.
    rows = db_session.scalars(
        select(OrganizationRegistration).where(
            OrganizationRegistration.applicant_email == email.lower(),
            OrganizationRegistration.status
            == RegistrationStatus.PENDING.value,
        )
    ).all()
    assert len(rows) == 1


def test_public_register_before_approval_denies_login(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """A pending registration does NOT enable login: no user row exists
    with that email, so /auth/login/org returns a generic 401."""
    _ensure_platform_org(db_session)
    email = f"pending-{uuid.uuid4().hex[:8]}@example.com"
    anonymous_client.post("/register", json={
        "kind": "buyer",
        "organization_name": f"n-{uuid.uuid4().hex[:8]}",
        "full_name": "x",
        "email": email,
        "password": "correcthorse",
    })
    r = anonymous_client.post("/auth/login/org", json={
        "email": email, "password": "correcthorse",
    })
    assert r.status_code == 401


# -----------------------------------------------------------------------
# Admin approve / reject
# -----------------------------------------------------------------------


def _submit_registration(
    db: Session, *, kind: str = "buyer",
) -> OrganizationRegistration:
    r = OrganizationRegistration(
        kind=kind,
        organization_name=f"{kind}-org-{uuid.uuid4().hex[:8]}",
        applicant_full_name="Owner Person",
        applicant_email=f"{kind}-{uuid.uuid4().hex[:8]}@example.com",
        applicant_password_hash=_PW,
        status=RegistrationStatus.PENDING.value,
    )
    db.add(r); db.flush()
    return r


def test_admin_approve_creates_org_user_membership(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    r = _submit_registration(db_session, kind="buyer")

    resp = anonymous_client.post(f"/admin/registrations/{r.id}/approve")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "approved"
    assert body["approved_organization_id"] and body["approved_user_id"]

    db_session.expire_all()
    r2 = db_session.get(OrganizationRegistration, r.id)
    assert r2.status == "approved"
    assert r2.reviewed_at is not None

    org = db_session.get(Organization, r2.approved_organization_id)
    assert org and org.status == OrganizationStatus.ACTIVE.value
    user = db_session.get(User, r2.approved_user_id)
    assert user and user.status == UserStatus.ACTIVE.value
    m = db_session.get(OrganizationMembership, (user.id, org.id))
    assert m and m.role == MembershipRole.BUYER_OWNER_ADMIN.value

    # Three audit rows: organization.created, membership.added,
    # registration.approved. Platform tenant gets at least the approved row.
    actions = db_session.scalars(
        select(AuditEvent.action).where(
            AuditEvent.entity_id.in_([org.id, user.id, r.id])
        )
    ).all()
    assert "organization.created" in actions
    assert "membership.added" in actions
    assert "registration.approved" in actions


def test_admin_approve_supplier_uses_owner_admin_role(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    r = _submit_registration(db_session, kind="supplier")
    resp = anonymous_client.post(f"/admin/registrations/{r.id}/approve")
    assert resp.status_code == 200
    db_session.expire_all()
    r2 = db_session.get(OrganizationRegistration, r.id)
    m = db_session.get(
        OrganizationMembership,
        (r2.approved_user_id, r2.approved_organization_id),
    )
    assert m.role == MembershipRole.SUPPLIER_OWNER_ADMIN.value


def test_admin_approve_is_idempotent_against_already_processed(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    r = _submit_registration(db_session)
    first = anonymous_client.post(f"/admin/registrations/{r.id}/approve")
    assert first.status_code == 200
    second = anonymous_client.post(f"/admin/registrations/{r.id}/approve")
    assert second.status_code == 409


def test_admin_reject_sets_status_and_audits(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    r = _submit_registration(db_session)
    resp = anonymous_client.post(
        f"/admin/registrations/{r.id}/reject",
        json={"reason": "Not a verified organisation yet"},
    )
    assert resp.status_code == 200
    db_session.expire_all()
    r2 = db_session.get(OrganizationRegistration, r.id)
    assert r2.status == "rejected"
    assert r2.rejection_reason == "Not a verified organisation yet"
    # No org / user / membership created.
    assert r2.approved_organization_id is None
    assert r2.approved_user_id is None


def test_admin_reject_rolls_back_on_forbidden_substring(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """A rejection reason containing a blocked audit substring fails
    the audit emitter → transaction rolls back → 400 response. No
    rejection side effect persists: no ``registration.rejected`` audit
    row and no Organization/User gets created either.
    """
    _mk_platform_admin(anonymous_client, db_session)
    r = _submit_registration(db_session)
    reg_id = r.id
    resp = anonymous_client.post(
        f"/admin/registrations/{reg_id}/reject",
        json={"reason": "Suspected password sharing"},  # 'password' is blocked
    )
    assert resp.status_code == 400
    db_session.expire_all()
    rows = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == "registration.rejected",
            AuditEvent.entity_id == reg_id,
        )
    ).all()
    assert rows == []


def test_admin_cannot_approve_requires_admin(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """No admin session → 403 on approve."""
    r = _submit_registration(db_session)
    resp = anonymous_client.post(f"/admin/registrations/{r.id}/approve")
    assert resp.status_code == 403


# -----------------------------------------------------------------------
# Invitation create / preview / accept
# -----------------------------------------------------------------------


def _mk_target_org(db: Session, kind: str = "buyer") -> Organization:
    o = Organization(
        kind=kind, name=f"{kind}-{uuid.uuid4().hex[:8]}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(o); db.flush()
    return o


def test_admin_create_invitation_returns_token_once(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    org = _mk_target_org(db_session, "buyer")
    invite_email = f"inv-{uuid.uuid4().hex[:8]}@example.com"
    resp = anonymous_client.post("/admin/invitations", json={
        "organization_id": str(org.id),
        "email": invite_email,
        "role": "procurement_officer",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["token"] and len(body["token"]) >= 32
    assert body["role"] == "procurement_officer"

    # The stored row carries only the hash, never the plaintext.
    inv = db_session.get(OrganizationInvitation, uuid.UUID(body["invitation_id"]))
    assert inv.token_hash == _hash_invitation_token(body["token"])
    assert inv.token_hash != body["token"]


def test_admin_invitation_rejects_role_kind_mismatch(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    buyer_org = _mk_target_org(db_session, "buyer")
    resp = anonymous_client.post("/admin/invitations", json={
        "organization_id": str(buyer_org.id),
        "email": "x@example.com",
        "role": "supplier_owner_admin",
    })
    assert resp.status_code == 400


def test_public_invitation_preview_and_accept(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    org = _mk_target_org(db_session, "buyer")
    create = anonymous_client.post("/admin/invitations", json={
        "organization_id": str(org.id),
        "email": f"invitee-{uuid.uuid4().hex[:8]}@example.com",
        "role": "procurement_officer",
    })
    token = create.json()["token"]

    # Preview — public, no cookie needed. Sign out admin first.
    anonymous_client.cookies.clear()

    prev = anonymous_client.get(f"/register/invitations/{token}")
    assert prev.status_code == 200
    assert prev.json()["organization_id"] == str(org.id)
    assert prev.json()["role"] == "procurement_officer"

    # Accept — creates user + membership, marks invite used.
    acc = anonymous_client.post(
        f"/register/invitations/{token}/accept",
        json={"full_name": "New Hire", "password": "correcthorse"},
    )
    assert acc.status_code == 200, acc.text
    body = acc.json()
    assert body["status"] == "accepted"

    db_session.expire_all()
    inv = db_session.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.token_hash == _hash_invitation_token(token)
        )
    )
    assert inv.used_at is not None

    # Second accept of same token must fail — single-use.
    acc2 = anonymous_client.post(
        f"/register/invitations/{token}/accept",
        json={"full_name": "x", "password": "correcthorse"},
    )
    assert acc2.status_code == 404


def test_public_invitation_expired_is_404(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    org = _mk_target_org(db_session, "buyer")
    # Insert an expired invite directly.
    token = "expired-" + uuid.uuid4().hex
    inv = OrganizationInvitation(
        organization_id=org.id,
        email="x@example.com",
        role="procurement_officer",
        token_hash=_hash_invitation_token(token),
        expires_at=datetime.now(tz=timezone.utc) - timedelta(days=1),
    )
    db_session.add(inv); db_session.flush()
    anonymous_client.cookies.clear()
    r = anonymous_client.get(f"/register/invitations/{token}")
    assert r.status_code == 404


def test_public_invitation_accept_role_kind_matrix(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """An invite whose role doesn't match the org kind (manually injected
    into DB) is refused with 404 at accept — defence in depth."""
    _mk_platform_admin(anonymous_client, db_session)
    buyer_org = _mk_target_org(db_session, "buyer")
    token = "bad-" + uuid.uuid4().hex
    inv = OrganizationInvitation(
        organization_id=buyer_org.id,
        email="x@example.com",
        role="supplier_owner_admin",  # WRONG for buyer org
        token_hash=_hash_invitation_token(token),
        expires_at=datetime.now(tz=timezone.utc) + timedelta(days=1),
    )
    db_session.add(inv); db_session.flush()
    anonymous_client.cookies.clear()
    r = anonymous_client.post(
        f"/register/invitations/{token}/accept",
        json={"full_name": "x", "password": "correcthorse"},
    )
    assert r.status_code == 404


# -----------------------------------------------------------------------
# Login without organization_id
# -----------------------------------------------------------------------


def test_login_without_org_resolves_single_membership(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Email + password + 1 active membership → signed in, cookie set."""
    org = _mk_target_org(db_session, "buyer")
    pw = "correcthorse"
    user = User(email=f"solo-{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password(pw),
                status=UserStatus.ACTIVE.value)
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()

    anonymous_client.cookies.clear()
    r = anonymous_client.post("/auth/login/org", json={
        "email": user.email, "password": pw,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["csrf_token"]
    assert body["select"] is False
    assert anonymous_client.cookies.get(SESSION_COOKIE)


def test_login_without_org_returns_picker_for_multi_membership(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Email + password + 2 active memberships → no cookie, picker list."""
    org_a = _mk_target_org(db_session, "buyer")
    org_b = _mk_target_org(db_session, "supplier")
    pw = "correcthorse"
    user = User(email=f"multi-{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password(pw),
                status=UserStatus.ACTIVE.value)
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org_a.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org_b.id,
        role=MembershipRole.SUPPLIER_QUOTATION_USER.value,
    ))
    db_session.flush()

    anonymous_client.cookies.clear()
    r = anonymous_client.post("/auth/login/org", json={
        "email": user.email, "password": pw,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["select"] is True
    assert body["csrf_token"] is None
    assert anonymous_client.cookies.get(SESSION_COOKIE) is None
    org_ids = {m["organization_id"] for m in body["memberships"]}
    assert org_ids == {str(org_a.id), str(org_b.id)}

    # Picking an org completes login.
    r2 = anonymous_client.post("/auth/login/org", json={
        "email": user.email, "password": pw,
        "organization_id": str(org_a.id),
    })
    assert r2.status_code == 200
    assert r2.json()["csrf_token"]


def test_login_without_org_no_membership_is_rejected(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    pw = "correcthorse"
    user = User(email=f"orphan-{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password(pw),
                status=UserStatus.ACTIVE.value)
    db_session.add(user); db_session.flush()
    anonymous_client.cookies.clear()
    r = anonymous_client.post("/auth/login/org", json={
        "email": user.email, "password": pw,
    })
    assert r.status_code == 401
