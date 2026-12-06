"""T23 — Schedule & Delivery Risk specialist (agent ``schedule_risk``).

Explicit handoff: calls ``lead_time_prediction`` through the runner
(recorded as a child ``agent_run`` when traced) and combines its ranges
with milestones and supplier commitments.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.models.project_milestone import ProjectMilestone, ProjectMilestoneItem
from app.models.supplier_engagement import DeliveryCommitment, ProjectSupplierAccess
from app.schemas.envelope import EnvelopeStatus, UnknownField
from app.services.schedule_risk import SEV_HIGH, SEV_MEDIUM, SEV_UNKNOWN, assess_item, worst
from app.specialists import _data
from app.specialists.contract import (
    VERIFICATION_REFERENCE_ONLY,
    SpecialistContext,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "schedule_risk"
VERSION = "1.0"
DISCLAIMER = (
    "Schedule risk combines recorded milestones, supplier commitments "
    "(self-declared claims) and T20 lead-time ranges using explicit rules. "
    "It recommends actions; it never changes orders, awards or dates."
)


class ItemRiskOut(BaseModel):
    boq_item_id: UUID
    line_no: int
    description: str | None
    supplier_name: str | None
    severity: str
    slack_days: int | None
    expected_date: date | None
    latest_date: date | None
    committed_date: date | None
    commitment_id: UUID | None
    causes: list[str]
    mitigations: list[str]
    explanation: list[str]
    lead_time_confidence: float | None


class MilestoneRisk(BaseModel):
    milestone_id: UUID
    name: str
    due_date: date
    days_remaining: int
    severity: str
    items: list[ItemRiskOut]


class CriticalItem(BaseModel):
    boq_item_id: UUID
    line_no: int
    severity: str
    milestones: list[str]
    reason: str


class ScheduleRiskPayload(SpecialistPayloadBase):
    as_of: date
    milestones: list[MilestoneRisk]
    critical_items: list[CriticalItem]
    counts: dict[str, int]


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    db = ctx.db
    milestones = list(db.scalars(
        select(ProjectMilestone)
        .where(ProjectMilestone.project_id == project.id,
               ProjectMilestone.organization_id == ctx.organization_id)
        .order_by(ProjectMilestone.due_date)
    ).all())
    if not milestones:
        payload = ScheduleRiskPayload(
            organization_id=ctx.organization_id, as_of=ctx.as_of, milestones=[],
            critical_items=[], counts={},
            human_review_reasons=["No milestones defined — schedule risk cannot be assessed"],
            limitations=["Add milestones and link BOQ lines to them first"],
        )
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL, confidence=clamp_confidence(0))

    links = db.execute(
        select(ProjectMilestoneItem.milestone_id, ProjectMilestoneItem.boq_item_id)
        .where(ProjectMilestoneItem.milestone_id.in_([m.id for m in milestones]))
    ).all()
    items_of: dict[UUID, list[UUID]] = defaultdict(list)
    milestones_of: dict[UUID, list[ProjectMilestone]] = defaultdict(list)
    ms_by_id = {m.id: m for m in milestones}
    for mid, bid in links:
        items_of[mid].append(bid)
        milestones_of[bid].append(ms_by_id[mid])

    # ---- Handoff to T20 ------------------------------------------------
    lt_env = ctx.call("lead_time_prediction", {})
    lt_items = {
        UUID(i["boq_item_id"]): i
        for i in ((lt_env.get("payload") or {}).get("items") or [])
    }

    # Commitments: map by (boq_item, vendor-master supplier) through the access row.
    commit_rows = db.execute(
        select(DeliveryCommitment, ProjectSupplierAccess.supplier_id)
        .join(ProjectSupplierAccess, ProjectSupplierAccess.id == DeliveryCommitment.access_id)
        .where(DeliveryCommitment.project_id == project.id,
               DeliveryCommitment.buyer_organization_id == ctx.organization_id)
    ).all()
    commits: dict[UUID, list[tuple[DeliveryCommitment, UUID | None]]] = defaultdict(list)
    for c, sup_id in commit_rows:
        commits[c.boq_item_id].append((c, sup_id))

    boqs = {b.id: b for b in _data.boq_items(db, project.id)}
    out_ms: list[MilestoneRisk] = []
    ev = []
    unknowns: list[UnknownField] = []
    review: list[str] = []
    assumptions = ["Orders are assumed to be placed on the as-of date (no PO dates recorded)"]
    item_severity: dict[UUID, str] = {}
    confs: list[float] = []

    for m in milestones:
        rows: list[ItemRiskOut] = []
        for bid in items_of.get(m.id, []):
            boq = boqs.get(bid)
            if boq is None:
                continue
            lt = lt_items.get(bid) or {}
            sup_id = UUID(lt["supplier_id"]) if lt.get("supplier_id") else None
            chosen = None
            for c, access_sup in commits.get(bid, []):
                if sup_id is not None and access_sup == sup_id:
                    chosen = c
            if chosen is None and len(commits.get(bid, [])) == 1 and sup_id is None:
                chosen = commits[bid][0][0]
                assumptions.append(f"L{boq.line_no}: the only supplier commitment was used (no matched supplier)")

            def _d(key: str) -> date | None:
                v = lt.get(key)
                return date.fromisoformat(v) if v else None

            risk = assess_item(
                due=m.due_date, as_of=ctx.as_of,
                earliest=_d("earliest_date"), expected=_d("expected_date"), latest=_d("latest_date"),
                committed=chosen.committed_delivery_date if chosen else None,
            )
            rows.append(ItemRiskOut(
                boq_item_id=bid, line_no=boq.line_no, description=boq.description,
                supplier_name=lt.get("supplier_name"), severity=risk.severity,
                slack_days=risk.slack_days, expected_date=_d("expected_date"),
                latest_date=_d("latest_date"),
                committed_date=chosen.committed_delivery_date if chosen else None,
                commitment_id=chosen.id if chosen else None,
                causes=risk.causes, mitigations=risk.mitigations, explanation=risk.explanation,
                lead_time_confidence=lt.get("confidence"),
            ))
            item_severity[bid] = worst([item_severity.get(bid, "ok"), risk.severity])
            if lt.get("confidence") is not None:
                confs.append(float(lt["confidence"]))
            if chosen is not None:
                ev.append(evidence(
                    "delivery_commitment", label=f"Commitment L{boq.line_no}",
                    commitment_id=chosen.id, boq_item_id=bid, verification=VERIFICATION_REFERENCE_ONLY,
                ))
            if risk.severity == SEV_UNKNOWN:
                unknowns.append(UnknownField(field_name=f"arrival:{bid}", reason="no estimate or commitment"))
            if risk.severity in (SEV_HIGH, SEV_UNKNOWN):
                review.append(f"{m.name} / L{boq.line_no}: {risk.severity} ({', '.join(risk.causes)})")
        ev.append(evidence("milestone", label=m.name, milestone_id=m.id, verification=VERIFICATION_REFERENCE_ONLY))
        out_ms.append(MilestoneRisk(
            milestone_id=m.id, name=m.name, due_date=m.due_date,
            days_remaining=(m.due_date - ctx.as_of).days,
            severity=worst([r.severity for r in rows]) if rows else SEV_UNKNOWN,
            items=rows,
        ))
        if not rows:
            review.append(f"{m.name}: no BOQ lines linked")

    critical: list[CriticalItem] = []
    for bid, ms in milestones_of.items():
        boq = boqs.get(bid)
        sev = item_severity.get(bid, SEV_UNKNOWN)
        if boq is None:
            continue
        if sev in (SEV_HIGH, SEV_MEDIUM):
            reason = "threatens a milestone"
        elif len(ms) > 1:
            reason = "dependency of several milestones"
        else:
            continue
        critical.append(CriticalItem(
            boq_item_id=bid, line_no=boq.line_no, severity=sev,
            milestones=[x.name for x in sorted(ms, key=lambda x: x.due_date)], reason=reason,
        ))
    critical.sort(key=lambda c: (-["ok", "low", "unknown", "medium", "high"].index(c.severity), c.line_no))

    counts: dict[str, int] = defaultdict(int)
    for s in item_severity.values():
        counts[s] += 1
    payload = ScheduleRiskPayload(
        organization_id=ctx.organization_id, as_of=ctx.as_of, milestones=out_ms,
        critical_items=critical, counts=dict(counts),
        assumptions=assumptions,
        limitations=[
            "No purchase-order dates are recorded; arrival is projected from the as-of date",
            "Supplier commitments are self-declared",
            "Inter-item installation sequencing is not modelled beyond shared milestones",
        ],
        human_review_reasons=review,
    )
    lt_failed = lt_env.get("status") == "failed"
    if lt_failed:
        payload.human_review_reasons.append("Lead-time handoff failed; arrivals unknown")
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.PARTIAL if (unknowns or lt_failed) else EnvelopeStatus.OK,
        confidence=clamp_confidence(sum(confs) / len(confs)) if confs else clamp_confidence(0),
        confidence_note="Inherited from T20 per-line confidence (rules themselves are deterministic)",
        evidence=ev,
        unknowns=unknowns,
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="schedule.risk.assess", version=VERSION, task="T23",
    description=(
        "Assess milestone delivery risk per BOQ line from milestones, supplier "
        "commitments and T20 lead-time ranges; returns severity, causes, "
        "critical items and recommended mitigations."
    ),
    method="Ordered deterministic rules over dates; consumes T20 via explicit handoff",
    model_kind="deterministic", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=False, disclaimer=DISCLAIMER, fn=run,
))
