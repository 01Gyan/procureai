"""Read-only item schemas for project-scoped listings.

Separate from ``parsing.py`` (which models the write outcome of
``POST /documents/{id}/parse-items``). These are the shapes the frontend
needs to render BOQ and quotation rows alongside the matching UI.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class BoqItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    source_document_id: UUID
    line_no: int
    item_code: str | None
    description: str | None
    specification: str | None
    quantity: Decimal | None
    unit: str | None
    source_ref: dict[str, Any] | None
    warnings: list[str] | None
    created_at: datetime
    updated_at: datetime


class QuoteItemRead(BaseModel):
    """Supplier name is joined in at the endpoint; missing supplier → None."""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    source_document_id: UUID
    supplier_id: UUID | None
    supplier_name: str | None = None
    line_no: int
    quotation_ref: str | None
    description: str | None
    specification: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    currency: str | None
    line_total: Decimal | None
    discount_pct: Decimal | None
    tax_pct: Decimal | None
    freight: Decimal | None
    lead_time_weeks: int | None
    warranty_months: int | None
    exclusions: str | None
    source_ref: dict[str, Any] | None
    warnings: list[str] | None
    created_at: datetime
    updated_at: datetime
