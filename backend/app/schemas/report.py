"""Procurement Report (§13) response schema.

The report is a *composition* of the existing, authoritative evaluation
payloads — it embeds them verbatim rather than recomputing anything, so every
supplier total, score, ranking and comparison reconciles with the source
record by construction. No new scoring formula lives here; ranking is a
presentation ordering over DecisionTrace's own ``weighted_score`` values.

Honesty invariants carried from the embedded payloads:
  * eligibility (mandatory disqualification) stays separate from the weighted
    score — an ineligible supplier is never ``scoreable`` and never ranked;
  * missing components yield an uncomputable score, never a silent zero;
  * currency / pricing-basis restrictions come straight from BidLevel;
  * sections that depend on migration 0013 (schedule, delivery, lead-time
    history) are reported as explicitly unavailable, never faked.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.anomaly import AnomalyFlagListResult
from app.schemas.bidlevel import BidLevelResponse
from app.schemas.items import BoqItemRead
from app.schemas.matching import MatchListResult
from app.schemas.project import ProjectRead
from app.schemas.review import (
    DECISION_TRACE_DISCLAIMER,
    ReviewListResponse,
    RiskGraphResponse,
    ScoresResponse,
)
from app.schemas.speccheck import ComplianceCheckListResult
from app.schemas.supplier import SupplierRead

REPORT_DISCLAIMER = (
    "This procurement report is generated from persisted evaluation data at "
    "the time shown. It is decision-support, not an award: automated findings "
    "and rankings are distinct from human review decisions, and no supplier is "
    "selected automatically. Sections marked unavailable are not yet supported "
    "in this deployment and are never substituted with assumed or zero values."
)


class ReportMeta(BaseModel):
    project_id: UUID
    project_name: str
    generated_at: datetime
    # Deterministic fingerprint of the embedded evaluation payloads (excludes
    # generated_at): unchanged evaluation data yields an identical value, so
    # two reports over the same data are byte-identical apart from the clock.
    source_version: str
    disclaimer: str = REPORT_DISCLAIMER


class ReportOverview(BaseModel):
    """§1 counts — all read from the same rows the sections render."""
    status: str
    boq_item_count: int
    supplier_count: int
    document_count: int
    match_count: int
    compliance_check_count: int
    open_anomaly_count: int
    review_count: int


class SectionAvailability(BaseModel):
    """A section whose data source is not available in this deployment."""
    available: bool
    reason: str | None = None
    detail: str | None = None


class ReportRanking(BaseModel):
    """§9 ranking — a presentation ordering over DecisionTrace weighted_score.

    ``rank`` is populated only for scoreable suppliers with a computable
    weighted score; ineligible, pending or uncomputable suppliers carry a
    null rank and the reason, so the ordering never hides a disqualification.
    """
    supplier_id: UUID
    supplier_name: str
    eligibility_status: str
    scoreable: bool
    weighted_score: Decimal | None
    rank: int | None
    not_ranked_reason: str | None = None


class ReportUnresolved(BaseModel):
    """§12 outstanding items — honest counts from the embedded payloads."""
    non_compliant_checks: int
    unknown_checks: int
    open_anomaly_flags: int
    suppliers_pending_eligibility: int
    suppliers_with_uncomputable_score: int
    suppliers_without_human_review: int


class ReportFinalSummary(BaseModel):
    """§14 — states the position without presenting it as a decision."""
    cost_basis: str
    suppliers_total: int
    suppliers_eligible: int
    suppliers_scoreable: int
    suppliers_ranked: int
    top_ranked_supplier_id: UUID | None = None
    top_ranked_supplier_name: str | None = None
    human_approvals_recorded: int
    note: str = DECISION_TRACE_DISCLAIMER


class ProcurementReportResponse(BaseModel):
    meta: ReportMeta
    overview: ReportOverview
    requirements: list[BoqItemRead]          # §2
    suppliers: list[SupplierRead]            # §3
    matches: MatchListResult                 # §4 technical
    bidlevel: BidLevelResponse               # §5 commercial
    compliance: ComplianceCheckListResult    # §6 compliance + technical attrs
    schedule: SectionAvailability            # §7 delivery/schedule (0013)
    risk: RiskGraphResponse                  # §8 supplier risk
    anomalies: AnomalyFlagListResult         # §8 price anomalies
    scores: ScoresResponse                   # §9 + §11 methodology (weights)
    ranking: list[ReportRanking]             # §9 ranking over scores
    reviews: ReviewListResponse              # §13 human review status
    unresolved: ReportUnresolved             # §12
    final_summary: ReportFinalSummary        # §14
