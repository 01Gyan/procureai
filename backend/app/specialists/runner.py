"""Single execution path for every T20–T29 specialist.

REST (sync), the background worker (async) and MCP all call ``execute``.
The caller is responsible for tenant validation of ``project`` BEFORE
calling (REST: ``_require_project_in_tenant``; worker: the run row's
organization_id; MCP: ``organization_id`` argument checked against the
project). ``execute`` re-checks that the project belongs to the
organization as defence-in-depth.
"""

from __future__ import annotations

from sqlalchemy.exc import ProgrammingError

import logging
import time
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.agent_run import AgentRun
from app.models.project import Project
from app.schemas.envelope import ErrorCode
from app.services import agent_runs
from app.specialists.contract import (
    SpecialistContext,
    SpecialistInputError,
    SpecialistNotFound,
    failed,
    wrap,
)
from app.specialists.registry import get_spec

logger = logging.getLogger(__name__)

# Guards accidental recursion through handoffs.
MAX_HANDOFF_DEPTH = 3


def execute(
    db: Session,
    *,
    agent: str,
    organization_id: UUID,
    project: Project | None,
    params: dict[str, Any] | None = None,
    as_of: date | None = None,
    trace: bool = False,
    user_id: UUID | None = None,
    role: str | None = None,
    correlation_id: str | None = None,
    parent_run_id: UUID | None = None,
    run: AgentRun | None = None,
    allow_writes: bool = True,
    _depth: int = 0,
) -> dict[str, Any]:
    """Run one specialist and return its Envelope as a JSON-ready dict.

    ``trace=True`` records an ``agent_run`` row (or completes ``run`` when
    the worker passes the claimed row). Nothing here commits.
    """
    spec = get_spec(agent)
    params = dict(params or {})
    started = time.perf_counter()
    project_id = project.id if project is not None else None

    if project is not None and project.organization_id != organization_id:
        # Defence-in-depth: never compute across tenants.
        env = failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=None, code=ErrorCode.PROJECT_NOT_FOUND,
            message="project not found for this organization",
        ).model_dump(mode="json")
        return env
    if spec.requires_project and project is None:
        return failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=None, code=ErrorCode.VALIDATION_ERROR,
            message="this specialist requires a project",
        ).model_dump(mode="json")
    if spec.writes and not allow_writes:
        return failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, code=ErrorCode.UNAUTHORIZED,
            message="this specialist persists results and is not callable on a read-only channel",
        ).model_dump(mode="json")

    if trace and run is None:
        run = agent_runs.start_sync_run(
            db,
            organization_id=organization_id,
            project_id=project_id,
            agent=spec.name,
            agent_version=spec.version,
            params=params,
            user_id=user_id,
            role=role,
            parent_run_id=parent_run_id,
            correlation_id=correlation_id,
        )
    run_id = run.id if run is not None else None

    def _invoke(child_agent: str, child_params: dict[str, Any]) -> dict[str, Any]:
        if _depth + 1 > MAX_HANDOFF_DEPTH:
            raise SpecialistInputError("handoff depth exceeded")
        return execute(
            db, agent=child_agent, organization_id=organization_id, project=project,
            params=child_params, as_of=as_of, trace=trace, user_id=user_id, role=role,
            correlation_id=correlation_id, parent_run_id=run_id,
            allow_writes=allow_writes, _depth=_depth + 1,
        )

    ctx = SpecialistContext(
        db=db,
        organization_id=organization_id,
        project=project,
        as_of=as_of or date.today(),
        correlation_id=correlation_id,
        invoke=_invoke,
    )
    try:
        # Savepoint: a failing specialist (including a DB error) rolls back
        # only its own work and leaves the session usable for the trace row.
        with db.begin_nested():
            result = spec.fn(ctx, params)
        result.payload.handoffs = list(ctx.handoffs) + list(result.payload.handoffs)
        if result.payload.correlation_id is None:
            result.payload.correlation_id = correlation_id
        env = wrap(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, result=result, run_id=run_id,
        ).model_dump(mode="json")
    except SpecialistInputError as exc:
        env = failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, code=ErrorCode.VALIDATION_ERROR,
            message=str(exc)[:300], run_id=run_id,
        ).model_dump(mode="json")
    except SpecialistNotFound:
        # Opaque: same message whether the row is absent or belongs to another tenant.
        env = failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, code=ErrorCode.SUPPLIER_NOT_FOUND,
            message="supplier not found", run_id=run_id,
        ).model_dump(mode="json")
    except ProgrammingError as exc:
        # A table from the not-yet-applied migration 20261207_0013 (delivery
        # history, milestones, credentials): say so instead of a bare error.
        pending = getattr(exc.orig, "sqlstate", None) == "42P01"
        if not pending:
            logger.exception("specialist %s internal error", spec.name)
        env = failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, code=ErrorCode.INTERNAL_ERROR,
            message=(f"{spec.name} needs data from database migration 20261207_0013, which is not applied yet"
                     if pending else f"{spec.name} failed due to an internal error"),
            run_id=run_id,
        ).model_dump(mode="json")
    except Exception:  # noqa: BLE001 — never leak internals to callers
        logger.exception("specialist %s internal error", spec.name)
        env = failed(
            specialist=spec.name, version=spec.version, disclaimer=spec.disclaimer,
            started=started, project_id=project_id, code=ErrorCode.INTERNAL_ERROR,
            message=f"{spec.name} failed due to an internal error", run_id=run_id,
        ).model_dump(mode="json")

    if run is not None:
        agent_runs.finish_run(db, run, env)
    return env


__all__ = ["MAX_HANDOFF_DEPTH", "execute"]
