"""Read-only MCP server exposing ProcureAI's deterministic specialists.

Three tools wrap existing services without duplicating logic:

- ``riskgraph.get`` — ``app.services.risk.compute_project_risks``.
- ``decisions.scores`` — ``app.services.decisiontrace.compute_project_scores``.
- ``compliance.checks.list`` — read query over ``ComplianceCheck``.

Each tool returns :class:`app.schemas.envelope.Envelope` with
``model_info.local=True`` and ``approx_cost_usd=Decimal("0.00")`` because
nothing here invokes an LLM.

shortcut: tools are read-only — no authN/authZ. Any future write tool
MUST land with a token verifier and MUST flip ``IDENTITY_VERIFIED`` through
``app.schemas.review`` when the caller is authenticated. Do not claim
offline / authenticated MCP until those are in.
"""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.compliance_check import ComplianceCheck
from app.models.project import Project
from app.schemas.envelope import (
    Envelope,
    EnvelopeStatus,
    ErrorCode,
    ErrorDetail,
    ModelInfo,
    Provenance,
    UnknownField,
    now_utc,
)
from app.schemas.review import (
    DECISION_TRACE_DISCLAIMER,
    RISKGRAPH_DISCLAIMER,
    RiskGraphResponse,
    ScoresResponse,
)
from app.schemas.speccheck import (
    SPECCHECK_DISCLAIMER,
    ComplianceCheckListResult,
    ComplianceCheckRead,
)
from app.services.decisiontrace import (
    WEIGHT_COMPLIANCE,
    WEIGHT_COST,
    WEIGHT_DELIVERY,
    WEIGHT_RISK,
    WEIGHT_WARRANTY,
    compute_project_scores,
)
from app.services.risk import compute_project_risks

SPECIALIST_VERSION = "0.1"


def _parse_uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _model_info(latency_ms: int) -> ModelInfo:
    # Deterministic tools: local, zero cost, no model identity.
    return ModelInfo(latency_ms=latency_ms)


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _failed_envelope(
    *,
    specialist: str,
    disclaimer: str,
    code: ErrorCode,
    message: str,
    project_id: UUID | None,
    started: float,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    env: Envelope[Any] = Envelope(
        specialist=specialist,
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.FAILED,
        error=ErrorDetail(code=code, message=message, details=details),
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=project_id, created_at=now_utc()),
        disclaimer=disclaimer,
    )
    return env.model_dump(mode="json")


# ---- Specialist implementations (unit-testable with an injected session) ----


def riskgraph_impl(db: Session, project_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    pid = _parse_uuid(project_id)
    if pid is None:
        return _failed_envelope(
            specialist="riskgraph",
            disclaimer=RISKGRAPH_DISCLAIMER,
            code=ErrorCode.VALIDATION_ERROR,
            message="project_id is not a valid UUID",
            project_id=None,
            started=started,
        )

    if db.get(Project, pid) is None:
        return _failed_envelope(
            specialist="riskgraph",
            disclaimer=RISKGRAPH_DISCLAIMER,
            code=ErrorCode.PROJECT_NOT_FOUND,
            message=f"Project {pid} not found.",
            project_id=pid,
            started=started,
        )

    risk_payload = compute_project_risks(db, pid)
    resp = RiskGraphResponse(
        project_id=pid,
        suppliers=[s.as_dict() for s in risk_payload.suppliers],
        project_warnings=risk_payload.project_warnings,
    )

    unknowns: list[UnknownField] = []
    for sup in resp.suppliers:
        for pr in sup.eligibility.pending_reasons:
            unknowns.append(UnknownField(
                field_name=(
                    f"eligibility:{sup.supplier_id}:boq={pr.get('boq_item_id')}"
                    f":attr={pr.get('attribute') or '*'}"
                ),
                reason=str(pr.get("reason") or "pending"),
            ))

    needs_escalation = any(
        sup.eligibility.status in ("ineligible", "pending") for sup in resp.suppliers
    )

    env: Envelope[RiskGraphResponse] = Envelope(
        specialist="riskgraph",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        warnings=resp.project_warnings,
        unknowns=unknowns,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=RISKGRAPH_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


def scores_impl(db: Session, project_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    pid = _parse_uuid(project_id)
    if pid is None:
        return _failed_envelope(
            specialist="decisions.scores",
            disclaimer=DECISION_TRACE_DISCLAIMER,
            code=ErrorCode.VALIDATION_ERROR,
            message="project_id is not a valid UUID",
            project_id=None,
            started=started,
        )

    if db.get(Project, pid) is None:
        return _failed_envelope(
            specialist="decisions.scores",
            disclaimer=DECISION_TRACE_DISCLAIMER,
            code=ErrorCode.PROJECT_NOT_FOUND,
            message=f"Project {pid} not found.",
            project_id=pid,
            started=started,
        )

    risks = compute_project_risks(db, pid)
    scores = compute_project_scores(db, pid, risks)
    resp = ScoresResponse(
        project_id=pid,
        cost_basis=scores.cost_basis,
        cost_basis_detail=scores.cost_basis_detail,
        suppliers=[s.as_dict() for s in scores.suppliers],
        weights={
            "cost": WEIGHT_COST,
            "compliance": WEIGHT_COMPLIANCE,
            "delivery": WEIGHT_DELIVERY,
            "warranty": WEIGHT_WARRANTY,
            "risk": WEIGHT_RISK,
        },
    )

    unknowns: list[UnknownField] = []
    for sup in resp.suppliers:
        for name in ("cost", "compliance", "delivery", "warranty", "risk"):
            comp = getattr(sup, name)
            if comp.value is None and comp.uncomputable_reason:
                unknowns.append(UnknownField(
                    field_name=f"score:{sup.supplier_id}:{name}",
                    reason=comp.uncomputable_reason,
                ))

    needs_escalation = (
        resp.cost_basis == "uncomputable"
        or any(not sup.scoreable for sup in resp.suppliers)
    )

    env: Envelope[ScoresResponse] = Envelope(
        specialist="decisions.scores",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        unknowns=unknowns,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=DECISION_TRACE_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


def compliance_checks_impl(db: Session, project_id: str) -> dict[str, Any]:
    started = time.perf_counter()
    pid = _parse_uuid(project_id)
    if pid is None:
        return _failed_envelope(
            specialist="compliance.checks",
            disclaimer=SPECCHECK_DISCLAIMER,
            code=ErrorCode.VALIDATION_ERROR,
            message="project_id is not a valid UUID",
            project_id=None,
            started=started,
        )

    if db.get(Project, pid) is None:
        return _failed_envelope(
            specialist="compliance.checks",
            disclaimer=SPECCHECK_DISCLAIMER,
            code=ErrorCode.PROJECT_NOT_FOUND,
            message=f"Project {pid} not found.",
            project_id=pid,
            started=started,
        )

    rows = db.scalars(
        select(ComplianceCheck)
        .where(ComplianceCheck.project_id == pid)
        .order_by(ComplianceCheck.attribute)
    ).all()
    checks = [ComplianceCheckRead.model_validate(r) for r in rows]
    resp = ComplianceCheckListResult(
        project_id=pid,
        checks=checks,
        disclaimer=SPECCHECK_DISCLAIMER,
    )

    unknowns = [
        UnknownField(
            field_name=f"compliance_check:{c.attribute}:{c.id}",
            reason=c.reason,
        )
        for c in checks
        if c.effective_result == "unknown"
    ]

    needs_escalation = any(
        c.effective_result in ("non_compliant", "unknown") for c in checks
    )

    env: Envelope[ComplianceCheckListResult] = Envelope(
        specialist="compliance.checks",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        unknowns=unknowns,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=SPECCHECK_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


# ---- MCP wiring --------------------------------------------------------------


server = MCPServer(
    name="procureai",
    version=SPECIALIST_VERSION,
    instructions=(
        "ProcureAI specialists: read-only procurement decision-support tools. "
        "Every response is an Envelope v1.0 with evidence, confidence, "
        "unknowns and human-escalation hints. No fabricated data."
    ),
)


@server.tool(
    name="riskgraph.get",
    description=(
        "Return the RiskGraph for a project: per-supplier risk roll-up "
        "(mandatory / non-mandatory / unknown / anomalies / data-gaps / "
        "single-source) plus three-state eligibility (eligible / ineligible / "
        "pending). Read-only."
    ),
)
def riskgraph_get(project_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        return riskgraph_impl(db, project_id)


@server.tool(
    name="decisions.scores",
    description=(
        "Return DecisionTrace weighted scores for a project. Five components "
        "(cost / compliance / delivery / warranty / risk) at weights "
        "35/30/15/10/10. Ineligible or pending suppliers are not scoreable; "
        "missing components yield an uncomputable weighted score (never a "
        "silent zero). Read-only."
    ),
)
def decisions_scores(project_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        return scores_impl(db, project_id)


@server.tool(
    name="compliance.checks.list",
    description=(
        "List SpecCheck compliance-check rows for a project with their "
        "automated result, reviewer override (if any) and effective result. "
        "'unknown' is never silently 'compliant'. Read-only."
    ),
)
def compliance_checks_list(project_id: str) -> dict[str, Any]:
    with SessionLocal() as db:
        return compliance_checks_impl(db, project_id)


__all__ = [
    "SPECIALIST_VERSION",
    "server",
    "riskgraph_impl",
    "scores_impl",
    "compliance_checks_impl",
]
