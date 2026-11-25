"""QuoteItem — a single priced line parsed from a supplier quotation."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class QuoteItem(Base, TimestampMixin):
    __tablename__ = "quote_item"
    __table_args__ = (
        UniqueConstraint("source_document_id", "line_no", name="uq_quote_item_source_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("document.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("supplier.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # Captured from the quotation header, e.g. "VOLTEQ-Q-2026-087"
    quotation_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    specification: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # Computed: quantity * unit_price (pre-discount, pre-tax) when both are present.
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    discount_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    tax_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), nullable=True)
    freight: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    lead_time_weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warranty_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exclusions: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Traceability: {"page_no": int, "line_no": int, "raw_text": str}
    source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Validation flags: see app/services/parsing.py for the catalogue.
    warnings: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # Structured quoted technical attributes. Envelope mirrors BoqItem:
    #   {"attributes": {name: value, ...}, "mandatory": []}
    # `mandatory` is always empty on the quote side (only BOQ carries requirements)
    # but the envelope stays identical so loaders and validators can share code.
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<QuoteItem line_no={self.line_no} ref={self.quotation_ref!r} "
            f"price={self.unit_price} {self.currency}>"
        )
