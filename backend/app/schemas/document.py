from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_id: str | None = None
    project_id: UUID
    type: str
    filename: str
    storage_ref: str
    parse_status: str
    created_at: datetime
    updated_at: datetime


class DocumentSummary(BaseModel):
    """Public, project-scoped document listing — no storage paths exposed."""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_id: str | None = None
    project_id: UUID
    type: str
    filename: str
    parse_status: str
    created_at: datetime
    updated_at: datetime


class DocumentExtractResult(BaseModel):
    """Summary returned from POST /documents/{id}/extract.

    Full page text lives in `Document.extracted` (JSONB); this response is a
    thin summary so clients don't have to download every page just to know
    whether extraction succeeded.
    """

    id: UUID
    parse_status: str
    page_count: int | None
    chars_extracted: int | None
    extraction_error: str | None


class LinkSupplierInput(BaseModel):
    """Body for POST /documents/{id}/supplier.

    Reviewer explicitly identifies the supplier by UUID. The extracted
    ``supplier_name_raw`` from the PDF is never trusted on its own — a
    reviewer must confirm the linkage via this endpoint.
    """

    supplier_id: UUID


class LinkSupplierResult(BaseModel):
    """Summary returned when a reviewer links a quotation to a supplier."""

    document_id: UUID
    supplier_id: UUID
    supplier_name: str
    quote_items_updated: int
