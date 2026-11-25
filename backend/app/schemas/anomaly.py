from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


ANOMALY_DISCLAIMER = (
    "Anomaly flags are prompts for human review. They are NOT evidence of "
    "fraud or overpricing, and the system never auto-closes a flag. "
    "Every flag records the method (MAD or Isolation Forest), peer-group size, "
    "and reason so the reviewer can judge whether the signal is meaningful."
)


class AnomalyScanInput(BaseModel):
    mode: str = Field(default="confirmed", pattern="^(confirmed|all)$")


class AnomalyScanResult(BaseModel):
    project_id: UUID
    mode: str
    flags_created: int
    flags_updated: int
    flags_preserved_reviewed: int
    groups_scanned: int
    warnings: list[str]
    disclaimer: str = ANOMALY_DISCLAIMER


class AnomalyReviewInput(BaseModel):
    status: str = Field(..., pattern="^(reviewed_ok|reviewed_issue)$")
    reviewer: str = Field(..., min_length=1, max_length=200)
    notes: str | None = Field(None, max_length=10_000)


class AnomalyFlagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    boq_item_id: UUID
    quote_item_id: UUID
    method: str
    score: Decimal | None
    reason: str
    status: str
    provisional: bool
    peer_group_size: int
    reviewed_by: str | None
    reviewed_at: datetime | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    # ---- Economic context (populated at list time; None when not loaded) ----
    # The flagged quote's own price + currency, plus the median of its
    # same-BOQ-line peers filtered to the same currency AND unit so numbers
    # stay genuinely comparable. ``peer_median_price`` is None when fewer
    # than two peers are available (honest "insufficient peers").
    unit_price: Decimal | None = None
    currency: str | None = None
    peer_median_price: Decimal | None = None
    peer_price_count: int = 0


class AnomalyFlagListResult(BaseModel):
    project_id: UUID
    flags: list[AnomalyFlagRead]
    disclaimer: str = ANOMALY_DISCLAIMER
