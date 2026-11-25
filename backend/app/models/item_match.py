"""ItemMatch — a suggested or human-reviewed link between a BOQ line and a
supplier quotation line.

Deliberately captures text similarity only; technical compliance belongs to
SpecCheck. ``status`` starts as ``'suggested'`` from the matcher and only
transitions to ``'confirmed'`` or ``'rejected'`` via a human decision.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class MatchStatus(str, enum.Enum):
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class ItemMatch(Base, TimestampMixin):
    __tablename__ = "item_match"
    __table_args__ = (
        UniqueConstraint("boq_item_id", "quote_item_id", name="uq_item_match_boq_quote"),
        CheckConstraint(
            "similarity_score >= 0 AND similarity_score <= 1",
            name="ck_item_match_score_range",
        ),
        CheckConstraint(
            "status IN ('suggested', 'confirmed', 'rejected')",
            name="ck_item_match_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    boq_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("boq_item.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    quote_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quote_item.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Always in [0, 1]. Enforced by CHECK at the DB and clamped in the service.
    similarity_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=MatchStatus.SUGGESTED.value, index=True,
    )
    quantity_mismatch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    unit_mismatch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    confirmed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    @property
    def confidence_band(self) -> str:
        """Low / medium / high label derived from the stored score.

        Thresholds are intentionally conservative — the matcher is a
        suggestion engine, not a verdict. Low-confidence rows must remain
        clearly visible for human review.
        """
        s = float(self.similarity_score or 0)
        if s >= 0.6:
            return "high"
        if s >= 0.3:
            return "medium"
        return "low"

    def __repr__(self) -> str:
        return (
            f"<ItemMatch score={float(self.similarity_score):.4f} "
            f"band={self.confidence_band} status={self.status}>"
        )
