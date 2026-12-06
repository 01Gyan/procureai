"""Real HTTP-route failure-path integration test for AgentRun persistence.

Exercises the ACTUAL V2 SpecCheck POST route with real committing
``SessionLocal()`` sessions (NOT the savepoint ``db_session`` fixture — this
module carries the ``real_sessions`` marker so the autouse savepoint-routing
fixture leaves ``write_v2.SessionLocal`` alone). The SpecCheck service is
forced to raise ``HTTPException(500, "speccheck_failed")``; the test proves the
dedicated AgentRun session persists FAILED independently of the request
session, and that the row is visible from a FRESH ``SessionLocal()`` after the
request returns — i.e. the service-session rollback did not erase it.

See ``test_evaluation_status_durability.py`` for the direct (non-HTTP) real-
session checks and ``test_evaluation_status.py`` for the savepoint happy path.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.api import write_v2
from app.auth import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE, _issue_session_v2
from app.db.session import SessionLocal
from app.main import app
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.organization import (
    Organization, OrganizationKind, OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole, OrganizationMembership,
)
from app.models.project import Project
from app.models.user import User, UserStatus

pytestmark = pytest.mark.real_sessions


def _seed() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    org_id, user_id, proj_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with SessionLocal() as s:
        # Flush per step: there are no ORM relationships here, so the unit of
        # work can't order the FK-dependent inserts on its own.
        s.add(Organization(
            id=org_id, kind=OrganizationKind.BUYER.value,
            name=f"http-fail buyer {org_id}",
            status=OrganizationStatus.ACTIVE.value,
        ))
        s.flush()
        s.add(User(
            id=user_id, email=f"http-fail-{user_id}@example.com",
            password_hash="unused-cookie-minted-directly",
            status=UserStatus.ACTIVE.value,
        ))
        s.flush()
        s.add(OrganizationMembership(
            user_id=user_id, organization_id=org_id,
            role=MembershipRole.PROCUREMENT_OFFICER.value,
        ))
        s.add(Project(id=proj_id, name="http-fail project", organization_id=org_id))
        s.commit()
    return org_id, user_id, proj_id


def _cleanup(org_id: uuid.UUID, user_id: uuid.UUID, proj_id: uuid.UUID) -> None:
    """Delete ONLY the rows this test created, children first."""
    with SessionLocal() as s:
        s.execute(text("DELETE FROM agent_run WHERE project_id = :p"), {"p": str(proj_id)})
        s.execute(text("DELETE FROM audit_event WHERE organization_id = :o"), {"o": str(org_id)})
        s.flush()
        s.execute(text("DELETE FROM project WHERE id = :p"), {"p": str(proj_id)})
        s.execute(
            text("DELETE FROM organization_membership WHERE user_id = :u AND organization_id = :o"),
            {"u": str(user_id), "o": str(org_id)},
        )
        s.flush()
        s.execute(text("DELETE FROM app_user WHERE id = :u"), {"u": str(user_id)})
        s.execute(text("DELETE FROM organization WHERE id = :o"), {"o": str(org_id)})
        s.commit()


def test_speccheck_route_failure_persists_failed_agentrun(monkeypatch):
    org_id, user_id, proj_id = _seed()
    try:
        def _boom(project_id, payload, db):
            # Stand in for the SpecCheck service shaping its HTTP error. In
            # production the service rolls back its own (request) session; the
            # AgentRun lives in its own committed transaction and must survive.
            raise HTTPException(status_code=500, detail="speccheck_failed")

        monkeypatch.setattr(write_v2._speccheck_mod, "run_project_speccheck", _boom)

        cookie, csrf, _iat = _issue_session_v2(
            os.environ["PROCUREAI_SESSION_SECRET"],
            user_id=user_id,
            current_org_id=org_id,
            role=MembershipRole.PROCUREMENT_OFFICER.value,
            username="http-fail-po",
        )
        # Bare TestClient → the REAL get_db (no savepoint override), so the
        # route runs against real independent sessions.
        with TestClient(app) as http:
            http.cookies.set(SESSION_COOKIE, cookie)
            http.cookies.set(CSRF_COOKIE, csrf)
            resp = http.post(
                f"/projects/{proj_id}/speccheck/run",
                headers={CSRF_HEADER: csrf},
            )

        assert resp.status_code == 500, resp.text
        assert resp.json()["detail"] == "speccheck_failed"

        # Fresh session: the FAILED AgentRun must be durably committed.
        with SessionLocal() as s:
            row = s.scalar(
                select(AgentRun)
                .where(AgentRun.project_id == proj_id)
                .where(AgentRun.agent == "speccheck")
            )
        assert row is not None, "FAILED AgentRun must survive the request-session rollback"
        assert row.status == AgentRunStatus.FAILED.value
        assert row.error_code == "speccheck_failed"
        assert row.finished_at is not None
    finally:
        _cleanup(org_id, user_id, proj_id)
