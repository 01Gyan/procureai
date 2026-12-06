"""Bookkeeping-failure unit tests for ``_record_evaluation_run``.

Fully mocked — ``write_v2.SessionLocal`` is replaced by fake sessions whose
``commit`` can be made to raise, so NO database is touched. These prove the
two guarantees added by the AgentRun reliability fix:

  * a FAILED-state persistence failure is logged and does NOT mask the
    original evaluation exception (which still propagates unchanged);
  * a COMPLETED-state persistence failure, after a successful evaluation, is
    surfaced explicitly as ``HTTPException(500, "evaluation_status_persist_failed")``
    rather than silently reporting a success that was never recorded.

They take no ``db_session`` fixture, so the autouse savepoint-routing fixture
leaves ``SessionLocal`` alone and this module's own monkeypatch wins.
"""

from __future__ import annotations

import logging
import types
import uuid

import pytest
from fastapi import HTTPException

from app.api import write_v2
from app.models.organization import OrganizationKind
from app.security.tenant_auth import TenantContext


class _FakeRec:
    """Minimal stand-in for a SessionLocal() context manager."""

    def __init__(self, fail_commit: bool):
        self._fail = fail_commit
        self.row = types.SimpleNamespace(status=None, error_code=None, finished_at=None)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def add(self, _obj):  # AgentRun insert + emit_audit's AuditEvent add
        pass

    def get(self, _model, _pk):  # FAILED/COMPLETED row lookup
        return self.row

    def commit(self):
        if self._fail:
            raise RuntimeError("simulated bookkeeping DB failure")

    def close(self):
        pass


def _factory(fail_calls: set[int]):
    """Return a SessionLocal() replacement; the Nth constructed session fails
    its commit iff N is in ``fail_calls`` (1 = RUNNING insert, 2 = outcome)."""
    state = {"n": 0}

    def make():
        state["n"] += 1
        return _FakeRec(fail_commit=state["n"] in fail_calls)

    return make


def _tenant() -> TenantContext:
    return TenantContext(
        organization_id=uuid.uuid4(),
        organization_kind=OrganizationKind.BUYER.value,
        user_id=None,
        role="buyer_owner_admin",
    )


def test_failed_persist_failure_is_logged_and_does_not_mask_original(monkeypatch, caplog):
    # Call 1 (RUNNING insert) commits fine; call 2 (FAILED update) commit raises.
    monkeypatch.setattr(write_v2, "SessionLocal", _factory({2}))

    class Boom(RuntimeError):
        pass

    def _blow():
        raise Boom("real evaluation failure")

    with caplog.at_level(logging.ERROR, logger="app.api.write_v2"):
        with pytest.raises(Boom):  # the ORIGINAL exception, not the bookkeeping one
            write_v2._record_evaluation_run(
                uuid.uuid4(), _tenant(),
                agent="speccheck", action="project.speccheck_ran",
                request_id=None, run=_blow,
            )

    assert any(
        "FAILED-state persistence failed" in r.getMessage() for r in caplog.records
    ), "bookkeeping failure must be logged separately"


def test_completed_persist_failure_is_reported_explicitly(monkeypatch, caplog):
    # Call 1 (RUNNING insert) commits fine; call 2 (COMPLETED update) commit raises.
    monkeypatch.setattr(write_v2, "SessionLocal", _factory({2}))

    with caplog.at_level(logging.ERROR, logger="app.api.write_v2"):
        with pytest.raises(HTTPException) as ei:
            write_v2._record_evaluation_run(
                uuid.uuid4(), _tenant(),
                agent="speccheck", action="project.speccheck_ran",
                request_id=None, run=lambda: {"ok": True},
            )

    assert ei.value.status_code == 500
    assert ei.value.detail == "evaluation_status_persist_failed"
    assert any(
        "COMPLETED-state persistence failed" in r.getMessage() for r in caplog.records
    ), "completed-persist failure must be logged"


def test_running_insert_failure_propagates_before_service_runs(monkeypatch):
    # Call 1 (RUNNING insert) commit raises → the service must never run and
    # the DB error propagates (no AgentRun attempt to mis-report).
    monkeypatch.setattr(write_v2, "SessionLocal", _factory({1}))
    ran = {"service": False}

    def _service():
        ran["service"] = True
        return {"ok": True}

    with pytest.raises(RuntimeError, match="simulated bookkeeping DB failure"):
        write_v2._record_evaluation_run(
            uuid.uuid4(), _tenant(),
            agent="speccheck", action="project.speccheck_ran",
            request_id=None, run=_service,
        )
    assert ran["service"] is False
