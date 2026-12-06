"""Audit event — immutable history row for tenant-scoped actions (T31 Phase 3.6f-02).

One row per persisted mutation. The row is written in the same
transaction as the business change so a rollback drops both and a
commit lands both atomically. No ``updated_at``: rows are immutable
history, not derived state (so ``TimestampMixin`` is deliberately not
mixed in).

The DB column is named ``metadata`` (per migration 0011) but the Python
attribute is ``event_metadata`` — SQLAlchemy's ``DeclarativeBase``
reserves ``metadata`` on every model class.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuditEvent(Base):
    __tablename__ = "audit_event"
    __table_args__ = (
        CheckConstraint(
            r"action ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'",
            name="ck_audit_event_action_format",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_audit_event_organization"),
        nullable=False,
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_audit_event_actor_user"),
        nullable=True,
    )
    actor_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    # DB column name "metadata" — Python attribute renamed to avoid the
    # SQLAlchemy DeclarativeBase.metadata reservation.
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"),
        default=dict,
    )
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<AuditEvent id={self.id} org={self.organization_id} "
            f"action={self.action!r} entity={self.entity_type}:{self.entity_id}>"
        )
