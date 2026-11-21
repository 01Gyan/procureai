from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel


class ParseItemsResult(BaseModel):
    """Summary returned from POST /documents/{id}/parse-items."""

    document_id: UUID
    document_type: str
    items_count: int
    doc_warnings: list[str]
    # Quotation-only metadata; None for BOQ documents.
    quotation_ref: str | None = None
    currency: str | None = None
