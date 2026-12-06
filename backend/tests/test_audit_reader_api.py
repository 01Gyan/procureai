"""T31 Phase 3.6f-05 — GET /audit-events reader tests.

Runs under SAVEPOINT against procureai_t31_migration_test; every seeded
row rolls back on teardown.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth import CSRF_COOKIE, SESSION_COOKIE, _issue_session, _issue_session_v2
from app.models.audit_event import AuditEvent
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User, UserStatus
from app.security.passwords import hash_password

_SECRET = "test-session-secret-0123456789abcdef"
_PW = hash_password("unused")


def _mk_tenant(db: Session, role: MembershipRole = MembershipRole.PROCUREMENT_OFFICER
               ) -> tuple[Organization, User]:
    org = Organization(kind=OrganizationKind.BUYER.value,
                       name=f"audit-r-{uuid.uuid4()}",
                       status=OrganizationStatus.ACTIVE.value)
    db.add(org); db.flush()
    user = User(email=f"u-{uuid.uuid4()}@x.test",
                password_hash=_PW, status=UserStatus.ACTIVE.value)
    db.add(user); db.flush()
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id,
                                  role=role.value))
    db.flush()
    return org, user


def _mint_v2(client: TestClient, user: User, org: Organization,
             role: MembershipRole) -> None:
    cookie, csrf, _ = _issue_session_v2(_SECRET, user_id=user.id,
                                        current_org_id=org.id,
                                        role=role.value, username=user.email)
    client.cookies.set(SESSION_COOKIE, cookie)
    client.cookies.set(CSRF_COOKIE, csrf)


def _mk_event(db: Session, org: Organization, user: User | None = None,
              *, action: str = "project.created", entity_type: str = "project",
              entity_id: uuid.UUID | None = None,
              occurred_at: datetime | None = None,
              event_metadata: dict | None = None,
              request_id: str | None = None) -> AuditEvent:
    ev = AuditEvent(
        organization_id=org.id,
        actor_user_id=user.id if user else None,
        actor_role=MembershipRole.PROCUREMENT_OFFICER.value if user else None,
        action=action, entity_type=entity_type, entity_id=entity_id,
        event_metadata=event_metadata or {},
        request_id=request_id,
    )
    if occurred_at is not None:
        ev.occurred_at = occurred_at
    db.add(ev); db.flush()
    return ev


def test_requires_v2_session(anonymous_client: TestClient) -> None:
    cookie, csrf, _ = _issue_session(_SECRET, "legacy")
    anonymous_client.cookies.set(SESSION_COOKIE, cookie)
    anonymous_client.cookies.set(CSRF_COOKIE, csrf)
    r = anonymous_client.get("/audit-events")
    assert r.status_code == 401
    assert r.json()["detail"] == "authentication_required"


def test_rejects_supplier_role(anonymous_client: TestClient,
                               db_session: Session) -> None:
    sup = Organization(kind=OrganizationKind.SUPPLIER.value,
                       name=f"s-{uuid.uuid4()}",
                       status=OrganizationStatus.ACTIVE.value)
    db_session.add(sup); db_session.flush()
    u = User(email=f"s-{uuid.uuid4()}@x.test", password_hash=_PW,
             status=UserStatus.ACTIVE.value)
    db_session.add(u); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=u.id, organization_id=sup.id,
        role=MembershipRole.SUPPLIER_OWNER_ADMIN.value))
    db_session.flush()
    _mint_v2(anonymous_client, u, sup, MembershipRole.SUPPLIER_OWNER_ADMIN)
    r = anonymous_client.get("/audit-events")
    assert r.status_code == 403


def test_returns_own_tenant_only(anonymous_client: TestClient,
                                 db_session: Session) -> None:
    org_a, user_a = _mk_tenant(db_session)
    org_b, user_b = _mk_tenant(db_session)
    _mk_event(db_session, org_a, user_a, action="project.created")
    _mk_event(db_session, org_a, user_a, action="supplier.deleted",
              entity_type="supplier")
    _mk_event(db_session, org_b, user_b, action="project.created")

    _mint_v2(anonymous_client, user_a, org_a, MembershipRole.PROCUREMENT_OFFICER)
    r = anonymous_client.get("/audit-events")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2
    # Every row belongs to user_a's tenant — proved by actor_user_id.
    assert all(row["actor_user_id"] == str(user_a.id) for row in body)


def test_response_only_contains_safe_fields(anonymous_client: TestClient,
                                            db_session: Session) -> None:
    org, user = _mk_tenant(db_session)
    _mk_event(db_session, org, user,
              event_metadata={"name": "X", "status": "draft"},
              request_id="req-abc123xyz")
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)
    r = anonymous_client.get("/audit-events")
    assert r.status_code == 200
    row = r.json()[0]
    assert set(row.keys()) == {
        "id", "occurred_at", "actor_user_id", "actor_role", "action",
        "entity_type", "entity_id", "event_metadata", "request_id",
    }
    # No internal fields leak (notably organization_id).
    assert "organization_id" not in row
    assert row["event_metadata"] == {"name": "X", "status": "draft"}


def test_ordering_and_tie_breaker(anonymous_client: TestClient,
                                  db_session: Session) -> None:
    org, user = _mk_tenant(db_session)
    now = datetime.now(timezone.utc)
    # Two rows with the SAME occurred_at → tie-breaker on id DESC.
    a = _mk_event(db_session, org, user, occurred_at=now - timedelta(minutes=1),
                  action="project.created")
    b = _mk_event(db_session, org, user, occurred_at=now,
                  action="project.updated")
    c = _mk_event(db_session, org, user, occurred_at=now,
                  action="project.deleted")  # same time as b
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)
    r = anonymous_client.get("/audit-events")
    assert r.status_code == 200
    ids = [row["id"] for row in r.json()]
    # Newest first; tie between b and c resolved by id DESC.
    expected_tie = sorted([str(b.id), str(c.id)], reverse=True)
    assert ids == expected_tie + [str(a.id)]


def test_pagination_bounds_and_offset(anonymous_client: TestClient,
                                      db_session: Session) -> None:
    org, user = _mk_tenant(db_session)
    now = datetime.now(timezone.utc)
    for i in range(5):
        _mk_event(db_session, org, user,
                  occurred_at=now - timedelta(minutes=i),
                  action="project.created")
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)

    r = anonymous_client.get("/audit-events?limit=2")
    assert r.status_code == 200
    page1 = r.json()
    assert len(page1) == 2

    r = anonymous_client.get("/audit-events?limit=2&offset=2")
    page2 = r.json()
    assert len(page2) == 2
    assert {row["id"] for row in page1} & {row["id"] for row in page2} == set()

    r = anonymous_client.get("/audit-events?limit=2&offset=4")
    assert len(r.json()) == 1

    # Bounds: limit > 200 and offset < 0 rejected.
    assert anonymous_client.get("/audit-events?limit=201").status_code == 422
    assert anonymous_client.get("/audit-events?limit=0").status_code == 422
    assert anonymous_client.get("/audit-events?offset=-1").status_code == 422


def test_filters(anonymous_client: TestClient, db_session: Session) -> None:
    org, user = _mk_tenant(db_session)
    pid = uuid.uuid4()
    _mk_event(db_session, org, user, action="project.created",
              entity_type="project", entity_id=pid)
    _mk_event(db_session, org, user, action="supplier.deleted",
              entity_type="supplier", entity_id=uuid.uuid4())
    _mint_v2(anonymous_client, user, org, MembershipRole.PROCUREMENT_OFFICER)

    r = anonymous_client.get("/audit-events?entity_type=supplier")
    assert len(r.json()) == 1 and r.json()[0]["entity_type"] == "supplier"

    r = anonymous_client.get(f"/audit-events?entity_id={pid}")
    assert len(r.json()) == 1 and r.json()[0]["entity_id"] == str(pid)

    r = anonymous_client.get("/audit-events?action=project.created")
    assert len(r.json()) == 1 and r.json()[0]["action"] == "project.created"
