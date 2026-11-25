"""AnomalyFlag — a price-anomaly prompt for human review.

NOT a verdict of fraud or overpricing. A flag says: *this price looks
different from its peers; a human should look*. Review states capture the
outcome without ever auto-closing.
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
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class AnomalyStatus(str, enum.Enum):
    OPEN = "open"
    REVIEWED_OK = "reviewed_ok"
    REVIEWED_ISSUE = "reviewed_issue"


class AnomalyMethod(str, enum.Enum):
    MAD = "mad"
    MAD_ZERO = "mad_zero"
    ISOLATION_FOREST = "isolation_forest"


class AnomalyFlag(Base, TimestampMixin):
    __tablename__ = "anomaly_flag"
    __table_args__ = (
        UniqueConstraint("quote_item_id", name="uq_af_quote"),
        CheckConstraint(
            "method IN ('mad', 'mad_zero', 'isolation_forest')",
            name="ck_af_method",
        ),
        CheckConstraint(
            "status IN ('open', 'reviewed_ok', 'reviewed_issue')",
            name="ck_af_status",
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
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    # Score magnitude depends on method; NULL for mad_zero (not scoreable).
    score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AnomalyStatus.OPEN.value, index=True,
    )
    # True when the underlying peer group was assembled from suggested-only
    # matches (not confirmed).
    provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    peer_group_size: Mapped[int] = mapped_column(Integer, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:
        return (
            f"<AnomalyFlag method={self.method} score={self.score} "
            f"status={self.status} n={self.peer_group_size}>"
        )
