"""Shared, versioned response envelope for ProcureAI specialists.

Every MCP-callable specialist returns ``Envelope[T]`` where ``T`` is the
specialist's typed payload. The envelope carries evidence, confidence,
unknowns, errors, human-escalation signal and provenance — the fields Kaya
§4B requires every specialist to emit regardless of its internal logic.

Design:
  * ``envelope_version`` is a string; a reader can gate on it.
  * ``status`` separates success / partial / failure. A failed envelope
    still carries ``model_info`` + ``provenance`` so clients can log it
    consistently.
  * ``error.code`` is drawn from ``ErrorCode`` — a small, intentionally
    extended enum (see docs/KAYA_CHALLENGE.md).
  * ``model_info.latency_ms`` is wall-clock time measured by the specialist.
    Deterministic tools emit ``local=True`` + ``approx_cost_usd=Decimal("0.00")``
    + ``provider=None`` + ``model=None`` per the Slice 5 contract.
  * ``unknowns`` is the three-state "we could not determine this" channel.
    SpecCheck's ``unknown`` and eligibility's ``pending`` MUST surface here
    rather than be silently converted to compliant or eligible.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Generic, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

ENVELOPE_VERSION = "1.0"


class EnvelopeStatus(str, Enum):
    OK = "ok"
    PARTIAL = "partial"
    FAILED = "failed"


class ErrorCode(str, Enum):
    """Initial error taxonomy (Slice 5). Extend intentionally."""

    PROJECT_NOT_FOUND = "project_not_found"
    SUPPLIER_NOT_FOUND = "supplier_not_found"
    UNAUTHORIZED = "unauthorized"
    INTERNAL_ERROR = "internal_error"
    VALIDATION_ERROR = "validation_error"


class EvidenceRef(BaseModel):
    """Pointer to the source material a specialist used."""

    kind: str
    source_ref: dict[str, Any] | None = None
    label: str | None = None


class UnknownField(BaseModel):
    """An input value the specialist could not determine."""

    field_name: str
    reason: str


class ErrorDetail(BaseModel):
    code: ErrorCode
    message: str
    details: dict[str, Any] | None = None


class ModelInfo(BaseModel):
    """Kaya §2: specialists must declare models used, cost and response time."""

    provider: str | None = None
    model: str | None = None
    local: bool = True
    approx_cost_usd: Decimal = Field(default_factory=lambda: Decimal("0.00"))
    latency_ms: int


class Provenance(BaseModel):
    project_id: UUID | None = None
    created_at: datetime


class Envelope(BaseModel, Generic[T]):
    envelope_version: str = ENVELOPE_VERSION
    specialist: str
    specialist_version: str = "0.1"
    run_id: UUID = Field(default_factory=uuid4)
    status: EnvelopeStatus
    confidence: Decimal | None = None
    confidence_note: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    unknowns: list[UnknownField] = Field(default_factory=list)
    human_escalation_required: bool = False
    error: ErrorDetail | None = None
    model_info: ModelInfo | None = None
    provenance: Provenance
    disclaimer: str
    payload: T | None = None

    model_config = ConfigDict(arbitrary_types_allowed=True)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


__all__ = [
    "ENVELOPE_VERSION",
    "Envelope",
    "EnvelopeStatus",
    "ErrorCode",
    "ErrorDetail",
    "EvidenceRef",
    "ModelInfo",
    "Provenance",
    "UnknownField",
    "now_utc",
]
