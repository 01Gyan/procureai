"""T27/T28 — agent-run trace and Postgres-backed job queue.

No broker, no new dependency: the queue is the ``agent_run`` table and the
claim is ``SELECT … FOR UPDATE SKIP LOCKED`` so several workers can poll
safely. Callers own the transaction (nothing here commits) except
``claim_next`` / ``recover_stale`` which the worker loop calls in their own
short transactions.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.agent_run import ACTIVE_RUN_STATUSES, AgentRun, AgentRunStatus

MAX_BACKOFF_SECONDS = 300
BASE_BACKOFF_SECONDS = 15
DEFAULT_LEASE_SECONDS = 600


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---- Pure state rules (unit-tested without a DB) ---------------------------

def backoff_seconds(attempt: int) -> int:
    """Exponential backoff after the ``attempt``-th failure (1-based), capped."""
    if attempt < 1:
        return 0
    return min(MAX_BACKOFF_SECONDS, BASE_BACKOFF_SECONDS * 2 ** (attempt - 1))


def status_after_failure(attempts: int, max_attempts: int, *, retryable: bool) -> str:
    if retryable and attempts < max_attempts:
        return AgentRunStatus.RETRYING.value
    return AgentRunStatus.FAILED.value


def lease_expired(lease_expires_at: datetime | None, now: datetime) -> bool:
    return lease_expires_at is not None and lease_expires_at < now


def summarize_envelope(env: dict[str, Any]) -> dict[str, Any]:
    """Pull the trace columns out of a dumped Envelope (no payload copying)."""
    payload = env.get("payload") or {}
    reasons = payload.get("human_review_reasons") or []
    conf = env.get("confidence")
    return {
        "confidence": Decimal(str(conf)) if conf is not None else None,
        "evidence_count": len(env.get("evidence") or []),
        "human_review_required": bool(env.get("human_escalation_required")),
        "human_review_reason": "; ".join(str(r) for r in reasons)[:2000] or None,
        "error_code": (env.get("error") or {}).get("code"),
    }


# ---- Trace rows -------------------------------------------------------------

def start_sync_run(
    db: Session,
    *,
    organization_id: UUID,
    project_id: UUID | None,
    agent: str,
    agent_version: str,
    params: dict[str, Any],
    user_id: UUID | None,
    role: str | None,
    parent_run_id: UUID | None,
    correlation_id: str | None,
) -> AgentRun:
    run = AgentRun(
        organization_id=organization_id,
        project_id=project_id,
        agent=agent,
        agent_version=agent_version,
        status=AgentRunStatus.RUNNING.value,
        mode="sync",
        input_params=params,
        requested_by_user_id=user_id,
        requested_role=role,
        parent_run_id=parent_run_id,
        correlation_id=correlation_id,
        attempts=1,
        max_attempts=1,
        started_at=utcnow(),
    )
    db.add(run)
    db.flush()  # children reference this id through parent_run_id
    return run


def finish_run(db: Session, run: AgentRun, env: dict[str, Any]) -> AgentRun:
    summary = summarize_envelope(env)
    ok = env.get("status") != "failed"
    run.output = env
    run.confidence = summary["confidence"]
    run.evidence_count = summary["evidence_count"]
    run.human_review_required = summary["human_review_required"]
    run.human_review_reason = summary["human_review_reason"]
    run.finished_at = utcnow()
    run.lease_expires_at = None
    if ok:
        run.status = AgentRunStatus.COMPLETED.value
        run.error_code = None
    else:
        run.error_code = summary["error_code"] or "failed"
        # Validation failures are not retryable; internal errors are.
        retryable = run.mode == "async" and run.error_code == "internal_error"
        run.status = status_after_failure(run.attempts, run.max_attempts, retryable=retryable)
        if run.status == AgentRunStatus.RETRYING.value:
            run.next_attempt_at = utcnow() + timedelta(seconds=backoff_seconds(run.attempts))
    db.add(run)
    return run


# ---- Queue ------------------------------------------------------------------

class DuplicateActiveRun(Exception):
    def __init__(self, existing: AgentRun) -> None:
        super().__init__("an active run with this task key already exists")
        self.existing = existing


def enqueue(
    db: Session,
    *,
    organization_id: UUID,
    project_id: UUID | None,
    agent: str,
    agent_version: str,
    params: dict[str, Any],
    task_key: str | None,
    user_id: UUID | None,
    role: str | None,
    correlation_id: str | None,
    max_attempts: int = 3,
) -> AgentRun:
    if task_key:
        existing = db.scalar(
            select(AgentRun).where(
                AgentRun.task_key == task_key,
                AgentRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )
        if existing is not None:
            raise DuplicateActiveRun(existing)
    run = AgentRun(
        organization_id=organization_id,
        project_id=project_id,
        agent=agent,
        agent_version=agent_version,
        status=AgentRunStatus.QUEUED.value,
        mode="async",
        task_key=task_key,
        input_params=params,
        requested_by_user_id=user_id,
        requested_role=role,
        correlation_id=correlation_id,
        max_attempts=max_attempts,
    )
    db.add(run)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        # Lost a race on the partial unique index — surface the winner.
        existing = db.scalar(
            select(AgentRun).where(
                AgentRun.task_key == task_key,
                AgentRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )
        if existing is None:
            raise
        raise DuplicateActiveRun(existing) from None
    return run


def claim_next(
    db: Session, *, worker_id: str, lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> AgentRun | None:
    now = utcnow()
    run = db.scalar(
        select(AgentRun)
        .where(
            AgentRun.status.in_([AgentRunStatus.QUEUED.value, AgentRunStatus.RETRYING.value]),
            or_(AgentRun.next_attempt_at.is_(None), AgentRun.next_attempt_at <= now),
        )
        .order_by(AgentRun.queued_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if run is None:
        return None
    run.status = AgentRunStatus.RUNNING.value
    run.attempts = (run.attempts or 0) + 1
    run.started_at = now
    run.worker_id = worker_id[:64]
    run.lease_expires_at = now + timedelta(seconds=lease_seconds)
    run.next_attempt_at = None
    db.add(run)
    return run


def recover_stale(db: Session) -> int:
    """Re-queue (or fail) runs whose worker lease expired — e.g. after a crash/restart."""
    now = utcnow()
    stale = db.scalars(
        select(AgentRun)
        .where(and_(
            AgentRun.status == AgentRunStatus.RUNNING.value,
            AgentRun.mode == "async",
            AgentRun.lease_expires_at.is_not(None),
            AgentRun.lease_expires_at < now,
        ))
        .with_for_update(skip_locked=True)
    ).all()
    for run in stale:
        run.status = status_after_failure(run.attempts, run.max_attempts, retryable=True)
        run.error_code = "lease_expired"
        run.lease_expires_at = None
        run.worker_id = None
        if run.status == AgentRunStatus.RETRYING.value:
            run.next_attempt_at = now
        else:
            run.finished_at = now
        db.add(run)
    return len(stale)


__all__ = [
    "DEFAULT_LEASE_SECONDS",
    "DuplicateActiveRun",
    "backoff_seconds",
    "claim_next",
    "enqueue",
    "finish_run",
    "lease_expired",
    "recover_stale",
    "start_sync_run",
    "status_after_failure",
    "summarize_envelope",
    "utcnow",
]
