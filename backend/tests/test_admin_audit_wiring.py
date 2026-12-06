"""T31 Phase 3.6f-07 + 3.6f-09 — audit wiring on all 11 admin mutations.

3.6f-07 (6 endpoints): organization CRUD + membership add/remove —
events attributed to the TARGET buyer/supplier organization.
3.6f-09 (5 endpoints, Option A): create/update/suspend/activate user
and password-reset — events attributed to the PLATFORM organization
because user identity is global, not tenant-bound. Platform org id
comes from the signed session (already validated by the admin dep),
never hardcoded.

Each endpoint has happy-path + emit-failure coverage. Runs under
SAVEPOINT on procureai_t31_migration_test.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session_v2
from app.models.audit_event import AuditEvent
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
        email=f"admin-{uuid.uuid4()}@x.test",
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


def _mk_target_org(db: Session, kind: str = OrganizationKind.BUYER.value
                   ) -> Organization:
    org = Organization(
        kind=kind, name=f"target-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org); db.flush()
    return org


def _mk_target_user(db: Session) -> User:
    u = User(email=f"u-{uuid.uuid4()}@x.test", password_hash=_PW,
             status=UserStatus.ACTIVE.value)
    db.add(u); db.flush()
    return u


def _single_audit(db: Session, *, org_id: uuid.UUID) -> AuditEvent:
    rows = db.scalars(
        select(AuditEvent).where(AuditEvent.organization_id == org_id)
    ).all()
    assert len(rows) == 1, f"expected 1 audit row, found {len(rows)}"
    return rows[0]


def _rid() -> str:
    return "trace-" + uuid.uuid4().hex[:12]


def _spy_boom(monkeypatch: pytest.MonkeyPatch, db_session: Session
              ) -> list[int]:
    """Replace emit_audit with a raising spy and spy db.commit().
    Returns the commits list (empty == production contract holds)."""
    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            RuntimeError("audit emit failed")))
    commits: list[int] = []
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit",
                        lambda: (commits.append(1), real_commit())[1])
    return commits


# ---------- 1. create_organization ----------------------------------------


def test_create_organization_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    name = f"acme-{uuid.uuid4().hex[:8]}"
    rid = _rid()
    r = anonymous_client.post(
        "/admin/organizations", json={"name": name, "kind": "buyer"},
        headers={"X-Request-ID": rid},
    )
    assert r.status_code == 201, r.text
    org_id = uuid.UUID(r.json()["id"])

    ev = _single_audit(db_session, org_id=org_id)
    assert ev.action == "organization.created"
    assert ev.entity_type == "organization"
    assert ev.entity_id == org_id
    assert ev.organization_id == org_id  # self-reference
    assert ev.actor_user_id == admin.id
    assert ev.actor_role == _PSA
    assert ev.event_metadata == {"name": name, "kind": "buyer",
                                 "status": "active"}
    assert ev.request_id == rid


def test_create_organization_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)

    def _boom(*a, **kw):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy() -> None:
        commits.append(1)
        real_commit()

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy)

    name = f"wont-persist-{uuid.uuid4().hex[:8]}"
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            "/admin/organizations", json={"name": name, "kind": "buyer"},
        )
    assert commits == []
    # Business-row absence is a production guarantee from session.close()
    # rolling back uncommitted work; not asserted here because the test
    # harness uses a persistent SAVEPOINT session whose flushed rows stay
    # visible until teardown. commits==[] is the production-contract check.


# ---------- 2. suspend_organization --------------------------------------


def test_suspend_organization_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    rid = _rid()
    r = anonymous_client.patch(
        f"/admin/organizations/{target.id}/suspend",
        headers={"X-Request-ID": rid},
    )
    assert r.status_code == 200, r.text
    ev = _single_audit(db_session, org_id=target.id)
    assert ev.action == "organization.suspended"
    assert ev.entity_type == "organization"
    assert ev.entity_id == target.id
    assert ev.actor_user_id == admin.id
    assert ev.event_metadata == {
        "name": target.name, "before": "active", "after": "suspended",
    }
    assert ev.request_id == rid


def test_suspend_organization_idempotent_no_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    target.status = OrganizationStatus.SUSPENDED.value
    db_session.flush()
    r = anonymous_client.patch(f"/admin/organizations/{target.id}/suspend")
    assert r.status_code == 200
    rows = db_session.scalars(
        select(AuditEvent).where(AuditEvent.organization_id == target.id)
    ).all()
    assert rows == []


def test_suspend_organization_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    before_status = target.status

    def _boom(*a, **kw):
        raise RuntimeError("audit emit failed")

    commits: list[int] = []
    real_commit = db_session.commit

    def _spy() -> None:
        commits.append(1); real_commit()

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit", _boom)
    monkeypatch.setattr(db_session, "commit", _spy)
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(f"/admin/organizations/{target.id}/suspend")
    assert commits == []
    db_session.expire(target)
    assert target.status == before_status


# ---------- 3. activate_organization -------------------------------------


def test_activate_organization_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    target.status = OrganizationStatus.SUSPENDED.value
    db_session.flush()
    r = anonymous_client.patch(f"/admin/organizations/{target.id}/activate")
    assert r.status_code == 200
    ev = _single_audit(db_session, org_id=target.id)
    assert ev.action == "organization.activated"
    assert ev.entity_id == target.id
    assert ev.event_metadata == {
        "name": target.name, "before": "suspended", "after": "active",
    }
    assert ev.actor_user_id == admin.id


def test_activate_organization_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    target.status = OrganizationStatus.SUSPENDED.value
    db_session.flush()

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            RuntimeError("audit emit failed")))
    commits: list[int] = []
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit",
                        lambda: (commits.append(1), real_commit())[1])

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(f"/admin/organizations/{target.id}/activate")
    assert commits == []
    db_session.expire(target)
    assert target.status == OrganizationStatus.SUSPENDED.value


# ---------- 4. update_organization (rename) ------------------------------


def test_update_organization_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    old_name = target.name
    new_name = f"renamed-{uuid.uuid4().hex[:8]}"
    r = anonymous_client.patch(
        f"/admin/organizations/{target.id}", json={"name": new_name},
    )
    assert r.status_code == 200, r.text
    ev = _single_audit(db_session, org_id=target.id)
    assert ev.action == "organization.renamed"
    assert ev.entity_id == target.id
    assert ev.event_metadata == {"before": old_name, "after": new_name,
                                 "kind": target.kind}
    assert ev.actor_user_id == admin.id


def test_update_organization_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session)
    old_name = target.name

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            RuntimeError("audit emit failed")))
    commits: list[int] = []
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit",
                        lambda: (commits.append(1), real_commit())[1])

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(
            f"/admin/organizations/{target.id}",
            json={"name": f"x-{uuid.uuid4().hex[:6]}"},
        )
    assert commits == []
    db_session.expire(target)
    assert target.name == old_name


# ---------- 5. add_membership --------------------------------------------


def test_add_membership_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    target_org = _mk_target_org(db_session,
                                kind=OrganizationKind.BUYER.value)
    target_user = _mk_target_user(db_session)
    rid = _rid()
    r = anonymous_client.post(
        f"/admin/users/{target_user.id}/memberships",
        json={"organization_id": str(target_org.id),
              "role": MembershipRole.PROCUREMENT_OFFICER.value},
        headers={"X-Request-ID": rid},
    )
    assert r.status_code == 201, r.text
    ev = _single_audit(db_session, org_id=target_org.id)
    assert ev.action == "membership.added"
    assert ev.entity_type == "user"
    assert ev.entity_id == target_user.id
    assert ev.event_metadata == {
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "kind": OrganizationKind.BUYER.value,
    }
    assert ev.actor_user_id == admin.id
    assert ev.request_id == rid


def test_add_membership_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target_org = _mk_target_org(db_session,
                                kind=OrganizationKind.BUYER.value)
    target_user = _mk_target_user(db_session)

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            RuntimeError("audit emit failed")))
    commits: list[int] = []
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit",
                        lambda: (commits.append(1), real_commit())[1])

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            f"/admin/users/{target_user.id}/memberships",
            json={"organization_id": str(target_org.id),
                  "role": MembershipRole.PROCUREMENT_OFFICER.value},
        )
    assert commits == []
    # Same SAVEPOINT visibility note as create_organization: flushed
    # membership row stays visible in-session; commits==[] is the real
    # production-contract check.


# ---------- 6. remove_membership -----------------------------------------


def _seed_membership(db: Session, user: User, org: Organization,
                     role: str = MembershipRole.PROCUREMENT_OFFICER.value
                     ) -> None:
    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=role,
    ))
    db.flush()


def test_remove_membership_emits_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, _ = _mk_platform_admin(anonymous_client, db_session)
    target_org = _mk_target_org(db_session,
                                kind=OrganizationKind.BUYER.value)
    target_user = _mk_target_user(db_session)
    _seed_membership(db_session, target_user, target_org)
    r = anonymous_client.delete(
        f"/admin/users/{target_user.id}/memberships/{target_org.id}",
    )
    assert r.status_code == 200, r.text
    ev = _single_audit(db_session, org_id=target_org.id)
    assert ev.action == "membership.removed"
    assert ev.entity_type == "user"
    assert ev.entity_id == target_user.id
    assert ev.event_metadata == {
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "kind": OrganizationKind.BUYER.value,
    }
    assert ev.actor_user_id == admin.id


def test_remove_membership_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target_org = _mk_target_org(db_session,
                                kind=OrganizationKind.BUYER.value)
    target_user = _mk_target_user(db_session)
    _seed_membership(db_session, target_user, target_org)

    import app.api.admin as admin_mod
    monkeypatch.setattr(admin_mod, "emit_audit",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            RuntimeError("audit emit failed")))
    commits: list[int] = []
    real_commit = db_session.commit
    monkeypatch.setattr(db_session, "commit",
                        lambda: (commits.append(1), real_commit())[1])

    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.delete(
            f"/admin/users/{target_user.id}/memberships/{target_org.id}",
        )
    assert commits == []
    # Membership still present (delete rolled back).
    assert db_session.get(
        OrganizationMembership, (target_user.id, target_org.id)
    ) is not None


# =========================================================================
# 3.6f-09 — 5 user-admin endpoints (Platform-org attribution, Option A)
# =========================================================================


def _audits_for_platform(db: Session, platform_id: uuid.UUID
                         ) -> list[AuditEvent]:
    return list(db.scalars(
        select(AuditEvent).where(AuditEvent.organization_id == platform_id)
    ).all())


# ---------- 7. create_user (bare) ----------------------------------------


def test_create_user_bare_emits_single_platform_event(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    rid = _rid()
    email = f"new-{uuid.uuid4()}@example.com"
    r = anonymous_client.post(
        "/admin/users",
        json={"email": email, "password": "GoodPass123!"},
        headers={"X-Request-ID": rid},
    )
    assert r.status_code == 201, r.text
    new_id = uuid.UUID(r.json()["id"])

    rows = _audits_for_platform(db_session, platform.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev.action == "user.created"
    assert ev.entity_type == "user"
    assert ev.entity_id == new_id
    assert ev.organization_id == platform.id
    assert ev.actor_user_id == admin.id
    assert ev.actor_role == _PSA
    assert ev.event_metadata == {"status": "active"}
    assert ev.request_id == rid


def test_create_user_with_initial_membership_emits_two_events(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_org(db_session, kind=OrganizationKind.BUYER.value)
    r = anonymous_client.post(
        "/admin/users",
        json={"email": f"m-{uuid.uuid4()}@example.com",
              "password": "GoodPass123!",
              "initial_membership": {
                  "organization_id": str(target.id),
                  "role": MembershipRole.PROCUREMENT_OFFICER.value,
              }},
    )
    assert r.status_code == 201, r.text
    new_id = uuid.UUID(r.json()["id"])

    platform_rows = _audits_for_platform(db_session, platform.id)
    assert [e.action for e in platform_rows] == ["user.created"]
    assert platform_rows[0].entity_id == new_id

    target_rows = list(db_session.scalars(
        select(AuditEvent).where(AuditEvent.organization_id == target.id)
    ).all())
    assert len(target_rows) == 1
    assert target_rows[0].action == "membership.added"
    assert target_rows[0].entity_type == "user"
    assert target_rows[0].entity_id == new_id
    assert target_rows[0].event_metadata == {
        "role": MembershipRole.PROCUREMENT_OFFICER.value,
        "kind": OrganizationKind.BUYER.value,
    }
    assert target_rows[0].actor_user_id == admin.id


def test_create_user_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    commits = _spy_boom(monkeypatch, db_session)
    email = f"n-{uuid.uuid4()}@example.com"
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            "/admin/users",
            json={"email": email, "password": "GoodPass123!"},
        )
    assert commits == []


# ---------- 8. update_user -----------------------------------------------


def test_update_user_emits_platform_event(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    new_email = f"renamed-{uuid.uuid4()}@example.com"
    r = anonymous_client.patch(
        f"/admin/users/{target.id}", json={"email": new_email},
    )
    assert r.status_code == 200, r.text

    rows = _audits_for_platform(db_session, platform.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev.action == "user.updated"
    assert ev.entity_id == target.id
    assert ev.organization_id == platform.id
    assert ev.actor_user_id == admin.id
    # Email is NOT recorded (PII minimisation) — metadata is empty.
    assert ev.event_metadata == {}


def test_update_user_no_change_no_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    # _mk_target_user seeded a raw @x.test email directly via ORM.
    # update_user re-validates with EmailStr, so re-send the SAME normalised
    # email through a valid-domain substitute. Easier: seed a valid email.
    target.email = f"nop-{uuid.uuid4()}@example.com"
    db_session.flush()
    r = anonymous_client.patch(
        f"/admin/users/{target.id}", json={"email": target.email},
    )
    assert r.status_code == 200
    assert _audits_for_platform(db_session, platform.id) == []


def test_update_user_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    old_email = target.email
    commits = _spy_boom(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(
            f"/admin/users/{target.id}",
            json={"email": f"x-{uuid.uuid4()}@example.com"},
        )
    assert commits == []
    db_session.expire(target)
    assert target.email == old_email


# ---------- 9. reset_user_password ---------------------------------------


def test_password_reset_emits_platform_event_no_secret_in_metadata(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    new_pw = "GoodNewPw456!"
    r = anonymous_client.post(
        f"/admin/users/{target.id}/password-reset",
        json={"password": new_pw},
    )
    assert r.status_code == 204, r.text

    rows = _audits_for_platform(db_session, platform.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev.action == "user.password_reset"
    assert ev.entity_id == target.id
    assert ev.organization_id == platform.id
    assert ev.actor_user_id == admin.id
    # Hard-check: metadata is empty. No password value, no hash, no
    # reset token, no auth-related substrings.
    assert ev.event_metadata == {}
    import json as _json
    raw = _json.dumps(ev.event_metadata)
    for forbidden in ("password", "token", "secret", "hash",
                      "credential", "GoodNewPw456"):
        assert forbidden not in raw.lower()


def test_password_reset_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    old_hash = target.password_hash
    commits = _spy_boom(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.post(
            f"/admin/users/{target.id}/password-reset",
            json={"password": "WontStick123!"},
        )
    assert commits == []
    db_session.expire(target)
    assert target.password_hash == old_hash


# ---------- 10. suspend_user ---------------------------------------------


def test_suspend_user_emits_platform_event(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    r = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert r.status_code == 200
    rows = _audits_for_platform(db_session, platform.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev.action == "user.suspended"
    assert ev.entity_id == target.id
    assert ev.organization_id == platform.id
    assert ev.actor_user_id == admin.id
    assert ev.event_metadata == {"before": "active", "after": "suspended"}


def test_suspend_user_idempotent_no_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    target.status = UserStatus.SUSPENDED.value
    db_session.flush()
    r = anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert r.status_code == 200
    assert _audits_for_platform(db_session, platform.id) == []


def test_suspend_user_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    commits = _spy_boom(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(f"/admin/users/{target.id}/suspend")
    assert commits == []
    db_session.expire(target)
    assert target.status == UserStatus.ACTIVE.value


# ---------- 11. activate_user --------------------------------------------


def test_activate_user_emits_platform_event(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    admin, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    target.status = UserStatus.SUSPENDED.value
    db_session.flush()
    r = anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert r.status_code == 200
    rows = _audits_for_platform(db_session, platform.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev.action == "user.activated"
    assert ev.entity_id == target.id
    assert ev.organization_id == platform.id
    assert ev.actor_user_id == admin.id
    assert ev.event_metadata == {"before": "suspended", "after": "active"}


def test_activate_user_idempotent_no_audit(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    _, platform = _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)  # already active
    r = anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert r.status_code == 200
    assert _audits_for_platform(db_session, platform.id) == []


def test_activate_user_emit_failure_prevents_commit(
    anonymous_client: TestClient, db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mk_platform_admin(anonymous_client, db_session)
    target = _mk_target_user(db_session)
    target.status = UserStatus.SUSPENDED.value
    db_session.flush()
    commits = _spy_boom(monkeypatch, db_session)
    with pytest.raises(RuntimeError, match="audit emit failed"):
        anonymous_client.patch(f"/admin/users/{target.id}/activate")
    assert commits == []
    db_session.expire(target)
    assert target.status == UserStatus.SUSPENDED.value


# ---------- Cross-cutting checks (Phase 3.6f-09) -------------------------


def test_v2_write_shows_up_in_audit_reader_same_tenant(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """End-to-end: a real V2 POST /projects writes BOTH a project row
    and an audit_event row; GET /audit-events (same tenant) returns it.
    Catches any future break of reader WHERE / emit mapping / request-id
    propagation that unit tests would miss.
    """
    buyer = Organization(
        kind=OrganizationKind.BUYER.value, name=f"int-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(buyer); db_session.flush()
    user = User(email=f"i-{uuid.uuid4()}@x.test", password_hash=_PW,
                status=UserStatus.ACTIVE.value)
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=buyer.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()
    cookie, csrf, _ = _issue_session_v2(
        _SECRET, user_id=user.id, current_org_id=buyer.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value, username=user.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)

    rid = "trace-" + uuid.uuid4().hex[:12]
    r = anonymous_client.post(
        "/projects", json={"name": "Integration tender", "status": "draft"},
        headers={"X-Request-ID": rid},
    )
    assert r.status_code == 201, r.text
    project_id = r.json()["id"]

    # Now read via the reader API (same tenant context).
    reader = anonymous_client.get("/audit-events?entity_type=project")
    assert reader.status_code == 200, reader.text
    hits = [row for row in reader.json() if row["entity_id"] == project_id]
    assert len(hits) == 1
    assert hits[0]["action"] == "project.created"
    assert hits[0]["request_id"] == rid
    assert hits[0]["actor_user_id"] == str(user.id)
    assert "organization_id" not in hits[0]  # reader hides tenant field


def test_reader_cross_tenant_leak_blocked(
    anonymous_client: TestClient, db_session: Session,
) -> None:
    """Negative: tenant A's reader filtering for an entity_id known to
    belong to tenant B must return 0 rows. Enforces the WHERE
    organization_id = tenant.organization_id invariant.
    """
    # Tenant B: seed an audit row directly via ORM.
    org_b = Organization(
        kind=OrganizationKind.BUYER.value, name=f"B-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org_b); db_session.flush()
    secret_entity = uuid.uuid4()
    db_session.add(AuditEvent(
        organization_id=org_b.id, actor_user_id=None, actor_role=None,
        action="project.created", entity_type="project",
        entity_id=secret_entity, event_metadata={}, request_id=None,
    ))
    db_session.flush()

    # Tenant A: issue a session for a different buyer org.
    org_a = Organization(
        kind=OrganizationKind.BUYER.value, name=f"A-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org_a); db_session.flush()
    user_a = User(email=f"a-{uuid.uuid4()}@x.test", password_hash=_PW,
                  status=UserStatus.ACTIVE.value)
    db_session.add(user_a); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user_a.id, organization_id=org_a.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()
    cookie, csrf, _ = _issue_session_v2(
        _SECRET, user_id=user_a.id, current_org_id=org_a.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value, username=user_a.email,
    )
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)

    r = anonymous_client.get(f"/audit-events?entity_id={secret_entity}")
    assert r.status_code == 200
    assert r.json() == []  # no cross-tenant leak


# ---------- Emitter 2 KiB cap boundary with Unicode ----------------------


def test_emitter_rejects_metadata_over_2kib_unicode(
    db_session: Session,
) -> None:
    """Unicode characters encode to multiple bytes in UTF-8; the cap
    is BYTE-based so a payload whose rune count fits can still exceed
    2 KiB. Calling emit_audit directly (not through HTTP) because it
    is the trust boundary and the only place the cap is checked.
    """
    from app.services.audit import emit_audit
    from app.security.tenant_auth import TenantContext

    org = Organization(
        kind=OrganizationKind.BUYER.value, name=f"u-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    tenant = TenantContext(
        user_id=uuid.uuid4(), organization_id=org.id,
        organization_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    )
    # "é" is 2 bytes in UTF-8; 1500 chars * 2 = 3000 bytes > 2048 cap.
    oversize = "é" * 1500
    with pytest.raises(ValueError, match="2048-byte"):
        emit_audit(
            db_session, tenant=tenant,
            action="project.created", entity_type="project",
            metadata={"name": oversize},
        )


def test_emitter_accepts_metadata_just_under_2kib_unicode(
    db_session: Session,
) -> None:
    """Complementary boundary: a Unicode payload whose BYTE size fits
    under the 2 KiB cap must emit without error. Rolled back on
    teardown by SAVEPOINT."""
    from app.services.audit import emit_audit
    from app.security.tenant_auth import TenantContext

    org = Organization(
        kind=OrganizationKind.BUYER.value, name=f"u-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    tenant = TenantContext(
        user_id=uuid.uuid4(), organization_id=org.id,
        organization_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    )
    # json.dumps default escapes "é" to "é" (6 bytes); 300×6+11 = 1811
    # bytes < 2048 cap. Drops below the boundary with a safety margin.
    ok_value = "é" * 300
    emit_audit(
        db_session, tenant=tenant,
        action="project.created", entity_type="project",
        metadata={"name": ok_value},
    )
