"""T31 Phase 3.6f-02 — AuditEvent ORM round-trip under SAVEPOINT.

Runs against ``procureai_t31_migration_test`` (DATABASE_URL set by the
caller). Every row inserted by this test rolls back when the test ends,
so ``audit_event`` stays empty and no legacy row is touched.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User, UserStatus
from app.security.passwords import hash_password


def test_audit_event_insert_round_trip(db_session: Session) -> None:
    # Seed a tenant + actor inside the SAVEPOINT so FKs resolve.
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"audit-tenant-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    user = User(
        email=f"audit-actor-{uuid.uuid4()}@example.com",
        password_hash=hash_password("unused"),
        status=UserStatus.ACTIVE.value,
    )
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()

    entity_id = uuid.uuid4()
    req_id = "req-" + uuid.uuid4().hex[:16]
    row = AuditEvent(
        organization_id=org.id,
        actor_user_id=user.id,
        actor_role=MembershipRole.PROCUREMENT_OFFICER.value,
        action="project.created",
        entity_type="project",
        entity_id=entity_id,
        event_metadata={"name": "Tender A", "status": "draft", "nested": {"k": 1}},
        request_id=req_id,
    )
    db_session.add(row); db_session.flush(); db_session.refresh(row)

    # 1. Python-side mapping sanity.
    assert isinstance(row.id, uuid.UUID)
    assert isinstance(row.occurred_at, datetime)
    assert row.occurred_at.tzinfo is not None
    assert row.organization_id == org.id
    assert row.actor_user_id == user.id
    assert row.actor_role == "procurement_officer"
    assert row.action == "project.created"
    assert row.entity_type == "project"
    assert row.entity_id == entity_id
    assert row.event_metadata == {"name": "Tender A", "status": "draft", "nested": {"k": 1}}
    assert row.request_id == req_id

    # 2. DB-side read-back via a fresh ORM load.
    reloaded = db_session.get(AuditEvent, row.id)
    assert reloaded is not None
    assert reloaded.event_metadata["nested"]["k"] == 1
    assert reloaded.action == "project.created"

    # 3. JSONB stored as JSONB (round-trips a nested dict, not a string).
    assert isinstance(reloaded.event_metadata, dict)
    assert reloaded.event_metadata["name"] == "Tender A"

    # 4. The DB column is named "metadata" even though the attribute is
    #    "event_metadata". Prove with a raw SELECT that the column name
    #    matches migration 0011.
    from sqlalchemy import text
    rows = db_session.execute(text(
        "SELECT metadata FROM audit_event WHERE id = :id"
    ), {"id": row.id}).all()
    assert len(rows) == 1
    assert rows[0][0] == {"name": "Tender A", "status": "draft", "nested": {"k": 1}}


def test_audit_event_defaults(db_session: Session) -> None:
    """id defaults to uuid.uuid4; event_metadata defaults to {} when omitted."""
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"audit-def-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()

    row = AuditEvent(
        organization_id=org.id,
        action="supplier.deleted",
        entity_type="supplier",
    )
    db_session.add(row); db_session.flush(); db_session.refresh(row)
    assert isinstance(row.id, uuid.UUID)
    assert row.event_metadata == {}
    assert row.actor_user_id is None
    assert row.entity_id is None
    assert row.request_id is None
    assert row.actor_role is None


def test_audit_event_action_check_rejects_bad_format(db_session: Session) -> None:
    """DB-level CHECK constraint enforces noun.verb format."""
    import pytest
    from sqlalchemy.exc import IntegrityError

    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"audit-bad-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()

    row = AuditEvent(
        organization_id=org.id,
        action="BAD ACTION WITH SPACES",
        entity_type="project",
    )
    db_session.add(row)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()  # clear the failed SAVEPOINT; outer teardown still rolls back.
