"""B04 — BOQ validation report response schema (composed on read)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel


class FindingOut(BaseModel):
    code: str
    severity: str  # "blocking" | "warning"
    message: str
    field: str | None = None
    detail: Any = None


class ItemValidationOut(BaseModel):
    boq_item_id: UUID
    line_no: int
    item_code: str | None
    description: str | None
    status: str          # "ok" | "review"
    confidence: str      # "high" | "medium" | "low" (rule-derived, not a number)
    auto_accept: bool
    has_source_evidence: bool
    source_page: int | None
    source_line: int | None
    findings: list[FindingOut]


class BoqValidationResponse(BaseModel):
    project_id: UUID
    total_items: int
    auto_accepted: int
    needs_review: int
    items: list[ItemValidationOut]
    project_findings: list[FindingOut]
    disclaimer: str
