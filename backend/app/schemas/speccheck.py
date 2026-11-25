from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


SPECCHECK_DISCLAIMER = (
    "SpecCheck compares quoted attribute values against the BOQ's stated "
    "requirements. Three outcomes only: compliant, non_compliant, unknown. "
    "Missing evidence is never silently 'compliant'. Mandatory failures are "
    "persisted so DecisionTrace can enforce hard eligibility gates."
)


class SpecCheckInput(BaseModel):
    """Optional body for POST /projects/{id}/speccheck/run."""

    mode: str = Field(default="confirmed", pattern="^(confirmed|all)$")


class SpecCheckResult(BaseModel):
    project_id: UUID
    mode: str
    rows_created: int
    rows_updated: int
    rows_preserved_reviewed: int
    counts_by_result: dict[str, int]
    warnings: list[str]
    disclaimer: str = SPECCHECK_DISCLAIMER


class ComplianceCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    boq_item_id: UUID
    quote_item_id: UUID
    item_match_id: UUID
    attribute: str
    required_value: str
    quoted_value: str | None
    result: str
    # Reviewer override — the automated ``result`` is NEVER overwritten by an
    # override. When ``override_result`` is not null, ``effective_result`` wins.
    override_result: str | None = None
    override_reason: str | None = None
    effective_result: str
    reason: str
    mandatory: bool
    provisional: bool
    rule_applied: str | None
    required_source_ref: dict[str, Any] | None
    quoted_source_ref: dict[str, Any] | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class ComplianceCheckListResult(BaseModel):
    project_id: UUID
    checks: list[ComplianceCheckRead]
    disclaimer: str = SPECCHECK_DISCLAIMER
