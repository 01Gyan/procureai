"""Durability tests for ``_record_evaluation_run``.

These do not use the savepoint-mode ``db_session`` fixture. Instead, a
real :func:`app.db.session.SessionLocal` creates and commits a minimal
``Organization`` + ``Project``, then ``_record_evaluation_run`` is called
directly (the whole v2 request stack is bypassed because the point is
to prove the AgentRun persistence contract, not the HTTP wiring). After
each run, a FRESH ``SessionLocal()`` session asserts the AgentRun row
is observable — i.e., it was committed to the database, not stranded in
an uncommitted session that ``get_db``'s ``close()`` would discard.

The org/project rows are deleted in each test's ``finally`` block.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.api import write_v2
from app.db.session import SessionLocal
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.organization import Organization, OrganizationKind, OrganizationStatus
from app.models.project import Project
from app.security.tenant_auth import TenantContext

# Real cross-session durability: these must run against real committing
# SessionLocal() instances, never the savepoint-wrapped db_session connection.
pytestmark = pytest.mark.real_sessions


def _commit_org_and_project(name_prefix: str) -> tuple[uuid.UUID, uuid.UUID]:
    org_id = uuid.uuid4()
    proj_id = uuid.uuid4()
    with SessionLocal() as s:
        s.add(Organization(
            id=org_id,
            kind=OrganizationKind.BUYER.value,
            name=f"{name_prefix} org {org_id}",
            status=OrganizationStatus.ACTIVE.value,
        ))
        s.add(Project(id=proj_id, name=f"{name_prefix} project", organization_id=org_id))
        s.commit()
    return org_id, proj_id


def _cleanup(agent_run_ids: list[uuid.UUID], proj_id: uuid.UUID, org_id: uuid.UUID) -> None:
    from sqlalchemy import text
    with SessionLocal() as s:
        # Child rows first: AgentRun + audit_event reference both org and project.
        s.execute(text("DELETE FROM agent_run WHERE project_id = :p"), {"p": str(proj_id)})
        s.execute(text("DELETE FROM audit_event WHERE organization_id = :o"), {"o": str(org_id)})
        s.flush()
        s.execute(text("DELETE FROM project WHERE id = :p"), {"p": str(proj_id)})
        s.flush()
        s.execute(text("DELETE FROM organization WHERE id = :o"), {"o": str(org_id)})
        s.commit()
    del agent_run_ids  # ids are implied by the project filter above


def _tenant(org_id: uuid.UUID) -> TenantContext:
    return TenantContext(
        organization_id=org_id,
        organization_kind=OrganizationKind.BUYER.value,
        user_id=None,
        role="buyer_po",
    )


def _latest_agentrun_via_fresh_session(proj_id: uuid.UUID, agent: str) -> AgentRun | None:
    """Open a BRAND-NEW SessionLocal and read the latest AgentRun. If the
    production write didn't commit, this returns None."""
    with SessionLocal() as s:
        return s.scalar(
            select(AgentRun)
            .where(AgentRun.project_id == proj_id)
            .where(AgentRun.agent == agent)
            .order_by(AgentRun.queued_at.desc())
            .limit(1)
        )


@pytest.mark.parametrize("agent,action", [
    ("speccheck", "project.speccheck_ran"),
    ("price_anomaly", "project.anomaly_scan_ran"),
])
def test_successful_run_is_durably_recorded_as_completed(agent, action):
    """Service succeeds → AgentRun committed as COMPLETED; visible from a
    fresh session even though the caller's session has been closed."""
    org_id, proj_id = _commit_org_and_project("durable-success")
    created: list[uuid.UUID] = []
    try:
        def _happy_service():
            # Simulates what run_project_speccheck does on success: commits
            # the caller's shared session. We don't have a shared session
            # here because we're bypassing the v2 route — just return a
            # stand-in result object.
            return {"ok": True, "rows_created": 0}

        result = write_v2._record_evaluation_run(
            proj_id, _tenant(org_id),
            agent=agent,
            action=action,
            request_id=None,
            run=_happy_service,
        )
        assert result == {"ok": True, "rows_created": 0}

        row = _latest_agentrun_via_fresh_session(proj_id, agent)
        assert row is not None, (
            f"AgentRun for {agent} must be durable across session close"
        )
        created.append(row.id)
        assert row.status == AgentRunStatus.COMPLETED.value
        assert row.finished_at is not None
        assert row.error_code is None
        assert row.organization_id == org_id
    finally:
        _cleanup(created, proj_id, org_id)


@pytest.mark.parametrize("agent,action", [
    ("speccheck", "project.speccheck_ran"),
    ("price_anomaly", "project.anomaly_scan_ran"),
])
def test_zero_findings_run_is_still_completed(agent, action):
    """A service that returns an empty/zero-row result is still a
    successful COMPLETED run. Guards against regressions that would
    decide completion from downstream row counts."""
    org_id, proj_id = _commit_org_and_project("durable-zero")
    created: list[uuid.UUID] = []
    try:
        def _zero_findings():
            return {"ok": True, "rows_created": 0, "flags_created": 0}

        write_v2._record_evaluation_run(
            proj_id, _tenant(org_id),
            agent=agent,
            action=action,
            request_id=None,
            run=_zero_findings,
        )
        row = _latest_agentrun_via_fresh_session(proj_id, agent)
        assert row is not None
        created.append(row.id)
        assert row.status == AgentRunStatus.COMPLETED.value
    finally:
        _cleanup(created, proj_id, org_id)


@pytest.mark.parametrize("agent,action", [
    ("speccheck", "project.speccheck_ran"),
    ("price_anomaly", "project.anomaly_scan_ran"),
])
def test_deliberate_failure_is_durably_recorded_as_failed(agent, action):
    """Service raises → AgentRun committed as FAILED with error_code set.
    Exception re-raises. A fresh session sees the failed row."""
    org_id, proj_id = _commit_org_and_project("durable-fail")
    created: list[uuid.UUID] = []
    try:
        class Boom(RuntimeError):
            pass

        def _blow():
            raise Boom("deliberate failure")

        with pytest.raises(Boom):
            write_v2._record_evaluation_run(
                proj_id, _tenant(org_id),
                agent=agent,
                action=action,
                request_id=None,
                run=_blow,
            )

        row = _latest_agentrun_via_fresh_session(proj_id, agent)
        assert row is not None, (
            f"Failed AgentRun for {agent} must be durable across session close"
        )
        created.append(row.id)
        assert row.status == AgentRunStatus.FAILED.value
        assert row.error_code == "Boom"
        assert row.finished_at is not None
    finally:
        _cleanup(created, proj_id, org_id)


def test_never_stays_running_after_the_call_returns():
    """After _record_evaluation_run returns (success) or raises (failure),
    no AgentRun row for this run is in RUNNING state in the DB."""
    org_id, proj_id = _commit_org_and_project("no-stale-running")
    created: list[uuid.UUID] = []
    try:
        # One happy run, one failed run.
        write_v2._record_evaluation_run(
            proj_id, _tenant(org_id),
            agent="speccheck",
            action="project.speccheck_ran",
            request_id=None,
            run=lambda: {"ok": True},
        )
        with pytest.raises(RuntimeError):
            write_v2._record_evaluation_run(
                proj_id, _tenant(org_id),
                agent="price_anomaly",
                action="project.anomaly_scan_ran",
                request_id=None,
                run=lambda: (_ for _ in ()).throw(RuntimeError("x")),
            )

        with SessionLocal() as s:
            rows = s.scalars(
                select(AgentRun).where(AgentRun.project_id == proj_id)
            ).all()
            created.extend(r.id for r in rows)
            running = [r for r in rows if r.status == AgentRunStatus.RUNNING.value]
            assert not running, (
                f"No AgentRun row may remain in RUNNING after the call returns: {running}"
            )
            # finished_at must be set on both.
            assert all(r.finished_at is not None for r in rows)
    finally:
        _cleanup(created, proj_id, org_id)
