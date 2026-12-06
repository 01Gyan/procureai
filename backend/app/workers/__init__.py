"""T28 — background specialist worker.

Run with ``python -m app.workers`` from ``backend/`` (same ``.env`` as the
API). The queue is the ``agent_run`` table itself (``FOR UPDATE SKIP
LOCKED``), so several workers can run side by side without Redis/Celery and
a crash only costs one lease: ``recover_stale`` re-queues expired leases.
"""

from __future__ import annotations

import logging
import os
import socket
from datetime import date

from sqlalchemy.orm import Session

from app.models.project import Project
from app.services import agent_runs
from app.specialists.runner import execute

logger = logging.getLogger("app.workers")


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def process_one(db: Session, *, wid: str) -> bool:
    """Claim and execute one queued run, committing its outcome. False if the queue is empty."""
    agent_runs.recover_stale(db)
    db.commit()
    run = agent_runs.claim_next(db, worker_id=wid)
    if run is None:
        db.commit()
        return False
    run_id, agent = run.id, run.agent
    db.commit()  # persist the lease before the (possibly long) work starts
    params = dict(run.input_params or {})
    as_of = params.pop("as_of", None)
    project = db.get(Project, run.project_id) if run.project_id else None
    try:
        execute(
            db, agent=run.agent, organization_id=run.organization_id, project=project, params=params,
            as_of=date.fromisoformat(as_of) if as_of else None, trace=True, run=run,
            user_id=run.requested_by_user_id, role=run.requested_role, correlation_id=run.correlation_id,
        )
        db.commit()
        logger.info("run %s agent=%s finished", run_id, agent)
    except Exception:  # noqa: BLE001 — keep the worker alive; the lease expiry re-queues the run
        logger.exception("worker failed to record run %s", run_id)
        db.rollback()
    return True


__all__ = ["process_one", "worker_id"]
