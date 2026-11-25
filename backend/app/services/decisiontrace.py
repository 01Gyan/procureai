"""DecisionTrace scoring — weighted supplier rank for human decision support.

Five components, each Decimal in [0, 100] or None. Weighted total is None
whenever any component is None (no silent substitution). Only eligible
suppliers are scoreable; ineligible / pending suppliers return
``scoreable=False`` with all component values None.

Cost basis:
  * ``landed_cost``: every scoreable supplier's confirmed lines carry
    ``discount_pct``, ``tax_pct`` AND ``freight`` on every line.
  * ``partial_quoted_cost``: default when any scoreable supplier is
    missing those adjustments — comparison stays honest but is
    explicitly a quoted-price ranking, not a landed-cost ranking.
  * ``uncomputable``: suppliers disagree on currency, or no supplier can
    produce a cost total.

Risk score: 100 minus penalties for open anomalies, non-mandatory
non-compliance and data-gap counts. Coefficients are module constants
and reviewed in docs/ROADMAP.md (post real-data validation).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.services.risk import ProjectRiskPayload

# --- Module constants (grep-able for tests) -----------------------------------

WEIGHT_COST = Decimal("0.35")
WEIGHT_COMPLIANCE = Decimal("0.30")
WEIGHT_DELIVERY = Decimal("0.15")
WEIGHT_WARRANTY = Decimal("0.10")
WEIGHT_RISK = Decimal("0.10")

RISK_PENALTY_OPEN_ANOMALY = Decimal("25")
RISK_PENALTY_NON_MANDATORY_NC = Decimal("10")
RISK_PENALTY_DATA_GAP = Decimal("5")

MAX_SCORE = Decimal("100.00")
SCORE_QUANT = Decimal("0.01")


@dataclass
class ComponentValue:
    value: Decimal | None
    uncomputable_reason: str | None = None
    uncomputable_detail: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "uncomputable_reason": self.uncomputable_reason,
            "uncomputable_detail": self.uncomputable_detail,
        }


@dataclass
class SupplierScorePayload:
    supplier_id: UUID
    supplier_name: str
    eligibility: dict[str, Any]
    scoreable: bool
    cost: ComponentValue
    compliance: ComponentValue
    delivery: ComponentValue
    warranty: ComponentValue
    risk: ComponentValue
    weighted_score: Decimal | None
    incomputable_reasons: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "supplier_id": str(self.supplier_id),
            "supplier_name": self.supplier_name,
            "eligibility": self.eligibility,
            "scoreable": self.scoreable,
            "cost": self.cost.as_dict(),
            "compliance": self.compliance.as_dict(),
            "delivery": self.delivery.as_dict(),
            "warranty": self.warranty.as_dict(),
            "risk": self.risk.as_dict(),
            "weighted_score": self.weighted_score,
            "incomputable_reasons": self.incomputable_reasons,
        }


@dataclass
class ScoresPayload:
    cost_basis: str  # 'landed_cost' | 'partial_quoted_cost' | 'uncomputable'
    cost_basis_detail: dict[str, Any] | None
    suppliers: list[SupplierScorePayload]


def _quantize(v: Decimal) -> Decimal:
    return v.quantize(SCORE_QUANT, rounding=ROUND_HALF_UP)


def _line_quoted_subtotal(q: QuoteItem) -> Decimal | None:
    if q.unit_price is None or q.quantity is None:
        return None
    return Decimal(q.quantity) * Decimal(q.unit_price)


def _line_landed_total(q: QuoteItem) -> Decimal | None:
    sub = _line_quoted_subtotal(q)
    if sub is None:
        return None
    if q.discount_pct is None or q.tax_pct is None or q.freight is None:
        return None
    discount = Decimal(q.discount_pct) / Decimal(100)
    tax = Decimal(q.tax_pct) / Decimal(100)
    net = sub * (Decimal(1) - discount) * (Decimal(1) + tax) + Decimal(q.freight)
    return net


def compute_project_scores(
    db: Session, project_id: UUID, risks: ProjectRiskPayload,
) -> ScoresPayload:
    boq_items = list(db.scalars(
        select(BoqItem).where(BoqItem.project_id == project_id)
    ).all())
    all_boq_ids = {b.id for b in boq_items}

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
    suppliers_by_id = {
        s.id: s for s in db.scalars(select(Supplier)).all()
    }

    # Supplier -> list of confirmed matches (authoritative) in this project.
    confirmed_by_supplier: dict[UUID, list[ItemMatch]] = {}
    for m in matches:
        if m.status != MatchStatus.CONFIRMED.value:
            continue
        q = quotes_by_id.get(m.quote_item_id)
        if q is None or q.supplier_id is None:
            continue
        confirmed_by_supplier.setdefault(q.supplier_id, []).append(m)

    # ---- Cost basis negotiation -------------------------------------------
    # Across the whole scoreable set: require same currency; downgrade to
    # partial_quoted_cost if any scoreable supplier is missing adjustments;
    # uncomputable if no scoreable supplier produces a total.
    scoreable_supplier_ids = [
        s.supplier_id for s in risks.suppliers
        if s.eligibility["status"] == "eligible"
    ]

    cost_basis, cost_basis_detail, supplier_totals = _negotiate_cost_basis(
        scoreable_supplier_ids=scoreable_supplier_ids,
        confirmed_by_supplier=confirmed_by_supplier,
        quotes_by_id=quotes_by_id,
        all_boq_ids=all_boq_ids,
    )

    # Compliance scoring needs authoritative check rows per supplier.
    checks_by_match: dict[UUID, list[ComplianceCheck]] = {}
    for c in checks:
        checks_by_match.setdefault(c.item_match_id, []).append(c)

    scored: list[SupplierScorePayload] = []
    for risk_payload in risks.suppliers:
        sid = risk_payload.supplier_id
        supplier = suppliers_by_id.get(sid)
        if supplier is None:
            continue

        status = risk_payload.eligibility["status"]
        if status != "eligible":
            scored.append(_ineligible_payload(
                sid=sid,
                supplier_name=supplier.name,
                eligibility=risk_payload.eligibility,
                reason=f"supplier_{status}",
            ))
            continue

        confirmed = confirmed_by_supplier.get(sid, [])
        cost_cv = _cost_component(
            cost_basis=cost_basis,
            supplier_total=supplier_totals.get(sid),
            all_totals=supplier_totals,
        )
        compliance_cv = _compliance_component(
            confirmed_matches=confirmed, checks_by_match=checks_by_match,
        )
        delivery_cv = _delivery_component(
            sid=sid, scoreable_ids=scoreable_supplier_ids,
            confirmed_by_supplier=confirmed_by_supplier,
            quotes_by_id=quotes_by_id,
        )
        warranty_cv = _warranty_component(
            sid=sid, scoreable_ids=scoreable_supplier_ids,
            confirmed_by_supplier=confirmed_by_supplier,
            quotes_by_id=quotes_by_id,
        )
        risk_cv = _risk_component(risks=risk_payload.risks)

        weighted, reasons = _weighted_total(
            cost_cv, compliance_cv, delivery_cv, warranty_cv, risk_cv,
        )

        scored.append(SupplierScorePayload(
            supplier_id=sid,
            supplier_name=supplier.name,
            eligibility=risk_payload.eligibility,
            scoreable=True,
            cost=cost_cv,
            compliance=compliance_cv,
            delivery=delivery_cv,
            warranty=warranty_cv,
            risk=risk_cv,
            weighted_score=weighted,
            incomputable_reasons=reasons,
        ))

    scored.sort(key=lambda s: s.supplier_name.lower())
    return ScoresPayload(
        cost_basis=cost_basis,
        cost_basis_detail=cost_basis_detail,
        suppliers=scored,
    )


def _ineligible_payload(
    *, sid: UUID, supplier_name: str, eligibility: dict[str, Any], reason: str,
) -> SupplierScorePayload:
    empty = ComponentValue(value=None, uncomputable_reason=reason)
    return SupplierScorePayload(
        supplier_id=sid,
        supplier_name=supplier_name,
        eligibility=eligibility,
        scoreable=False,
        cost=empty,
        compliance=empty,
        delivery=empty,
        warranty=empty,
        risk=empty,
        weighted_score=None,
        incomputable_reasons=[reason],
    )


# --- Component calculators ----------------------------------------------------


def _negotiate_cost_basis(
    *,
    scoreable_supplier_ids: list[UUID],
    confirmed_by_supplier: dict[UUID, list[ItemMatch]],
    quotes_by_id: dict[UUID, QuoteItem],
    all_boq_ids: set[UUID],
) -> tuple[str, dict[str, Any] | None, dict[UUID, Decimal | None]]:
    """Return (cost_basis, detail, per-supplier totals).

    Totals are None when the supplier is uncomputable at the chosen basis;
    detail carries the per-supplier uncomputable reasons.
    """
    totals: dict[UUID, Decimal | None] = {}
    per_supplier_detail: dict[str, dict[str, Any]] = {}

    if not scoreable_supplier_ids:
        return "uncomputable", {"reason": "no_eligible_suppliers"}, totals

    # Pass 1 — decide if landed basis is reachable for all scoreable suppliers.
    all_landed = True
    currencies: set[str] = set()

    for sid in scoreable_supplier_ids:
        confirmed = confirmed_by_supplier.get(sid, [])
        coverage_ok, cov_detail, cov_currency = _supplier_coverage(
            confirmed=confirmed, quotes_by_id=quotes_by_id,
            all_boq_ids=all_boq_ids,
        )
        if not coverage_ok:
            all_landed = False
            per_supplier_detail[str(sid)] = cov_detail
            totals[sid] = None
            continue
        if cov_currency is not None:
            currencies.add(cov_currency)

        # Check landed-cost completeness.
        landed_total = Decimal(0)
        landed_possible = True
        for m in confirmed:
            q = quotes_by_id.get(m.quote_item_id)
            if q is None:
                landed_possible = False
                break
            lt = _line_landed_total(q)
            if lt is None:
                landed_possible = False
                break
            landed_total += lt
        if not landed_possible:
            all_landed = False

    if len(currencies) > 1:
        return (
            "uncomputable",
            {"reason": "cross_supplier_currency_mismatch", "currencies": sorted(currencies)},
            {sid: None for sid in scoreable_supplier_ids},
        )

    basis = "landed_cost" if all_landed else "partial_quoted_cost"

    # Pass 2 — compute totals at the chosen basis.
    for sid in scoreable_supplier_ids:
        confirmed = confirmed_by_supplier.get(sid, [])
        coverage_ok, cov_detail, _ = _supplier_coverage(
            confirmed=confirmed, quotes_by_id=quotes_by_id,
            all_boq_ids=all_boq_ids,
        )
        if not coverage_ok:
            totals[sid] = None
            per_supplier_detail[str(sid)] = cov_detail
            continue

        total = Decimal(0)
        failed = False
        for m in confirmed:
            q = quotes_by_id.get(m.quote_item_id)
            if q is None:
                failed = True
                break
            line = (
                _line_landed_total(q) if basis == "landed_cost"
                else _line_quoted_subtotal(q)
            )
            if line is None:
                failed = True
                per_supplier_detail[str(sid)] = {
                    "reason": "missing_line_components",
                    "quote_item_id": str(q.id),
                    "basis": basis,
                }
                break
            total += line
        totals[sid] = None if failed else total

    detail = {"per_supplier": per_supplier_detail} if per_supplier_detail else None
    if all(t is None for t in totals.values()):
        return "uncomputable", {"reason": "no_supplier_has_computable_total"}, totals
    return basis, detail, totals


def _supplier_coverage(
    *,
    confirmed: list[ItemMatch],
    quotes_by_id: dict[UUID, QuoteItem],
    all_boq_ids: set[UUID],
) -> tuple[bool, dict[str, Any], str | None]:
    """Does this supplier cover every BOQ line with a confirmed, clean match?"""
    covered: set[UUID] = set()
    currencies: set[str] = set()
    for m in confirmed:
        q = quotes_by_id.get(m.quote_item_id)
        if q is None:
            continue
        if m.unit_mismatch or m.quantity_mismatch:
            return (
                False,
                {
                    "reason": "unit_or_quantity_mismatch",
                    "item_match_id": str(m.id),
                },
                None,
            )
        if q.currency is not None:
            currencies.add(q.currency)
        covered.add(m.boq_item_id)

    missing = all_boq_ids - covered
    if missing:
        return (
            False,
            {
                "reason": "incomplete_coverage",
                "missing_boq_item_ids": [str(x) for x in sorted(missing, key=str)],
            },
            None,
        )
    if len(currencies) > 1:
        return (
            False,
            {
                "reason": "intra_supplier_currency_mixed",
                "currencies": sorted(currencies),
            },
            None,
        )
    currency = next(iter(currencies), None)
    return True, {}, currency


def _cost_component(
    *,
    cost_basis: str,
    supplier_total: Decimal | None,
    all_totals: dict[UUID, Decimal | None],
) -> ComponentValue:
    if cost_basis == "uncomputable":
        return ComponentValue(None, "cost_basis_uncomputable")
    if supplier_total is None:
        return ComponentValue(None, "supplier_cost_uncomputable")
    computable_totals = [t for t in all_totals.values() if t is not None]
    if not computable_totals:
        return ComponentValue(None, "no_computable_totals")
    min_total = min(computable_totals)
    if supplier_total <= 0 or min_total <= 0:
        return ComponentValue(None, "non_positive_total")
    raw = (Decimal(100) * min_total) / supplier_total
    if raw > MAX_SCORE:
        raw = MAX_SCORE
    return ComponentValue(_quantize(raw))


def _compliance_component(
    *,
    confirmed_matches: list[ItemMatch],
    checks_by_match: dict[UUID, list[ComplianceCheck]],
) -> ComponentValue:
    compliant = 0
    non_compliant = 0
    unknown = 0
    for m in confirmed_matches:
        for c in checks_by_match.get(m.id, []):
            if c.provisional:
                continue
            eff = c.effective_result
            if eff == "compliant":
                compliant += 1
            elif eff == "non_compliant":
                non_compliant += 1
            elif eff == "unknown":
                unknown += 1
    total = compliant + non_compliant + unknown
    if total == 0:
        return ComponentValue(None, "no_authoritative_checks")
    # Unknown stays in the denominator so opaque suppliers cannot inflate.
    raw = (Decimal(100) * Decimal(compliant)) / Decimal(total)
    return ComponentValue(_quantize(raw))


def _delivery_component(
    *,
    sid: UUID,
    scoreable_ids: list[UUID],
    confirmed_by_supplier: dict[UUID, list[ItemMatch]],
    quotes_by_id: dict[UUID, QuoteItem],
) -> ComponentValue:
    # Max lead time wins (slowest line binds the delivery).
    def _max_lead(sid_: UUID) -> int | None:
        confirmed = confirmed_by_supplier.get(sid_, [])
        if not confirmed:
            return None
        values: list[int] = []
        for m in confirmed:
            q = quotes_by_id.get(m.quote_item_id)
            if q is None or q.lead_time_weeks is None:
                return None
            values.append(int(q.lead_time_weeks))
        return max(values) if values else None

    supplier_lead = _max_lead(sid)
    if supplier_lead is None:
        return ComponentValue(None, "missing_lead_time")

    all_leads: list[int] = []
    for s in scoreable_ids:
        v = _max_lead(s)
        if v is None:
            continue
        all_leads.append(v)
    if not all_leads:
        return ComponentValue(None, "no_scoreable_lead_times")
    shortest = min(all_leads)
    if supplier_lead <= 0 or shortest <= 0:
        return ComponentValue(None, "non_positive_lead_time")
    raw = (Decimal(100) * Decimal(shortest)) / Decimal(supplier_lead)
    if raw > MAX_SCORE:
        raw = MAX_SCORE
    return ComponentValue(_quantize(raw))


def _warranty_component(
    *,
    sid: UUID,
    scoreable_ids: list[UUID],
    confirmed_by_supplier: dict[UUID, list[ItemMatch]],
    quotes_by_id: dict[UUID, QuoteItem],
) -> ComponentValue:
    # Min warranty wins (weakest line binds the guarantee).
    def _min_warranty(sid_: UUID) -> int | None:
        confirmed = confirmed_by_supplier.get(sid_, [])
        if not confirmed:
            return None
        values: list[int] = []
        for m in confirmed:
            q = quotes_by_id.get(m.quote_item_id)
            if q is None or q.warranty_months is None:
                return None
            values.append(int(q.warranty_months))
        return min(values) if values else None

    supplier_warranty = _min_warranty(sid)
    if supplier_warranty is None:
        return ComponentValue(None, "missing_warranty")

    peer_values: list[int] = []
    for s in scoreable_ids:
        v = _min_warranty(s)
        if v is None:
            continue
        peer_values.append(v)
    if not peer_values:
        return ComponentValue(None, "no_scoreable_warranties")
    longest = max(peer_values)
    if supplier_warranty <= 0 or longest <= 0:
        return ComponentValue(None, "non_positive_warranty")
    raw = (Decimal(100) * Decimal(supplier_warranty)) / Decimal(longest)
    if raw > MAX_SCORE:
        raw = MAX_SCORE
    return ComponentValue(_quantize(raw))


def _risk_component(
    *,
    risks: dict[str, list[dict[str, Any]]],
) -> ComponentValue:
    open_anomalies = sum(
        1 for f_payload in risks.get("open_anomalies", [])
        if not f_payload.get("provisional")
    )
    non_mandatory_nc = len(risks.get("non_mandatory_non_compliance", []))
    data_gaps = len(risks.get("data_gaps", []))
    penalty = (
        RISK_PENALTY_OPEN_ANOMALY * Decimal(open_anomalies)
        + RISK_PENALTY_NON_MANDATORY_NC * Decimal(non_mandatory_nc)
        + RISK_PENALTY_DATA_GAP * Decimal(data_gaps)
    )
    raw = MAX_SCORE - penalty
    if raw < 0:
        raw = Decimal(0)
    return ComponentValue(_quantize(raw))


def _weighted_total(
    cost: ComponentValue,
    compliance: ComponentValue,
    delivery: ComponentValue,
    warranty: ComponentValue,
    risk: ComponentValue,
) -> tuple[Decimal | None, list[str]]:
    reasons: list[str] = []
    for name, cv in (
        ("cost", cost), ("compliance", compliance), ("delivery", delivery),
        ("warranty", warranty), ("risk", risk),
    ):
        if cv.value is None:
            reasons.append(f"missing:{name}")
    if reasons:
        return None, reasons
    weighted = (
        WEIGHT_COST * cost.value
        + WEIGHT_COMPLIANCE * compliance.value
        + WEIGHT_DELIVERY * delivery.value
        + WEIGHT_WARRANTY * warranty.value
        + WEIGHT_RISK * risk.value
    )
    if weighted > MAX_SCORE:
        weighted = MAX_SCORE
    return _quantize(weighted), []
