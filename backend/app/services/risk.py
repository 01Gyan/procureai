"""Per-supplier risk aggregation and three-state eligibility.

Computed on read from existing tables: ``compliance_check``, ``anomaly_flag``,
``item_match``, ``quote_item.warnings``, ``boq_item.attributes``. No new
persistence of aggregates — the inputs are authoritative.

Eligibility:
  * ``ineligible`` — one or more authoritative mandatory non_compliant.
  * ``pending``    — at least one mandatory attribute is unverified
                     (unknown result, missing authoritative row, or only
                     provisional).
  * ``eligible``   — every mandatory attribute has an authoritative,
                     effective_result == 'compliant' row.

Provisional findings are listed in the roll-up but never fire the gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.anomaly_flag import AnomalyFlag, AnomalyStatus
from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


@dataclass
class SupplierRiskPayload:
    supplier_id: UUID
    supplier_name: str
    eligibility: dict[str, Any]
    risks: dict[str, list[dict[str, Any]]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": str(self.supplier_id),
            "supplier_name": self.supplier_name,
            "eligibility": self.eligibility,
            "risks": self.risks,
        }


@dataclass
class ProjectRiskPayload:
    suppliers: list[SupplierRiskPayload] = field(default_factory=list)
    project_warnings: list[str] = field(default_factory=list)


def _boq_mandatory_attrs(boq: BoqItem) -> list[str]:
    env = boq.attributes or {}
    return list(env.get("mandatory") or [])


def _ref_from_check(c: ComplianceCheck) -> dict[str, Any]:
    return {
        "compliance_check_id": str(c.id),
        "boq_item_id": str(c.boq_item_id),
        "quote_item_id": str(c.quote_item_id),
        "attribute": c.attribute,
        "required_value": c.required_value,
        "quoted_value": c.quoted_value,
        "reason": c.reason,
        "rule_applied": c.rule_applied,
        "automated_result": c.result,
        "override_result": c.override_result,
        "effective_result": c.effective_result,
        "required_source_ref": c.required_source_ref,
        "quoted_source_ref": c.quoted_source_ref,
        "provisional": c.provisional,
        "reviewer_override": c.override_result is not None,
    }


def compute_project_risks(db: Session, project_id: UUID) -> ProjectRiskPayload:
    out = ProjectRiskPayload()

    # Suppliers that have any quote_item in this project.
    supplier_ids: list[UUID] = list(
        db.scalars(
            select(QuoteItem.supplier_id)
            .where(QuoteItem.project_id == project_id)
            .where(QuoteItem.supplier_id.isnot(None))
            .distinct()
        ).all()
    )

    # Project-level signal: unattributed quote items (failed supplier linking).
    unattributed = db.scalar(
        select(QuoteItem.id)
        .where(QuoteItem.project_id == project_id)
        .where(QuoteItem.supplier_id.is_(None))
        .limit(1)
    )
    if unattributed is not None:
        out.project_warnings.append("unlinked_quote_items_in_project")

    if not supplier_ids:
        return out

    # Preload all the tables we touch, once.
    suppliers_by_id = {
        s.id: s for s in db.scalars(
            select(Supplier).where(Supplier.id.in_(supplier_ids))
        ).all()
    }
    boqs_by_id = {
        b.id: b for b in db.scalars(
            select(BoqItem).where(BoqItem.project_id == project_id)
        ).all()
    }
    quotes = list(db.scalars(
        select(QuoteItem).where(QuoteItem.project_id == project_id)
    ).all())
    quotes_by_id = {q.id: q for q in quotes}
    matches = list(db.scalars(
        select(ItemMatch).where(ItemMatch.project_id == project_id)
    ).all())
    checks = list(db.scalars(
        select(ComplianceCheck).where(ComplianceCheck.project_id == project_id)
    ).all())
    flags = list(db.scalars(
        select(AnomalyFlag).where(AnomalyFlag.project_id == project_id)
    ).all())

    # BOQ line -> which suppliers have a confirmed, authoritative match.
    confirmed_match_suppliers: dict[UUID, set[UUID]] = {}
    for m in matches:
        if m.status != MatchStatus.CONFIRMED.value:
            continue
        q = quotes_by_id.get(m.quote_item_id)
        if q is None or q.supplier_id is None:
            continue
        confirmed_match_suppliers.setdefault(m.boq_item_id, set()).add(q.supplier_id)

    # Index helpers.
    checks_by_match_attr: dict[tuple[UUID, str], ComplianceCheck] = {
        (c.item_match_id, c.attribute): c for c in checks
    }
    flags_by_quote: dict[UUID, AnomalyFlag] = {f.quote_item_id: f for f in flags}

    for sid in supplier_ids:
        supplier = suppliers_by_id.get(sid)
        if supplier is None:
            continue
        payload = _supplier_risk_payload(
            supplier=supplier,
            boqs=boqs_by_id,
            quotes=quotes,
            matches=matches,
            checks=checks,
            checks_by_match_attr=checks_by_match_attr,
            flags_by_quote=flags_by_quote,
            confirmed_match_suppliers=confirmed_match_suppliers,
        )
        out.suppliers.append(payload)

    out.suppliers.sort(key=lambda s: s.supplier_name.lower())
    return out


def _supplier_risk_payload(
    *,
    supplier: Supplier,
    boqs: dict[UUID, BoqItem],
    quotes: list[QuoteItem],
    matches: list[ItemMatch],
    checks: list[ComplianceCheck],
    checks_by_match_attr: dict[tuple[UUID, str], ComplianceCheck],
    flags_by_quote: dict[UUID, AnomalyFlag],
    confirmed_match_suppliers: dict[UUID, set[UUID]],
) -> SupplierRiskPayload:
    sid = supplier.id

    # Quote items + matches scoped to this supplier.
    supplier_quote_ids = {q.id for q in quotes if q.supplier_id == sid}
    supplier_matches = [
        m for m in matches if m.quote_item_id in supplier_quote_ids
    ]
    confirmed_matches = [
        m for m in supplier_matches if m.status == MatchStatus.CONFIRMED.value
    ]
    suggested_matches = [
        m for m in supplier_matches if m.status == MatchStatus.SUGGESTED.value
    ]

    # Compliance checks for this supplier's confirmed matches (authoritative)
    # and suggested matches (provisional).
    def _checks_for(m_list: list[ItemMatch]) -> list[ComplianceCheck]:
        ids = {m.id for m in m_list}
        return [c for c in checks if c.item_match_id in ids]

    authoritative = _checks_for(confirmed_matches)
    provisional = _checks_for(suggested_matches)

    risks: dict[str, list[dict[str, Any]]] = {
        "mandatory_non_compliance": [],
        "non_mandatory_non_compliance": [],
        "unknown_attributes": [],
        "open_anomalies": [],
        "data_gaps": [],
        "single_source_items": [],
    }

    # --- Compliance categories (authoritative) --------------------------------
    for c in authoritative:
        eff = c.effective_result
        entry = _ref_from_check(c)
        if c.mandatory and eff == "non_compliant":
            risks["mandatory_non_compliance"].append(entry)
        elif not c.mandatory and eff == "non_compliant":
            risks["non_mandatory_non_compliance"].append(entry)
        elif eff == "unknown":
            risks["unknown_attributes"].append(entry)

    # Provisional mandatory non_compliant / unknown — never fire the gate but
    # surface for reviewers so they can resolve them before approving.
    for c in provisional:
        eff = c.effective_result
        if c.mandatory and eff in ("non_compliant", "unknown"):
            entry = _ref_from_check(c)
            risks["mandatory_non_compliance"].append(entry)

    # --- Open anomalies -------------------------------------------------------
    for qid in supplier_quote_ids:
        f = flags_by_quote.get(qid)
        if f is None:
            continue
        if f.status == AnomalyStatus.REVIEWED_OK.value:
            continue
        risks["open_anomalies"].append({
            "anomaly_flag_id": str(f.id),
            "boq_item_id": str(f.boq_item_id),
            "quote_item_id": str(f.quote_item_id),
            "method": f.method,
            "score": str(f.score) if f.score is not None else None,
            "reason": f.reason,
            "status": f.status,
            "provisional": f.provisional,
            "peer_group_size": f.peer_group_size,
        })

    # --- Data gaps ------------------------------------------------------------
    supplier_quotes = [q for q in quotes if q.id in supplier_quote_ids]
    for q in supplier_quotes:
        warnings = q.warnings or []
        if warnings:
            risks["data_gaps"].append({
                "quote_item_id": str(q.id),
                "line_no": q.line_no,
                "warnings": list(warnings),
                "source_ref": q.source_ref,
            })
    for m in confirmed_matches:
        if m.unit_mismatch or m.quantity_mismatch:
            risks["data_gaps"].append({
                "item_match_id": str(m.id),
                "boq_item_id": str(m.boq_item_id),
                "quote_item_id": str(m.quote_item_id),
                "unit_mismatch": m.unit_mismatch,
                "quantity_mismatch": m.quantity_mismatch,
            })

    # --- Single-source items --------------------------------------------------
    for m in confirmed_matches:
        peers = confirmed_match_suppliers.get(m.boq_item_id, set())
        if peers == {sid}:
            boq = boqs.get(m.boq_item_id)
            risks["single_source_items"].append({
                "boq_item_id": str(m.boq_item_id),
                "item_match_id": str(m.id),
                "line_no": boq.line_no if boq else None,
                "item_code": boq.item_code if boq else None,
                "note": "only_confirmed_supplier_for_this_line",
            })

    # --- Eligibility (three-state) -------------------------------------------
    eligibility = _compute_eligibility(
        supplier_id=sid,
        boqs=boqs,
        confirmed_matches=confirmed_matches,
        suggested_matches=suggested_matches,
        checks_by_match_attr=checks_by_match_attr,
    )

    return SupplierRiskPayload(
        supplier_id=sid,
        supplier_name=supplier.name,
        eligibility=eligibility,
        risks=risks,
    )


def _compute_eligibility(
    *,
    supplier_id: UUID,
    boqs: dict[UUID, BoqItem],
    confirmed_matches: list[ItemMatch],
    suggested_matches: list[ItemMatch],
    checks_by_match_attr: dict[tuple[UUID, str], ComplianceCheck],
) -> dict[str, Any]:
    """Three-state gate. Mandatory attribute coverage must be authoritative."""
    gate_reasons: list[dict[str, Any]] = []
    pending_reasons: list[dict[str, Any]] = []

    # Fail-safe: if the project has zero mandatory attributes across every
    # BOQ line, there is no compliance evidence to verify. Returning
    # `eligible` here would let a supplier be approved on a supplier whose
    # mandatory-spec compliance has never been evaluated. Flip to pending
    # with a clear reason so the operator knows to seed attributes first.
    total_mandatory_attrs = sum(len(_boq_mandatory_attrs(b)) for b in boqs.values())
    if total_mandatory_attrs == 0:
        pending_reasons.append({
            "reason": "no_mandatory_attributes_seeded",
            "detail": (
                "The project has no mandatory attributes to verify. Run POST "
                "/projects/{id}/attributes/seed before approving any supplier."
            ),
        })
        return {
            "status": "pending",
            "gate_reasons": gate_reasons,
            "pending_reasons": pending_reasons,
        }

    confirmed_by_boq: dict[UUID, list[ItemMatch]] = {}
    for m in confirmed_matches:
        confirmed_by_boq.setdefault(m.boq_item_id, []).append(m)
    suggested_by_boq: dict[UUID, list[ItemMatch]] = {}
    for m in suggested_matches:
        suggested_by_boq.setdefault(m.boq_item_id, []).append(m)

    for boq_id, boq in boqs.items():
        mandatory_attrs = _boq_mandatory_attrs(boq)
        if not mandatory_attrs:
            continue
        confirmed_here = confirmed_by_boq.get(boq_id, [])
        if len(confirmed_here) > 1:
            # Two confirmed matches on one BOQ line make the per-attribute
            # read-off ambiguous — force a human to resolve before approval.
            pending_reasons.append({
                "boq_item_id": str(boq_id),
                "line_no": boq.line_no,
                "reason": "multiple_confirmed_matches_for_boq_line",
                "item_match_ids": [str(m.id) for m in confirmed_here],
            })
            continue
        confirmed_match = confirmed_here[0] if confirmed_here else None
        for attr in mandatory_attrs:
            if confirmed_match is not None:
                c = checks_by_match_attr.get((confirmed_match.id, attr))
                if c is None:
                    pending_reasons.append({
                        "boq_item_id": str(boq_id),
                        "line_no": boq.line_no,
                        "attribute": attr,
                        "reason": "no_compliance_check_row",
                    })
                    continue
                eff = c.effective_result
                if eff == "non_compliant":
                    gate_reasons.append(_ref_from_check(c))
                elif eff == "unknown":
                    pending_reasons.append({
                        "boq_item_id": str(boq_id),
                        "line_no": boq.line_no,
                        "attribute": attr,
                        "reason": "authoritative_unknown",
                        "compliance_check_id": str(c.id),
                    })
                # compliant => contributes nothing
                continue

            # No confirmed match covers this BOQ line for the supplier.
            suggested_here = suggested_by_boq.get(boq_id, [])
            if suggested_here:
                pending_reasons.append({
                    "boq_item_id": str(boq_id),
                    "line_no": boq.line_no,
                    "attribute": attr,
                    "reason": "provisional_only",
                    "match_ids": [str(m.id) for m in suggested_here],
                })
            else:
                pending_reasons.append({
                    "boq_item_id": str(boq_id),
                    "line_no": boq.line_no,
                    "attribute": attr,
                    "reason": "no_match_for_boq_line",
                })

    if gate_reasons:
        status = "ineligible"
    elif pending_reasons:
        status = "pending"
    else:
        status = "eligible"

    return {
        "status": status,
        "gate_reasons": gate_reasons,
        "pending_reasons": pending_reasons,
    }
