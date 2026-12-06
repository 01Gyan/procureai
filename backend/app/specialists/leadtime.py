"""T20 — Lead-time Prediction specialist (agent ``lead_time_prediction``)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.models.delivery_record import DeliveryRecord
from app.schemas.envelope import EnvelopeStatus, UnknownField
from app.services.leadtime import BASIS_NONE, LeadTimeEstimate, estimate_lead_time
from app.specialists import _data
from app.specialists.contract import (
    VERIFICATION_REFERENCE_ONLY,
    SpecialistContext,
    SpecialistInputError,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "lead_time_prediction"
VERSION = "1.0"
DISCLAIMER = (
    "Lead-time ranges are statistical summaries of the buyer's own recorded "
    "deliveries. They are not guarantees. Quoted lead times are supplier "
    "claims and are labelled as assumptions. Confidence is a heuristic, not "
    "a calibrated probability — see the T21 benchmark report."
)
MAX_EVIDENCE_RECORDS = 5


class LeadTimeItem(BaseModel):
    boq_item_id: UUID
    line_no: int
    description: str | None
    supplier_id: UUID | None
    supplier_name: str | None
    quote_item_id: UUID | None
    match_status: str | None
    category: str | None
    basis: str
    sample_size: int
    min_days: int | None
    expected_days: int | None
    max_days: int | None
    earliest_date: date | None
    expected_date: date | None
    latest_date: date | None
    quoted_lead_time_days: int | None
    quote_vs_history: str | None
    confidence: float
    factors: list[str]
    assumptions: list[str]
    review_reasons: list[str]
    history_record_ids: list[UUID]


class LeadTimePayload(SpecialistPayloadBase):
    as_of: date
    items: list[LeadTimeItem]


def _history(db, organization_id: UUID) -> list[DeliveryRecord]:
    return list(db.scalars(
        select(DeliveryRecord).where(
            DeliveryRecord.organization_id == organization_id,
            DeliveryRecord.delivered_on.is_not(None),
        )
    ).all())


def _days(r: DeliveryRecord) -> int:
    return (r.delivered_on - r.ordered_on).days  # type: ignore[operator]


def _add(as_of: date, days: int | None) -> date | None:
    return as_of + timedelta(days=days) if days is not None else None


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    only_boq = params.get("boq_item_id")
    if only_boq is not None:
        try:
            only_boq = UUID(str(only_boq))
        except ValueError as exc:
            raise SpecialistInputError("boq_item_id must be a UUID") from exc

    records = _history(ctx.db, ctx.organization_id)
    by_sup_cat: dict[tuple[UUID, str], list[DeliveryRecord]] = defaultdict(list)
    by_sup: dict[UUID, list[DeliveryRecord]] = defaultdict(list)
    by_cat: dict[str, list[DeliveryRecord]] = defaultdict(list)
    for r in records:
        cat = (r.category or "").strip().lower() or None
        if r.supplier_id is not None:
            by_sup[r.supplier_id].append(r)
            if cat:
                by_sup_cat[(r.supplier_id, cat)].append(r)
        if cat:
            by_cat[cat].append(r)

    matches = _data.matches_by_boq(ctx.db, project.id)
    items: list[LeadTimeItem] = []
    ev = []
    unknowns: list[UnknownField] = []
    review: list[str] = []

    for boq in _data.boq_items(ctx.db, project.id):
        if only_boq is not None and boq.id != only_boq:
            continue
        cat = _data.category_of(boq)
        cands = matches.get(boq.id, [])
        best = cands[0] if cands else None
        sup_id = best.quote.supplier_id if best else None

        sc = by_sup_cat.get((sup_id, cat), []) if sup_id and cat else []
        sa = by_sup.get(sup_id, []) if sup_id else []
        # Category pool excludes this supplier so "other suppliers" is literal.
        ca = [r for r in by_cat.get(cat, []) if r.supplier_id != sup_id] if cat else []
        est: LeadTimeEstimate = estimate_lead_time(
            supplier_category=[_days(r) for r in sc],
            supplier_any=[_days(r) for r in sa],
            category_any=[_days(r) for r in ca],
            quoted_weeks=best.quote.lead_time_weeks if best else None,
        )
        pool = {"supplier_category_history": sc, "supplier_history": sa, "category_history": ca}.get(est.basis, [])
        assumptions = list(est.assumptions) + [
            "Order is assumed to be placed on the as-of date",
        ]
        reasons = list(est.review_reasons)
        if best is None:
            reasons.append("No matched quote line — supplier unknown")
        elif best.match.status != "confirmed":
            assumptions.append("Supplier taken from a suggested (unconfirmed) match")
        if cat is None:
            assumptions.append("BOQ line has no 'category' attribute; category pools unavailable")

        items.append(LeadTimeItem(
            boq_item_id=boq.id, line_no=boq.line_no, description=boq.description,
            supplier_id=sup_id, supplier_name=best.supplier.name if best and best.supplier else None,
            quote_item_id=best.quote.id if best else None,
            match_status=best.match.status if best else None, category=cat,
            basis=est.basis, sample_size=est.sample_size,
            min_days=est.min_days, expected_days=est.expected_days, max_days=est.max_days,
            earliest_date=_add(ctx.as_of, est.min_days),
            expected_date=_add(ctx.as_of, est.expected_days),
            latest_date=_add(ctx.as_of, est.max_days),
            quoted_lead_time_days=est.quoted_days, quote_vs_history=est.quote_vs_history,
            confidence=est.confidence, factors=est.factors, assumptions=assumptions,
            review_reasons=reasons, history_record_ids=[r.id for r in pool],
        ))
        for r in pool[:MAX_EVIDENCE_RECORDS]:
            ev.append(evidence(
                "delivery_record", label=f"Delivery {r.ordered_on}→{r.delivered_on}",
                delivery_record_id=r.id, supplier_id=r.supplier_id, boq_item_id=boq.id,
                verification=VERIFICATION_REFERENCE_ONLY,
            ))
        if best is not None and best.quote.lead_time_weeks is not None:
            ref = best.quote.source_ref or {}
            ev.append(evidence(
                "quote_item", label=f"Quoted lead time L{best.quote.line_no}",
                quote_item_id=best.quote.id, document_id=best.quote.source_document_id,
                page_no=ref.get("page_no"), line_no=ref.get("line_no"),
                verification=VERIFICATION_REFERENCE_ONLY,
            ))
        if est.basis == BASIS_NONE:
            unknowns.append(UnknownField(field_name=f"lead_time:{boq.id}", reason="no history and no quoted lead time"))
        if reasons:
            review.append(f"L{boq.line_no}: " + "; ".join(reasons))

    payload = LeadTimePayload(
        organization_id=ctx.organization_id, as_of=ctx.as_of, items=items,
        limitations=[
            "Uses only deliveries recorded in ProcureAI for this organization",
            "Outstanding (undelivered) orders are not counted as samples",
            "No seasonality, quantity or logistics-route modelling",
        ],
        human_review_reasons=review,
    )
    estimated = [i for i in items if i.basis != BASIS_NONE]
    if not items:
        payload.human_review_reasons.append("No BOQ lines to estimate")
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL, confidence=clamp_confidence(0))
    conf = sum(i.confidence for i in items) / len(items)
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.OK if len(estimated) == len(items) else EnvelopeStatus.PARTIAL,
        confidence=clamp_confidence(conf),
        confidence_note="Mean of per-line heuristic confidences (see disclaimer)",
        evidence=ev,
        unknowns=unknowns,
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="leadtime.predict", version=VERSION, task="T20",
    description=(
        "Predict min / expected / max delivery for each BOQ line from the buyer's "
        "recorded delivery history (supplier+category → supplier → category), "
        "falling back to the supplier-quoted lead time as a labelled assumption."
    ),
    method="80% log-normal prediction interval (Student-t, inflated by sqrt(1+1/n)) over recorded deliveries, expected = median; MAD dispersion; heuristic confidence",
    model_kind="statistical", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=False, disclaimer=DISCLAIMER, fn=run,
))
