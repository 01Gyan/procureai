from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# Visible on every matching response so no caller can mistake similarity for
# technical compliance.
SIMILARITY_DISCLAIMER = (
    "Similarity measures text overlap only — it is NOT proof of technical "
    "compliance. SpecCheck and human review are required before any supplier "
    "decision."
)


class SuggestMatchesInput(BaseModel):
    """Optional body for POST /projects/{id}/matches/suggest."""

    top_k: int = Field(default=3, ge=1, le=10)
    # Opt-in: delete pre-existing ``suggested`` rows that have fallen out of
    # the current top-k for BOQ items the matcher successfully scored this
    # run. Confirmed and rejected rows are never touched; BOQ items that
    # could not be scored (no description) keep their history.
    prune_stale_suggested: bool = False


class SuggestMatchesResult(BaseModel):
    """Summary of one matching run."""

    project_id: UUID
    suggestions_created: int
    suggestions_updated: int
    suggestions_pruned: int = 0
    confirmed_preserved: int
    rejected_preserved: int
    warnings: list[str]
    disclaimer: str = SIMILARITY_DISCLAIMER


class ReviewMatchInput(BaseModel):
    """Body for POST /matches/{id}/confirm and .../reject.

    ``acknowledge_unit_mismatch`` is required (must be ``true``) when confirming
    a match whose ``unit_mismatch`` is true. It is a reviewer attestation that
    they have seen the mismatched units — it does NOT make the match eligible
    for price comparison or lift any downstream safeguard. The flag is ignored
    for matches without a unit mismatch and for ``.../reject``.
    """

    reviewer: str = Field(..., min_length=1, max_length=200)
    notes: str | None = Field(None, max_length=10_000)
    acknowledge_unit_mismatch: bool = False


class ItemMatchRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    boq_item_id: UUID
    quote_item_id: UUID
    similarity_score: float = Field(..., ge=0.0, le=1.0)
    confidence_band: str
    status: str
    quantity_mismatch: bool
    unit_mismatch: bool
    confirmed_by: str | None
    confirmed_at: datetime | None
    rejected_by: str | None
    rejected_at: datetime | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    disclaimer: str = SIMILARITY_DISCLAIMER


class MatchListResult(BaseModel):
    """GET /projects/{id}/matches response — slim, same disclaimer."""

    project_id: UUID
    matches: list[ItemMatchRead]
    disclaimer: str = SIMILARITY_DISCLAIMER
