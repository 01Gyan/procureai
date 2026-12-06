"""Shared specialist contract for the T20–T29 specialists.

Every specialist returns the EXISTING ``Envelope`` v1.0 — no second
contract. Fields the issue asked for map onto it as follows:

=====================  =====================================================
Requested field        Where it lives
=====================  =====================================================
schema_version         ``envelope_version`` ("1.0")
agent / version        ``specialist`` / ``specialist_version``
task_id                ``run_id`` (== ``agent_run.id`` when traced)
correlation id         ``payload.correlation_id``
organization context   ``payload.organization_id``
execution status       ``status`` (ok / partial / failed)
structured result      ``payload``
confidence             ``confidence`` + ``confidence_note``
evidence               ``evidence[]`` (``source_ref`` uses EVIDENCE_KEYS)
assumptions            ``payload.assumptions``
limitations            ``payload.limitations``
human review + reason  ``human_escalation_required`` + ``payload.human_review_reasons``
timestamps             ``provenance.created_at`` + ``model_info.latency_ms``
handoffs               ``payload.handoffs``
=====================  =====================================================

Adding these as payload fields (instead of new top-level Envelope keys)
keeps every existing MCP contract test and client byte-compatible.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Callable
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.project import Project
from app.schemas.envelope import (
    Envelope,
    EnvelopeStatus,
    ErrorCode,
    ErrorDetail,
    EvidenceRef,
    ModelInfo,
    Provenance,
    UnknownField,
    now_utc,
)

# Standard keys a specialist may put in ``EvidenceRef.source_ref``. Any
# subset is allowed; ``verification`` is mandatory on T26-aware evidence.
EVIDENCE_KEYS: frozenset[str] = frozenset({
    "document_id", "page_no", "line_no", "section", "table", "row",
    "source_url", "excerpt", "verification",
    "boq_item_id", "quote_item_id", "item_match_id", "compliance_check_id",
    "supplier_id", "delivery_record_id", "credential_id", "commitment_id",
    "milestone_id", "raw_text",
})

# T26 verification vocabulary. A specialist must never mark evidence
# ``located`` unless the excerpt was actually found in the source text.
VERIFICATION_LOCATED = "located"            # excerpt found in extracted text
VERIFICATION_REFERENCE_ONLY = "reference_only"  # structured DB row, no text re-check
VERIFICATION_NOT_LOCATED = "not_located"    # looked, could not find it
VERIFICATION_UNREADABLE = "unreadable"      # source has no usable text / file missing
VERIFICATION_EXTERNAL = "external_unverified"  # URL supplied, never fetched (offline)
VERIFICATIONS: frozenset[str] = frozenset({
    VERIFICATION_LOCATED, VERIFICATION_REFERENCE_ONLY, VERIFICATION_NOT_LOCATED,
    VERIFICATION_UNREADABLE, VERIFICATION_EXTERNAL,
})


class Handoff(BaseModel):
    agent: str
    run_id: UUID | None = None
    status: str


class SpecialistPayloadBase(BaseModel):
    """Fields every T20–T29 payload carries in addition to its result."""

    organization_id: UUID
    correlation_id: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    human_review_reasons: list[str] = Field(default_factory=list)
    handoffs: list[Handoff] = Field(default_factory=list)


def evidence(kind: str, label: str | None = None, **source_ref: Any) -> EvidenceRef:
    """Build an EvidenceRef, refusing unknown source_ref keys / verification values."""
    unknown = set(source_ref) - EVIDENCE_KEYS
    if unknown:
        raise ValueError(f"unknown evidence keys: {sorted(unknown)}")
    ver = source_ref.get("verification")
    if ver is not None and ver not in VERIFICATIONS:
        raise ValueError(f"unknown evidence verification: {ver!r}")
    clean = {k: (str(v) if isinstance(v, UUID) else v) for k, v in source_ref.items() if v is not None}
    return EvidenceRef(kind=kind, label=label, source_ref=clean or None)


@dataclass
class SpecialistResult:
    """What a specialist function returns before it is wrapped."""

    payload: SpecialistPayloadBase
    status: EnvelopeStatus = EnvelopeStatus.OK
    confidence: Decimal | None = None
    confidence_note: str | None = None
    evidence: list[EvidenceRef] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unknowns: list[UnknownField] = field(default_factory=list)


class SpecialistInputError(ValueError):
    """Raised for invalid caller input; mapped to a validation_error envelope."""


class SpecialistNotFound(LookupError):
    """Target outside the caller's tenant or absent; mapped to an opaque supplier_not_found."""


@dataclass
class SpecialistContext:
    """Per-invocation context. ``project`` is ALREADY tenant-validated."""

    db: Session
    organization_id: UUID
    project: Project | None
    as_of: date
    correlation_id: str | None = None
    # Set by the runner: call another specialist (records a child run when traced).
    invoke: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None
    handoffs: list[Handoff] = field(default_factory=list)

    def call(self, agent: str, params: dict[str, Any]) -> dict[str, Any]:
        if self.invoke is None:
            raise RuntimeError("specialist context has no invoker")
        env = self.invoke(agent, params)
        self.handoffs.append(Handoff(agent=agent, run_id=env.get("run_id"), status=env["status"]))
        return env


def wrap(
    *,
    specialist: str,
    version: str,
    disclaimer: str,
    started: float,
    project_id: UUID | None,
    result: SpecialistResult,
    run_id: UUID | None = None,
) -> Envelope[Any]:
    p = result.payload
    review_required = bool(p.human_review_reasons)
    kwargs: dict[str, Any] = {}
    if run_id is not None:
        kwargs["run_id"] = run_id
    return Envelope(
        specialist=specialist,
        specialist_version=version,
        status=result.status,
        confidence=result.confidence,
        confidence_note=result.confidence_note,
        evidence=result.evidence,
        warnings=result.warnings,
        unknowns=result.unknowns,
        human_escalation_required=review_required,
        model_info=ModelInfo(latency_ms=int((time.perf_counter() - started) * 1000)),
        provenance=Provenance(project_id=project_id, created_at=now_utc()),
        disclaimer=disclaimer,
        payload=p,
        **kwargs,
    )


def failed(
    *,
    specialist: str,
    version: str,
    disclaimer: str,
    started: float,
    project_id: UUID | None,
    code: ErrorCode,
    message: str,
    run_id: UUID | None = None,
) -> Envelope[Any]:
    kwargs: dict[str, Any] = {}
    if run_id is not None:
        kwargs["run_id"] = run_id
    return Envelope(
        specialist=specialist,
        specialist_version=version,
        status=EnvelopeStatus.FAILED,
        error=ErrorDetail(code=code, message=message),
        human_escalation_required=True,
        model_info=ModelInfo(latency_ms=int((time.perf_counter() - started) * 1000)),
        provenance=Provenance(project_id=project_id, created_at=now_utc()),
        disclaimer=disclaimer,
        **kwargs,
    )


def clamp_confidence(value: float) -> Decimal:
    return Decimal(str(round(min(1.0, max(0.0, value)), 3)))


__all__ = [
    "EVIDENCE_KEYS",
    "Handoff",
    "SpecialistContext",
    "SpecialistInputError",
    "SpecialistNotFound",
    "SpecialistPayloadBase",
    "SpecialistResult",
    "VERIFICATIONS",
    "VERIFICATION_EXTERNAL",
    "VERIFICATION_LOCATED",
    "VERIFICATION_NOT_LOCATED",
    "VERIFICATION_REFERENCE_ONLY",
    "VERIFICATION_UNREADABLE",
    "clamp_confidence",
    "evidence",
    "failed",
    "wrap",
]
