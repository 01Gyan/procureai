"""BidLevel — read-only commercial comparison matrix.

Pivots existing ``QuoteItem`` / ``ItemMatch`` data into a BOQ-line × supplier
matrix. Reuses DecisionTrace's per-line commercial helpers (quoted subtotal,
landed total) — never reimplements them, never changes scoring. Does not
rank: uncomparable cells (unit mismatch, quantity mismatch, mixed currency,
suggested-only) are surfaced honestly, not folded into a score.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

BIDLEVEL_DISCLAIMER = (
    "BidLevel is a commercial comparison only. It does not imply technical "
    "compliance or supplier eligibility. Uncomparable cells (unit or "
    "quantity mismatch, mixed currency, unconfirmed match) are never "
    "ranked; unquoted cells are left blank, not zero."
)

CellCostBasis = Literal["landed", "quoted", "uncomputable"]
SupplierCostBasisSummary = Literal["landed", "quoted", "mixed", "uncomputable"]


class BidLevelCell(BaseModel):
    quote_item_id: UUID
    item_match_id: UUID
    match_status: str
    unit_price: Decimal | None
    currency: str | None
    quoted_quantity: Decimal | None
    quoted_unit: str | None
    line_quoted_subtotal: Decimal | None
    line_landed_total: Decimal | None
    cost_basis: CellCostBasis
    missing_landed_fields: list[str]
    uncomparable_reasons: list[str]
    unit_mismatch: bool
    quantity_mismatch: bool
    lead_time_weeks: int | None
    warranty_months: int | None
    exclusions: str | None
    source_ref: dict[str, Any] | None


class SupplierColumn(BaseModel):
    supplier_id: UUID
    supplier_name: str
    # Eligibility passes through from compute_project_risks unchanged — a
    # column header tag, never a commercial halo or filter.
    eligibility: Literal["eligible", "ineligible", "pending"]
    cost_basis_summary: SupplierCostBasisSummary


class BidLevelLineRow(BaseModel):
    boq_item_id: UUID
    line_no: int
    item_code: str | None
    description: str | None
    required_quantity: Decimal | None
    required_unit: str | None
    cells: list[BidLevelCell | None]  # aligned with the suppliers array; null = not quoted
    warnings: list[str]


class BidLevelResponse(BaseModel):
    project_id: UUID
    suppliers: list[SupplierColumn]
    lines: list[BidLevelLineRow]
    warnings: list[str]
    disclaimer: str = BIDLEVEL_DISCLAIMER
