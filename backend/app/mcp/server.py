"""Read-only MCP server exposing ProcureAI's deterministic specialists.

Three tools wrap existing services without duplicating logic:

- ``riskgraph.get`` — ``app.services.risk.compute_project_risks``.
- ``decisions.scores`` — ``app.services.decisiontrace.compute_project_scores``.
- ``compliance.checks.list`` — read query over ``ComplianceCheck``.

Each tool returns :class:`app.schemas.envelope.Envelope` with
``model_info.local=True`` and ``approx_cost_usd=Decimal("0.00")`` because
nothing here invokes an LLM.

Authorization: every tool call is gated by ``app.mcp.tenant.authorize``
(signed token with user / organization / role claims, re-checked against
the DB with the T31 rules, per-tool role allow-list), and every project id
is checked against the token's organization. No tool accepts an
organization id or role argument. Tokens are issued by ``POST /mcp/tokens``
behind an authenticated T31 session.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable
from uuid import UUID

logger = logging.getLogger(__name__)

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SessionLocal
from app.mcp.auth import BearerTokenVerifier
from app.mcp.tenant import authorize, http_token, stdio_token
from app.models.compliance_check import ComplianceCheck
from app.models.project import Project
from app.security.tenant_auth import TenantAccessDenied
from app.schemas.envelope import (
    Envelope,
    EnvelopeStatus,
    ErrorCode,
    ErrorDetail,
    EvidenceRef,
    ModelInfo,
    Provenance,
    UnknownField,
    now_utc,
)
from app.api.anomaly import list_project_flags as _list_anomaly_flags_rest
from app.schemas.anomaly import ANOMALY_DISCLAIMER
from app.schemas.bidlevel import BIDLEVEL_DISCLAIMER, BidLevelResponse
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
from app.services.bidlevel import compute_bidlevel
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


def _internal_error(
    *,
    specialist: str,
    disclaimer: str,
    project_id: UUID | None,
    started: float,
    exc: BaseException,
) -> dict[str, Any]:
    """Log the raw exception for diagnostics, return a safe generic envelope.
    Never surface str(exc) to MCP callers — it can carry SQL, DB URLs, file
    paths or other internal detail. See task spec §3."""
    logger.exception("%s internal error", specialist)
    return _failed_envelope(
        specialist=specialist,
        disclaimer=disclaimer,
        code=ErrorCode.INTERNAL_ERROR,
        message=f"{specialist} failed due to an internal error",
        project_id=project_id,
        started=started,
    )


# ---- Evidence helpers --------------------------------------------------------
# Every EvidenceRef below bundles ONLY identifiers + source_refs the underlying
# payload already carries. No synthetic project evidence, no invented document
# ids, page numbers or URLs. When a tool has no decision-bearing rows the list
# stays empty.


def _ev_from_cc_dict(d: dict[str, Any]) -> EvidenceRef:
    """Build an EvidenceRef from a ComplianceCheck-shape dict used in
    RiskGraph gate_reasons / risks buckets and in DecisionTrace gate_reasons.
    All values are passthroughs — no invention."""
    return EvidenceRef(
        kind="compliance_check",
        source_ref={
            "compliance_check_id": d.get("compliance_check_id"),
            "boq_item_id": d.get("boq_item_id"),
            "quote_item_id": d.get("quote_item_id"),
            "attribute": d.get("attribute"),
            "effective_result": d.get("effective_result"),
            "required_source_ref": d.get("required_source_ref"),
            "quoted_source_ref": d.get("quoted_source_ref"),
        },
        label=f"{d.get('attribute')}: {d.get('effective_result')}",
    )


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

    try:
        risk_payload = compute_project_risks(db, pid)
        resp = RiskGraphResponse(
            project_id=pid,
            suppliers=[s.as_dict() for s in risk_payload.suppliers],
            project_warnings=risk_payload.project_warnings,
        )
    except Exception as exc:  # noqa: BLE001 — surface as structured failure
        return _internal_error(
            specialist="riskgraph", disclaimer=RISKGRAPH_DISCLAIMER,
            project_id=pid, started=started, exc=exc,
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

    # Evidence: one EvidenceRef per unique ComplianceCheck cited in any
    # gate_reason / risks bucket, plus one per data_gap (quote parse warning).
    # Dedup by compliance_check_id so we don't double-emit when the same row
    # appears in both eligibility.gate_reasons and risks.mandatory_non_compliance.
    evidence: list[EvidenceRef] = []
    seen_cc: set[str] = set()
    for sup in resp.suppliers:
        for d in (sup.eligibility.gate_reasons or []):
            cc_id = str(d.get("compliance_check_id"))
            if cc_id and cc_id not in seen_cc:
                evidence.append(_ev_from_cc_dict(d))
                seen_cc.add(cc_id)
        for bucket in ("mandatory_non_compliance",
                       "non_mandatory_non_compliance",
                       "unknown_attributes"):
            for d in (sup.risks.get(bucket) or []):
                cc_id = str(d.get("compliance_check_id"))
                if cc_id and cc_id not in seen_cc:
                    evidence.append(_ev_from_cc_dict(d))
                    seen_cc.add(cc_id)
        for d in (sup.risks.get("data_gaps") or []):
            quote_id = d.get("quote_item_id")
            if quote_id is None:
                continue
            evidence.append(EvidenceRef(
                kind="data_gap",
                source_ref={
                    "quote_item_id": quote_id,
                    "line_no": d.get("line_no"),
                    "warnings": d.get("warnings"),
                    "source_ref": d.get("source_ref"),
                },
                label=f"data_gap:{(d.get('warnings') or ['?'])[0]}",
            ))

    env: Envelope[RiskGraphResponse] = Envelope(
        specialist="riskgraph",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        warnings=resp.project_warnings,
        unknowns=unknowns,
        evidence=evidence,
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

    try:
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
    except Exception as exc:  # noqa: BLE001 — surface as structured failure
        return _internal_error(
            specialist="decisions.scores", disclaimer=DECISION_TRACE_DISCLAIMER,
            project_id=pid, started=started, exc=exc,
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

    # Warnings: the only project-level warning source DecisionTrace surfaces
    # is cost_basis_detail.reason when cost_basis is uncomputable (e.g.,
    # 'no_eligible_suppliers'). Per-supplier uncomputable reasons already
    # live in `unknowns`, so they're not re-emitted here.
    warnings: list[str] = []
    if resp.cost_basis == "uncomputable":
        reason = (resp.cost_basis_detail or {}).get("reason")
        if reason:
            warnings.append(f"cost_basis_uncomputable:{reason}")

    # Evidence: one EvidenceRef per ComplianceCheck cited in any supplier's
    # eligibility.gate_reasons. Deduplicated by compliance_check_id.
    evidence: list[EvidenceRef] = []
    seen_cc: set[str] = set()
    for sup in resp.suppliers:
        for d in (sup.eligibility.gate_reasons or []):
            cc_id = str(d.get("compliance_check_id"))
            if cc_id and cc_id not in seen_cc:
                evidence.append(_ev_from_cc_dict(d))
                seen_cc.add(cc_id)

    env: Envelope[ScoresResponse] = Envelope(
        specialist="decisions.scores",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        warnings=warnings,
        unknowns=unknowns,
        evidence=evidence,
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

    try:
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
    except Exception as exc:  # noqa: BLE001 — surface as structured failure
        return _internal_error(
            specialist="compliance.checks", disclaimer=SPECCHECK_DISCLAIMER,
            project_id=pid, started=started, exc=exc,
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
    # Warnings: ComplianceCheckListResult has no project-level warning source
    # — every actionable datum is a ComplianceCheck row, which per rule 3 is
    # a finding, not a warning. envelope.warnings therefore stays [].

    # Evidence: one EvidenceRef per decision-bearing row — anything a reviewer
    # must look at (non_compliant / unknown automated result, or any reviewer
    # override). Routine 'compliant + no override' rows carry no actionable
    # evidence and are intentionally omitted to keep the list tight.
    evidence: list[EvidenceRef] = []
    for c in checks:
        if c.effective_result in ("non_compliant", "unknown") or c.override_result:
            evidence.append(EvidenceRef(
                kind="compliance_check",
                source_ref={
                    "compliance_check_id": str(c.id),
                    "boq_item_id": str(c.boq_item_id),
                    "quote_item_id": str(c.quote_item_id),
                    "item_match_id": str(c.item_match_id),
                    "attribute": c.attribute,
                    "effective_result": c.effective_result,
                    "required_source_ref": c.required_source_ref,
                    "quoted_source_ref": c.quoted_source_ref,
                },
                label=f"{c.attribute}: {c.effective_result}",
            ))

    env: Envelope[ComplianceCheckListResult] = Envelope(
        specialist="compliance.checks",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        unknowns=unknowns,
        evidence=evidence,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=SPECCHECK_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


def bidlevel_impl(db: Session, project_id: str) -> dict[str, Any]:
    """BidLevel pivot wrapped in Envelope v1.0. Read-only; never writes.

    Confidence is not emitted (None) — BidLevel reports structured facts,
    not probabilistic scores. ``human_escalation_required`` fires when any
    supplier column is not ``eligible`` or any confirmed cell is
    uncomparable (uncomparable reasons / unit or quantity mismatch / mixed
    currency on the line). Missing commercial fields are surfaced both in
    the payload (``missing_landed_fields``) and as ``unknowns`` entries so
    an orchestrator can see them without parsing the matrix.
    """
    started = time.perf_counter()
    pid = _parse_uuid(project_id)
    if pid is None:
        return _failed_envelope(
            specialist="bidlevel",
            disclaimer=BIDLEVEL_DISCLAIMER,
            code=ErrorCode.VALIDATION_ERROR,
            message="project_id is not a valid UUID",
            project_id=None,
            started=started,
        )

    if db.get(Project, pid) is None:
        return _failed_envelope(
            specialist="bidlevel",
            disclaimer=BIDLEVEL_DISCLAIMER,
            code=ErrorCode.PROJECT_NOT_FOUND,
            message=f"Project {pid} not found.",
            project_id=pid,
            started=started,
        )

    try:
        resp: BidLevelResponse = compute_bidlevel(db, pid)
    except Exception as exc:  # noqa: BLE001 — surface as structured failure
        return _internal_error(
            specialist="bidlevel", disclaimer=BIDLEVEL_DISCLAIMER,
            project_id=pid, started=started, exc=exc,
        )

    unknowns: list[UnknownField] = []
    needs_escalation = any(
        sup.eligibility != "eligible" for sup in resp.suppliers
    )
    for row in resp.lines:
        if row.warnings:
            needs_escalation = True
        for col_idx, cell in enumerate(row.cells):
            if cell is None:
                continue
            if cell.uncomparable_reasons:
                needs_escalation = True
            for field in cell.missing_landed_fields:
                sup_id = (
                    resp.suppliers[col_idx].supplier_id
                    if col_idx < len(resp.suppliers)
                    else None
                )
                unknowns.append(UnknownField(
                    field_name=(
                        f"bidlevel:supplier={sup_id}:boq={row.boq_item_id}:{field}"
                    ),
                    reason="missing_landed_input",
                ))

    # Evidence: one EvidenceRef per non-null cell that is NOT a clean landed
    # row — anything a reviewer needs to look at (uncomparable, missing
    # landed inputs, suggested-only, or a quoted-basis cell awaiting landed
    # adjustments). Clean 'landed' cells on confirmed matches are routine.
    evidence: list[EvidenceRef] = []
    for row in resp.lines:
        for col_idx, cell in enumerate(row.cells):
            if cell is None:
                continue
            is_decision_bearing = (
                cell.cost_basis != "landed"
                or cell.match_status != "confirmed"
                or cell.uncomparable_reasons
            )
            if not is_decision_bearing:
                continue
            sup_id = (
                str(resp.suppliers[col_idx].supplier_id)
                if col_idx < len(resp.suppliers) else None
            )
            evidence.append(EvidenceRef(
                kind="bidlevel_cell",
                source_ref={
                    "boq_item_id": str(row.boq_item_id),
                    "supplier_id": sup_id,
                    "quote_item_id": str(cell.quote_item_id),
                    "item_match_id": str(cell.item_match_id),
                    "match_status": cell.match_status,
                    "cost_basis": cell.cost_basis,
                    "missing_landed_fields": cell.missing_landed_fields,
                    "uncomparable_reasons": cell.uncomparable_reasons,
                    "source_ref": cell.source_ref,
                },
                label=f"bidlevel:L{row.line_no}:{cell.cost_basis}",
            ))

    env: Envelope[BidLevelResponse] = Envelope(
        specialist="bidlevel",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        warnings=resp.warnings,
        unknowns=unknowns,
        evidence=evidence,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=BIDLEVEL_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


def anomaly_flags_list_impl(db: Session, project_id: str) -> dict[str, Any]:
    """List existing anomaly flags with reviewer status + peer stats.
    Reuses the REST handler's query + peer-enrichment logic verbatim —
    never recomputes anomalies, never re-opens a reviewed flag."""
    started = time.perf_counter()
    pid = _parse_uuid(project_id)
    if pid is None:
        return _failed_envelope(
            specialist="anomaly.flags",
            disclaimer=ANOMALY_DISCLAIMER,
            code=ErrorCode.VALIDATION_ERROR,
            message="project_id is not a valid UUID",
            project_id=None,
            started=started,
        )

    if db.get(Project, pid) is None:
        return _failed_envelope(
            specialist="anomaly.flags",
            disclaimer=ANOMALY_DISCLAIMER,
            code=ErrorCode.PROJECT_NOT_FOUND,
            message=f"Project {pid} not found.",
            project_id=pid,
            started=started,
        )

    try:
        resp = _list_anomaly_flags_rest(pid, db)
    except Exception as exc:  # noqa: BLE001 — surface as structured failure
        return _internal_error(
            specialist="anomaly.flags", disclaimer=ANOMALY_DISCLAIMER,
            project_id=pid, started=started, exc=exc,
        )

    unknowns: list[UnknownField] = []
    for f in resp.flags:
        if f.peer_price_count < 2:
            unknowns.append(UnknownField(
                field_name=f"anomaly.flags:{f.id}:peer_median_price",
                reason=f"insufficient_peers:n={f.peer_price_count}",
            ))

    needs_escalation = any(f.status == "open" for f in resp.flags)
    # Warnings: AnomalyFlagListResult carries no project-level warning source.
    # Open flags are findings (per rule 3, NOT warnings) and already drive
    # `human_escalation_required` + `evidence`. envelope.warnings stays [].

    # Evidence: one EvidenceRef per OPEN flag (reviewer-closed flags are no
    # longer decision-bearing for an orchestrator). AnomalyFlagRead carries
    # no source_ref dict today — we pass through the real ids + peer context
    # the row already holds. No fabricated source location.
    evidence: list[EvidenceRef] = [
        EvidenceRef(
            kind="anomaly_flag",
            source_ref={
                "flag_id": str(f.id),
                "boq_item_id": str(f.boq_item_id),
                "quote_item_id": str(f.quote_item_id),
                "method": f.method,
                "reason": f.reason,
                "unit_price": str(f.unit_price) if f.unit_price is not None else None,
                "currency": f.currency,
                "peer_median_price": (
                    str(f.peer_median_price)
                    if f.peer_median_price is not None else None
                ),
                "peer_price_count": f.peer_price_count,
            },
            label=f"anomaly:{f.method}:{f.reason}",
        )
        for f in resp.flags if f.status == "open"
    ]

    env: Envelope[Any] = Envelope(
        specialist="anomaly.flags",
        specialist_version=SPECIALIST_VERSION,
        status=EnvelopeStatus.OK,
        unknowns=unknowns,
        evidence=evidence,
        human_escalation_required=needs_escalation,
        model_info=_model_info(_elapsed_ms(started)),
        provenance=Provenance(project_id=pid, created_at=now_utc()),
        disclaimer=ANOMALY_DISCLAIMER,
        payload=resp,
    )
    return env.model_dump(mode="json")


# ---- Tool wrappers (SessionLocal-bound; tenant-gated per call) ----------------
# SDK 2.3 note: `@srv.tool(...)` binds a function to one MCPServer instance's
# ToolManager. For dual-transport (stdio + streamable-http) we construct TWO
# instances, so wrappers are built per instance inside build_server() — each
# bound to its transport's token source — and registered via add_tool().


_SPECIALIST_LABEL = {
    "riskgraph.get": "riskgraph",
    "decisions.scores": "decisions.scores",
    "bidlevel.get": "bidlevel",
    "anomaly.flags.list": "anomaly.flags",
    "compliance.checks.list": "compliance.checks",
}


def _unauthorized(specialist: str, started: float) -> dict[str, Any]:
    # One generic answer for every auth failure: no user/org/role enumeration.
    return _failed_envelope(
        specialist=specialist, disclaimer="", code=ErrorCode.UNAUTHORIZED,
        message="unauthorized", project_id=None, started=started,
    )


def _foreign_project(db: Session, tenant: Any, project_id: Any, specialist: str, started: float) -> dict[str, Any] | None:
    """Opaque not-found unless the project belongs to the AUTHENTICATED org."""
    pid = _parse_uuid(project_id)
    if pid is None:
        return None  # the impl reports validation_error
    project = db.get(Project, pid)
    if project is None or project.organization_id != tenant.organization_id:
        return _failed_envelope(
            specialist=specialist, disclaimer="", code=ErrorCode.PROJECT_NOT_FOUND,
            message="Project not found.", project_id=None, started=started,
        )
    return None


def _gated_original(impl_name: str, tool: str, token_source: Callable[[], str | None]):
    label = _SPECIALIST_LABEL[tool]  # envelope `specialist` names are unchanged
    def tool_fn(project_id: str) -> dict[str, Any]:
        started = time.perf_counter()
        with SessionLocal() as db:
            try:
                tenant = authorize(db, token_source(), tool, get_settings())
            except TenantAccessDenied:
                return _unauthorized(label, started)
            denied = _foreign_project(db, tenant, project_id, label, started)
            if denied is not None:
                return denied
            # Looked up at call time so tests can stub the impl.
            return globals()[impl_name](db, project_id)
    return tool_fn


def run_specialist(db: Session, **kwargs: Any) -> dict[str, Any]:
    from app.specialists.runner import execute  # lazy: registry side effects
    return execute(db, **kwargs)


def _gated_specialist(agent: str, tool: str, token_source: Callable[[], str | None]):
    def tool_fn(project_id: str | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        with SessionLocal() as db:
            try:
                tenant = authorize(db, token_source(), tool, get_settings())
            except TenantAccessDenied:
                return _unauthorized(agent, started)
            project = None
            if project_id:
                if _parse_uuid(project_id) is None:
                    return _failed_envelope(
                        specialist=agent, disclaimer="", code=ErrorCode.VALIDATION_ERROR,
                        message="project_id is not a valid UUID", project_id=None, started=started,
                    )
                denied = _foreign_project(db, tenant, project_id, agent, started)
                if denied is not None:
                    return denied
                project = db.get(Project, _parse_uuid(project_id))
            try:
                # organization_id / role come ONLY from the gate; params cannot override them.
                return run_specialist(
                    db, agent=agent, organization_id=tenant.organization_id, project=project,
                    params=dict(params or {}), trace=False, allow_writes=False,
                    user_id=tenant.user_id, role=tenant.role,
                )
            finally:
                db.rollback()  # read-only channel: never persist anything
    return tool_fn


_INSTRUCTIONS = (
    "ProcureAI specialists: read-only procurement decision-support tools. "
    "Every response is an Envelope v1.0 with evidence, confidence, "
    "unknowns and human-escalation hints. No fabricated data. Every call "
    "requires a ProcureAI-issued token (HTTP: Authorization: Bearer; stdio: "
    "PROCUREAI_MCP_TOKEN) and is scoped to that token's organization."
)


# (impl name, tool name, description) — descriptions preserved verbatim.
_TOOLS: list[tuple[str, str, str]] = [
    (
        "riskgraph_impl",
        "riskgraph.get",
        (
            "Return the RiskGraph for a project: per-supplier risk roll-up "
            "(mandatory / non-mandatory / unknown / anomalies / data-gaps / "
            "single-source) plus three-state eligibility (eligible / ineligible / "
            "pending). Read-only."
        ),
    ),
    (
        "scores_impl",
        "decisions.scores",
        (
            "Return DecisionTrace weighted scores for a project. Five components "
            "(cost / compliance / delivery / warranty / risk) at weights "
            "35/30/15/10/10. Ineligible or pending suppliers are not scoreable; "
            "missing components yield an uncomputable weighted score (never a "
            "silent zero). Read-only."
        ),
    ),
    (
        "bidlevel_impl",
        "bidlevel.get",
        (
            "Return the BidLevel commercial pivot for a project: BOQ-line × "
            "supplier matrix with per-cell unit_price / quantity / cost basis, "
            "landed vs quoted totals, uncomparable reasons, missing commercial "
            "fields and inherited eligibility. Never ranks suppliers; "
            "uncomparable cells carry explicit reasons. Read-only."
        ),
    ),
    (
        "anomaly_flags_list_impl",
        "anomaly.flags.list",
        (
            "List AnomalyFlag rows for a project with the flagged quote's "
            "unit_price / currency / peer_median_price and reviewer decisions. "
            "Peer-median is None when fewer than two comparable peers exist. "
            "Read-only."
        ),
    ),
    (
        "compliance_checks_impl",
        "compliance.checks.list",
        (
            "List SpecCheck compliance-check rows for a project with their "
            "automated result, reviewer override (if any) and effective result. "
            "'unknown' is never silently 'compliant'. Read-only."
        ),
    ),
]


def build_server(with_http_auth: bool = False) -> MCPServer:
    """Construct a fresh MCPServer with the eleven read-only, tenant-gated tools.

    Every tool runs the same gate (``app.mcp.tenant.authorize``) on every
    call; only the token source differs: HTTP reads the bearer token the
    auth middleware accepted, stdio reads ``PROCUREAI_MCP_TOKEN``. T20–T29
    specialists that write (``document_ocr``) are never registered.

    With `with_http_auth=True` the server also carries an HMAC-SHA256
    ``BearerTokenVerifier`` and an ``AuthSettings`` configured for RFC-8707
    resource validation and required scopes (T32 Step 4). The HTTP
    entrypoint in ``app.mcp.http`` validates the underlying env settings
    before calling this with True; this factory assumes they are present
    and non-empty when the flag is set.
    """
    kwargs: dict[str, Any] = {
        "name": "procureai",
        "version": SPECIALIST_VERSION,
        "instructions": _INSTRUCTIONS,
    }
    if with_http_auth:
        s = get_settings()
        scopes = [
            sc.strip() for sc in s.mcp_http_required_scopes.split(",") if sc.strip()
        ]
        kwargs["auth"] = AuthSettings(
            issuer_url=s.mcp_http_issuer_url,
            resource_server_url=s.mcp_http_resource_url,
            required_scopes=scopes,
            validate_token_resource=True,
        )
        kwargs["token_verifier"] = BearerTokenVerifier(
            secret=s.mcp_http_token_secret,
            resource_url=s.mcp_http_resource_url,
            required_scopes=scopes,
        )
    srv: MCPServer = MCPServer(**kwargs)
    token_source = http_token if with_http_auth else stdio_token
    for impl_name, name, description in _TOOLS:
        srv.add_tool(_gated_original(impl_name, name, token_source), name=name, description=description)
    from app.specialists.registry import all_specs  # lazy: registry side effects
    for spec in all_specs():
        if spec.mcp_tool and not spec.writes:
            srv.add_tool(
                _gated_specialist(spec.name, spec.mcp_tool, token_source), name=spec.mcp_tool,
                description=f"{spec.description} [{spec.task}; {spec.method}] Read-only.",
            )
    return srv


# Backward-compatible module-level instance used by the stdio entrypoint and
# the existing contract tests. New callers should use build_server().
server = build_server()


__all__ = [
    "SPECIALIST_VERSION",
    "build_server",
    "server",
    "riskgraph_impl",
    "scores_impl",
    "compliance_checks_impl",
    "bidlevel_impl",
    "anomaly_flags_list_impl",
]
