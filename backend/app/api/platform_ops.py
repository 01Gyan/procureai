"""Platform-admin operations view for T20–T29 (read-only).

Platform roles see run METADATA across tenants (agent, status, timings,
error code, organization name) — never specialist outputs or inputs,
which contain buyer evaluations. GET-only, per the tenant_auth rule for
``allow_platform``.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.agent_run import ACTIVE_RUN_STATUSES, AgentRun
from app.models.organization import Organization
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.services.ocr import ocr_status
from app.specialists.registry import all_specs

router = APIRouter(prefix="/platform-ops", tags=["platform-ops"])
_PLATFORM = require_v2_tenant_scope(allow_platform=True)  # roles=None → platform roles only
_BENCH = Path(__file__).resolve().parents[2] / "benchmarks" / "results" / "latest.json"


class RunMeta(BaseModel):
    id: uuid.UUID
    organization_name: str
    agent: str
    agent_version: str
    status: str
    mode: str
    attempts: int
    error_code: str | None
    human_review_required: bool
    confidence: Decimal | None
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    worker_id: str | None


@router.get("/agent-runs", response_model=list[RunMeta])
def all_agent_runs(
    status: str | None = None, agent: str | None = None, limit: int = Query(100, ge=1, le=500),
    tenant: TenantContext = Depends(_PLATFORM), db: Session = Depends(get_db),
) -> list[RunMeta]:
    stmt = select(AgentRun, Organization.name).join(Organization, Organization.id == AgentRun.organization_id)
    if status:
        stmt = stmt.where(AgentRun.status == status)
    if agent:
        stmt = stmt.where(AgentRun.agent == agent)
    rows = db.execute(stmt.order_by(AgentRun.queued_at.desc()).limit(limit)).all()
    return [RunMeta(organization_name=n, **{k: getattr(r, k) for k in RunMeta.model_fields if k != "organization_name"})
            for r, n in rows]


@router.get("/agent-stats")
def agent_stats(tenant: TenantContext = Depends(_PLATFORM), db: Session = Depends(get_db)) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=7)
    rows = db.execute(
        select(AgentRun.agent, AgentRun.status, func.count(), func.avg(AgentRun.confidence),
               func.avg(func.extract("epoch", AgentRun.finished_at - AgentRun.started_at)))
        .where(AgentRun.queued_at >= since).group_by(AgentRun.agent, AgentRun.status)
    ).all()
    by_agent: dict[str, dict[str, Any]] = {}
    for agent, st, n, conf, secs in rows:
        a = by_agent.setdefault(agent, {"total": 0, "by_status": {}, "mean_confidence": None, "mean_seconds": None})
        a["total"] += n
        a["by_status"][st] = n
        if st == "completed":
            a["mean_confidence"] = round(float(conf), 3) if conf is not None else None
            a["mean_seconds"] = round(float(secs), 3) if secs is not None else None
    queue = db.scalar(select(func.count()).select_from(AgentRun).where(
        AgentRun.status.in_(["queued", "retrying"]), AgentRun.mode == "async"))
    return {"window_days": 7, "queue_depth": queue, "agents": by_agent}


@router.get("/benchmarks")
def latest_benchmarks(tenant: TenantContext = Depends(_PLATFORM)) -> dict[str, Any]:
    if not _BENCH.is_file():
        return {"available": False, "hint": "run `python -m benchmarks.run` in backend/"}
    data = json.loads(_BENCH.read_text(encoding="utf-8"))
    for section in ("speccheck",):
        data.get(section, {}).pop("errors", None)  # case text not needed on the dashboard
    return {"available": True, **data}


@router.get("/system-health")
def system_health(tenant: TenantContext = Depends(_PLATFORM), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    ocr_ok, ocr_reason = ocr_status()
    worker: dict[str, Any] = {"last_async_start": None, "active_runs": None,
                              "note": "No heartbeat table: liveness is inferred from the latest async run start."}
    if db_ok:
        try:
            worker["last_async_start"] = db.scalar(
                select(func.max(AgentRun.started_at)).where(AgentRun.mode == "async"))
            worker["active_runs"] = db.scalar(select(func.count()).select_from(AgentRun).where(
                AgentRun.status.in_(list(ACTIVE_RUN_STATUSES))))
        except ProgrammingError as exc:
            if getattr(exc.orig, "sqlstate", None) != "42P01":
                raise
            db.rollback()  # agent_run comes from migration 0013; report the rest of the health check
            worker["note"] = "Worker status unavailable: migration 20261207_0013 (agent_run) is not applied."
    return {
        "database": {"ok": db_ok},
        "ocr": {"available": ocr_ok, "reason": ocr_reason, "engine": "tesseract (local, via PyMuPDF)"},
        "worker": worker,
        "specialists": [{"name": s.name, "task": s.task, "version": s.version, "local": s.local,
                         "model_kind": s.model_kind, "mcp_tool": s.mcp_tool, "writes": s.writes}
                        for s in all_specs()],
        "llm": {"used": False, "note": "No LLM is used by T20–T29 specialists; all methods are local rules/statistics."},
    }
