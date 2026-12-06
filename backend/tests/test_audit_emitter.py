"""T31 Phase 3.6f-04 — emit_audit service.

Runs against procureai_t31_migration_test under SAVEPOINT. Every row is
rolled back by the conftest db_session fixture.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User, UserStatus
from app.security.passwords import hash_password
from app.security.tenant_auth import TenantContext
from app.services.audit import emit_audit


def _seed_tenant(db: Session) -> TenantContext:
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"audit-emit-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org); db.flush()
    user = User(
        email=f"u-{uuid.uuid4()}@example.com",
        password_hash=hash_password("unused"),
        status=UserStatus.ACTIVE.value,
    )
    db.add(user); db.flush()
    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db.flush()
    return TenantContext(
        user_id=user.id, organization_id=org.id,
        organization_kind=OrganizationKind.BUYER.value,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    )


def test_emit_creates_attributed_event(db_session: Session) -> None:
    tenant = _seed_tenant(db_session)
    entity_id = uuid.uuid4()
    req_id = "req-" + uuid.uuid4().hex[:12]

    event = emit_audit(
        db_session, tenant=tenant,
        action="project.created", entity_type="project", entity_id=entity_id,
        metadata={"name": "Tender A", "status": "draft"},
        request_id=req_id,
    )
    db_session.flush()

    assert event.organization_id == tenant.organization_id
    assert event.actor_user_id == tenant.user_id
    assert event.actor_role == MembershipRole.PROCUREMENT_OFFICER.value
    assert event.action == "project.created"
    assert event.entity_type == "project"
    assert event.entity_id == entity_id
    assert event.event_metadata == {"name": "Tender A", "status": "draft"}
    assert event.request_id == req_id

    # Readback proves same-session visibility.
    reloaded = db_session.get(AuditEvent, event.id)
    assert reloaded is not None
    assert reloaded.action == "project.created"


def test_emit_captures_request_id_none(db_session: Session) -> None:
    tenant = _seed_tenant(db_session)
    event = emit_audit(
        db_session, tenant=tenant,
        action="supplier.deleted", entity_type="supplier",
    )
    db_session.flush()
    assert event.request_id is None
    assert event.event_metadata == {}


def test_emit_accepts_full_allow_list(db_session: Session) -> None:
    tenant = _seed_tenant(db_session)
    meta = {
        "name": "widget", "status": "active", "role": "buyer_owner_admin",
        "reason": "renamed by admin", "before": {"name": "old"},
        "after": {"name": "new"}, "count": 3,
        "filename": "boq.pdf", "content_type": "application/pdf",
        "kind": "buyer",
    }
    event = emit_audit(
        db_session, tenant=tenant,
        action="project.updated", entity_type="project", metadata=meta,
    )
    db_session.flush()
    assert event.event_metadata == meta


@pytest.mark.parametrize("bad_action", [
    "bad action", "NoDot", "two.dots.here", "UPPER.case", "", ".verb",
    "noun.", "0noun.verb", "noun.0verb",
])
def test_emit_rejects_bad_action(db_session: Session, bad_action: str) -> None:
    tenant = _seed_tenant(db_session)
    with pytest.raises(ValueError, match="noun.verb"):
        emit_audit(db_session, tenant=tenant,
                   action=bad_action, entity_type="project")


@pytest.mark.parametrize("bad_key", [
    "password", "password_hash", "api_key", "apikey", "token", "cookie",
    "secret", "authorization", "bearer", "credential", "csrf",
    "storage_ref", "ssn", "email",  # last two: not in allow-list
])
def test_emit_rejects_bad_metadata_key(db_session: Session, bad_key: str) -> None:
    tenant = _seed_tenant(db_session)
    with pytest.raises(ValueError):
        emit_audit(db_session, tenant=tenant,
                   action="project.created", entity_type="project",
                   metadata={bad_key: "value"})


def test_emit_rejects_sensitive_value_substring(db_session: Session) -> None:
    """Allow-listed key with a sensitive substring in the VALUE is rejected."""
    tenant = _seed_tenant(db_session)
    with pytest.raises(ValueError, match="forbidden substring"):
        emit_audit(db_session, tenant=tenant,
                   action="project.updated", entity_type="project",
                   metadata={"reason": "new password is hunter2"})


def test_emit_rejects_oversize_metadata(db_session: Session) -> None:
    tenant = _seed_tenant(db_session)
    with pytest.raises(ValueError, match="2048-byte limit"):
        emit_audit(db_session, tenant=tenant,
                   action="project.created", entity_type="project",
                   metadata={"reason": "x" * 2100})


def test_emit_does_not_commit(db_session: Session) -> None:
    """The emitter adds to the session but never commits."""
    tenant = _seed_tenant(db_session)
    event = emit_audit(
        db_session, tenant=tenant,
        action="project.created", entity_type="project",
    )
    # Row is pending/new in the session — not yet flushed is fine, but
    # it's visible via identity map.
    assert event in db_session.new or event.id is not None
    # The outer SAVEPOINT is still active; no COMMIT happened.
    assert db_session.get_transaction() is not None


def test_emit_rollback_drops_event(db_session: Session) -> None:
    """A rollback at the caller's SAVEPOINT removes the audit row too."""
    from sqlalchemy.orm import sessionmaker

    tenant = _seed_tenant(db_session)
    db_session.flush()  # so tenant rows survive the nested rollback

    # Nested SAVEPOINT that we'll roll back.
    sp = db_session.begin_nested()
    event = emit_audit(
        db_session, tenant=tenant,
        action="project.created", entity_type="project",
    )
    db_session.flush()
    event_id = event.id
    assert db_session.get(AuditEvent, event_id) is not None
    sp.rollback()

    # After the rollback the row is gone from the DB view.
    assert db_session.get(AuditEvent, event_id) is None
