"""Review — a reviewer's decision on a (project, supplier) pair.

shortcut: UNIQUE(project_id, supplier_id) keeps exactly one current review
per supplier. Prior decisions move into ``superseded_snapshots`` on
overwrite. This is NOT an append-only audit log; ``audit_event`` (ROADMAP
29-30 Nov) will provide one.

``identity_verified`` records whether the stored ``reviewer`` name came
with authenticated identity. Until auth lands, it is always False.
"""

from __future__ import annotations

import enum
import uuid
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class ReviewDecision(str, enum.Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_MORE_INFO = "needs_more_info"


class Review(Base, TimestampMixin):
    __tablename__ = "review"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "supplier_id", name="uq_review_project_supplier",
        ),
        CheckConstraint(
            "decision IN ('approved', 'rejected', 'needs_more_info')",
            name="ck_review_decision",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("supplier.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    identity_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
    )
    eligibility_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    score_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    risks_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # List of {decision, reviewer, rationale, notes, snapshots..., superseded_at}
    superseded_snapshots: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list,
    )

    def __repr__(self) -> str:
        return (
            f"<Review project={self.project_id} supplier={self.supplier_id} "
            f"decision={self.decision}>"
        )
