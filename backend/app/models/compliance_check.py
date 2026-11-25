"""ComplianceCheck — one row per (match, attribute) comparison.

Written by the SpecCheck service. Only confirmed item_match rows produce
authoritative findings; suggested matches may optionally produce rows marked
``provisional=True`` so the UI never mistakes them for human-reviewed truth.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class ComplianceResult(str, enum.Enum):
    COMPLIANT = "compliant"
    NON_COMPLIANT = "non_compliant"
    UNKNOWN = "unknown"


class ComplianceCheck(Base, TimestampMixin):
    __tablename__ = "compliance_check"
    __table_args__ = (
        UniqueConstraint("item_match_id", "attribute", name="uq_cc_match_attribute"),
        CheckConstraint(
            "result IN ('compliant', 'non_compliant', 'unknown')",
            name="ck_cc_result",
        ),
        CheckConstraint(
            "override_result IS NULL "
            "OR override_result IN ('compliant', 'non_compliant', 'unknown')",
            name="ck_cc_override_result",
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
    # NOT NULL on purpose: see migration 20261122_0005 for the rationale. A
    # nullable FK inside a UNIQUE constraint would admit duplicate findings.
    item_match_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("item_match.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    attribute: Mapped[str] = mapped_column(String(100), nullable=False)
    required_value: Mapped[str] = mapped_column(Text, nullable=False)
    quoted_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    # True when the source match is still 'suggested'. Authoritative findings
    # have provisional=False.
    provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    # Names the SEMANTIC_RULES entry used (e.g. 'ip_rating') or NULL for
    # exact comparison.
    rule_applied: Mapped[str | None] = mapped_column(String(64), nullable=True)
    required_source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    quoted_source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Reviewer override — original ``result`` / ``reason`` / source refs are
    # NEVER mutated by an override. ``override_result`` wins when not NULL.
    override_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    @property
    def effective_result(self) -> str:
        """Reviewer override when present, else the automated ``result``."""
        return self.override_result if self.override_result is not None else self.result

    def __repr__(self) -> str:
        return (
            f"<ComplianceCheck attr={self.attribute!r} result={self.result} "
            f"effective={self.effective_result} mandatory={self.mandatory} "
            f"provisional={self.provisional}>"
        )
