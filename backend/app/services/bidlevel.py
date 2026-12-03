"""BidLevel pivot service.

Shapes existing project data into a BOQ-line × supplier matrix. Every cell
is self-describing: it says whether a comparable cost can be computed, what
basis was used, which per-line adjustments are missing, and why it should
NOT be ranked when it's uncomparable. Scoring + eligibility + matching
logic live elsewhere and are read, never modified.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.schemas.bidlevel import (
    BIDLEVEL_DISCLAIMER,
    BidLevelCell,
    BidLevelLineRow,
    BidLevelResponse,
    SupplierColumn,
)
# Reuse the already-tested commercial helpers. Keeping them private in
# decisiontrace is intentional — BidLevel imports them, never reimplements.
from app.services.decisiontrace import _line_landed_total, _line_quoted_subtotal
from app.services.risk import compute_project_risks


def _missing_landed_fields(q: QuoteItem) -> list[str]:
    missing: list[str] = []
    if q.discount_pct is None:
        missing.append("discount_pct")
    if q.tax_pct is None:
        missing.append("tax_pct")
    if q.freight is None:
        missing.append("freight")
    return missing


def _build_cell(m: ItemMatch, q: QuoteItem) -> BidLevelCell:
    uncomparable: list[str] = []
    if m.status == MatchStatus.SUGGESTED.value:
        uncomparable.append("suggested_only")
    if m.unit_mismatch:
        uncomparable.append("unit_mismatch")
    if m.quantity_mismatch:
        uncomparable.append("quantity_mismatch")
    missing = _missing_landed_fields(q)

    if uncomparable:
        cost_basis = "uncomputable"
        subtotal = None
        landed = None
    else:
        subtotal = _line_quoted_subtotal(q)
        landed = _line_landed_total(q)
        if landed is not None:
            cost_basis = "landed"
        elif subtotal is not None:
            cost_basis = "quoted"
        else:
            cost_basis = "uncomputable"

    return BidLevelCell(
        quote_item_id=q.id,
        item_match_id=m.id,
        match_status=m.status,
        unit_price=q.unit_price,
        currency=q.currency,
        quoted_quantity=q.quantity,
        quoted_unit=q.unit,
        line_quoted_subtotal=subtotal,
        line_landed_total=landed,
        cost_basis=cost_basis,
        missing_landed_fields=missing if cost_basis != "landed" else [],
        uncomparable_reasons=uncomparable,
        unit_mismatch=m.unit_mismatch,
        quantity_mismatch=m.quantity_mismatch,
        lead_time_weeks=q.lead_time_weeks,
        warranty_months=q.warranty_months,
        exclusions=q.exclusions,
        source_ref=q.source_ref,
    )


def compute_bidlevel(db: Session, project_id: UUID) -> BidLevelResponse:
    boqs = list(db.scalars(
        select(BoqItem)
        .where(BoqItem.project_id == project_id)
        .order_by(BoqItem.line_no)
    ).all())
    quotes_by_id = {
        q.id: q for q in db.scalars(
            select(QuoteItem).where(QuoteItem.project_id == project_id)
        ).all()
    }
    matches = list(db.scalars(
        select(ItemMatch).where(ItemMatch.project_id == project_id)
    ).all())

    risks = compute_project_risks(db, project_id)
    eligibility_by_sid = {
        s.supplier_id: s.eligibility["status"] for s in risks.suppliers
    }
    sup_name_by_id: dict[UUID, str] = {
        s.supplier_id: s.supplier_name for s in risks.suppliers
    }
    # If risks reports no suppliers (empty project) fall back to any supplier
    # referenced by a quote so the matrix still renders honestly.
    if not sup_name_by_id:
        sid_set = {
            q.supplier_id for q in quotes_by_id.values() if q.supplier_id is not None
        }
        if sid_set:
            rows = db.scalars(select(Supplier).where(Supplier.id.in_(sid_set))).all()
            sup_name_by_id = {s.id: s.name for s in rows}

    supplier_ids = [
        sid for sid, _name in sorted(
            sup_name_by_id.items(), key=lambda kv: kv[1].lower()
        )
    ]

    # Build per-(boq, supplier) cell. A supplier's single quotation usually
    # has multiple quote lines, so several suggested matches can share a
    # (boq, supplier) key; we must pick the right one deterministically.
    # Precedence, strongest first:
    #   1. confirmed over suggested (a human decision beats a score)
    #   2. higher similarity_score among same-status candidates
    #   3. earlier created_at (the first suggestion for this pair)
    #   4. ItemMatch.id as a stable final tie-breaker
    # Rejected matches never reach the cell builder.
    # NOTE: suggested-only cells are still flagged uncomparable (reasons +
    # cost_basis='uncomputable') inside _build_cell, so no commercial total
    # is ever computed from a suggested row.
    pickable = {MatchStatus.CONFIRMED.value, MatchStatus.SUGGESTED.value}

    def _match_priority(m: ItemMatch) -> tuple[int, Decimal, Any, str]:
        status_rank = 0 if m.status == MatchStatus.CONFIRMED.value else 1
        # Negate so the highest score sorts first on ascending sort().
        score = -Decimal(m.similarity_score or 0)
        return (status_rank, score, m.created_at, str(m.id))

    matches_sorted = sorted(
        (m for m in matches if m.status in pickable), key=_match_priority,
    )
    cells_by_boq: dict[UUID, dict[UUID, BidLevelCell]] = {}
    for m in matches_sorted:
        q = quotes_by_id.get(m.quote_item_id)
        if q is None or q.supplier_id is None:
            continue
        if cells_by_boq.get(m.boq_item_id, {}).get(q.supplier_id) is not None:
            # A higher-priority match already placed the cell for this pair.
            continue
        cells_by_boq.setdefault(m.boq_item_id, {})[q.supplier_id] = _build_cell(m, q)

    lines: list[BidLevelLineRow] = []
    for boq in boqs:
        per_sup = cells_by_boq.get(boq.id, {})
        row_cells: list[BidLevelCell | None] = [per_sup.get(sid) for sid in supplier_ids]

        # Cross-currency check across the confirmed cells on this line.
        confirmed_currencies = {
            c.currency for c in row_cells
            if c is not None
            and c.match_status == MatchStatus.CONFIRMED.value
            and c.currency is not None
        }
        warnings: list[str] = []
        if len(confirmed_currencies) > 1:
            warnings.append(
                "cross_currency_in_line:" + ",".join(sorted(confirmed_currencies))
            )
            for c in row_cells:
                if c is None or c.match_status != MatchStatus.CONFIRMED.value:
                    continue
                if "currency_mismatch_with_line_group" not in c.uncomparable_reasons:
                    c.uncomparable_reasons.append("currency_mismatch_with_line_group")
                c.cost_basis = "uncomputable"
                c.line_quoted_subtotal = None
                c.line_landed_total = None

        if not any(
            c is not None and c.match_status == MatchStatus.CONFIRMED.value
            for c in row_cells
        ):
            warnings.append("no_confirmed_match_for_line")

        lines.append(BidLevelLineRow(
            boq_item_id=boq.id,
            line_no=boq.line_no,
            item_code=boq.item_code,
            description=boq.description,
            required_quantity=boq.quantity,
            required_unit=boq.unit,
            cells=row_cells,
            warnings=warnings,
        ))

    supplier_cols: list[SupplierColumn] = []
    for idx, sid in enumerate(supplier_ids):
        confirmed_cells = [
            row.cells[idx] for row in lines
            if row.cells[idx] is not None
            and row.cells[idx].match_status == MatchStatus.CONFIRMED.value
        ]
        if not confirmed_cells:
            summary = "uncomputable"
        elif any(c.cost_basis == "uncomputable" for c in confirmed_cells):
            summary = "uncomputable"
        elif all(c.cost_basis == "landed" for c in confirmed_cells):
            summary = "landed"
        elif all(c.cost_basis == "quoted" for c in confirmed_cells):
            summary = "quoted"
        else:
            summary = "mixed"
        supplier_cols.append(SupplierColumn(
            supplier_id=sid,
            supplier_name=sup_name_by_id[sid],
            eligibility=eligibility_by_sid.get(sid, "pending"),
            cost_basis_summary=summary,
        ))

    return BidLevelResponse(
        project_id=project_id,
        suppliers=supplier_cols,
        lines=lines,
        warnings=[],
        disclaimer=BIDLEVEL_DISCLAIMER,
    )
