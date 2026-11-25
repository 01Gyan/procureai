"""BoqItem — a single line parsed from a BOQ (or RFQ) document."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class BoqItem(Base, TimestampMixin):
    __tablename__ = "boq_item"
    __table_args__ = (
        UniqueConstraint("source_document_id", "line_no", name="uq_boq_item_source_line"),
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
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    specification: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Traceability: {"page_no": int, "line_no": int, "raw_text": str}
    source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Validation flags: ["missing_quantity", "non_numeric_quantity:ABC", ...]
    warnings: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    # Structured required technical attributes. Envelope:
    #   {"attributes": {name: value, ...}, "mandatory": [name, ...]}
    # `mandatory` names attributes whose non-compliance disqualifies a supplier
    # at decision time (hard eligibility gates enforced by DecisionTrace).
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:
        return f"<BoqItem line_no={self.line_no} code={self.item_code!r}>"
