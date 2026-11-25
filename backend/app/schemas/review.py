from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


RISKGRAPH_DISCLAIMER = (
    "RiskGraph aggregates evidence from SpecCheck, anomaly scanning, matching "
    "and parse warnings. Every entry carries source refs so a reviewer can "
    "trace the finding back to the originating document. Provisional entries "
    "(derived from suggested-only matches) never fire the eligibility gate."
)

DECISION_TRACE_DISCLAIMER = (
    "DecisionTrace is a decision-support rank, not an automatic award. "
    "Ineligible or pending suppliers are never scoreable. Missing components "
    "yield an uncomputable weighted score — the system never silently "
    "substitutes zeros."
)

REVIEW_IDENTITY_WARNING = (
    "The 'reviewer' field in the request body is a client-supplied label and "
    "is ignored on write — the persisted reviewer is the signed-in account's "
    "username. identity_verified=True proves a valid signed session, not that "
    "a specific individual approved; accounts may be shared credentials."
)

# Legacy shortcut constant. Retained because both review and compliance-override
# response schemas default identity_verified to this value when no session is
# present (the pre-auth code path) and tests pin the shared-constant identity.
# Authenticated write handlers stamp identity_verified=True directly on the
# row and response, independently of this default.
IDENTITY_VERIFIED: bool = False


EligibilityStatus = Literal["eligible", "ineligible", "pending"]
ReviewDecisionLiteral = Literal["approved", "rejected", "needs_more_info"]
ComplianceResultLiteral = Literal["compliant", "non_compliant", "unknown"]


# ---------------- RiskGraph ---------------------------------------------------


class EligibilityInfo(BaseModel):
    status: EligibilityStatus
    gate_reasons: list[dict[str, Any]]
    pending_reasons: list[dict[str, Any]]


class SupplierRisks(BaseModel):
    supplier_id: UUID
    supplier_name: str
    eligibility: EligibilityInfo
    risks: dict[str, list[dict[str, Any]]]


class RiskGraphResponse(BaseModel):
    project_id: UUID
    suppliers: list[SupplierRisks]
    project_warnings: list[str]
    disclaimer: str = RISKGRAPH_DISCLAIMER


# ---------------- DecisionTrace scores ---------------------------------------


class ScoreComponent(BaseModel):
    value: Decimal | None
    uncomputable_reason: str | None = None
    uncomputable_detail: dict[str, Any] | None = None


class SupplierScore(BaseModel):
    supplier_id: UUID
    supplier_name: str
    eligibility: EligibilityInfo
    scoreable: bool
    cost: ScoreComponent
    compliance: ScoreComponent
    delivery: ScoreComponent
    warranty: ScoreComponent
    risk: ScoreComponent
    weighted_score: Decimal | None
    incomputable_reasons: list[str]


class ScoresResponse(BaseModel):
    project_id: UUID
    cost_basis: Literal["landed_cost", "partial_quoted_cost", "uncomputable"]
    cost_basis_detail: dict[str, Any] | None = None
    suppliers: list[SupplierScore]
    weights: dict[str, Decimal]
    disclaimer: str = DECISION_TRACE_DISCLAIMER


# ---------------- Review ------------------------------------------------------


class ReviewCreate(BaseModel):
    decision: ReviewDecisionLiteral
    reviewer: str = Field(..., min_length=1, max_length=200)
    rationale: str = Field(..., min_length=1, max_length=10_000)
    notes: str | None = Field(None, max_length=10_000)


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    supplier_id: UUID
    decision: str
    reviewer: str
    rationale: str
    notes: str | None
    identity_verified: bool
    eligibility_snapshot: dict[str, Any]
    score_snapshot: dict[str, Any]
    risks_snapshot: dict[str, Any]
    superseded_snapshots: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class ReviewCreateResponse(BaseModel):
    review: ReviewRead
    supersedes_previous_decision: bool
    identity_warning: str = REVIEW_IDENTITY_WARNING


class ReviewListResponse(BaseModel):
    project_id: UUID
    reviews: list[ReviewRead]
    identity_warning: str = REVIEW_IDENTITY_WARNING


# ---------------- Compliance override -----------------------------------------


class ComplianceOverrideCreate(BaseModel):
    # Clear an override by sending null.
    override_result: ComplianceResultLiteral | None
    reviewer: str = Field(..., min_length=1, max_length=200)
    override_reason: str | None = Field(None, max_length=10_000)
    notes: str | None = Field(None, max_length=10_000)


class ComplianceOverrideResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    attribute: str
    result: str
    override_result: str | None
    effective_result: str
    override_reason: str | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    notes: str | None
    identity_verified: bool = False
    identity_warning: str = REVIEW_IDENTITY_WARNING
