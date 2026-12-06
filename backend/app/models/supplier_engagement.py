"""Buyer ↔ supplier-organization engagement on one project.

* ``ProjectSupplierAccess`` — the buyer explicitly shares one project
  (opportunity) with one supplier organization. It is the ONLY grant that
  lets a supplier user see anything about a buyer project. Each row is a
  private buyer↔supplier channel: a supplier never sees another supplier's
  row, bid, message or commitment.
* ``SupplierMessage`` — clarification questions (supplier → buyer) and
  delivery-action requests (buyer → supplier), scoped to one access row.
* ``DeliveryCommitment`` — supplier-declared delivery date per BOQ line.
  Self-declared: specialists treat it as a claim, not as history.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class AccessStatus(str, enum.Enum):
    INVITED = "invited"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    SUBMITTED = "submitted"
    WITHDRAWN = "withdrawn"


class ProjectSupplierAccess(Base, TimestampMixin):
    __tablename__ = "project_supplier_access"
    __table_args__ = (
        UniqueConstraint("project_id", "supplier_organization_id", name="uq_psa_project_supplier_org"),
        CheckConstraint(
            "status IN ('invited', 'accepted', 'declined', 'submitted', 'withdrawn')",
            name="ck_psa_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE", name="fk_psa_project"),
        nullable=False, index=True,
    )
    buyer_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_psa_buyer_org"),
        nullable=False, index=True,
    )
    supplier_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_psa_supplier_org"),
        nullable=False, index=True,
    )
    # The buyer's own vendor-master row for this supplier, used to attribute
    # parsed quote lines. Optional: the buyer may link it later.
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("supplier.id", ondelete="SET NULL", name="fk_psa_supplier"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=AccessStatus.INVITED.value)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Buyer opt-in: lets the supplier see automated compliance results for
    # its OWN quote lines (never reviewer notes, never other suppliers).
    share_compliance_feedback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_psa_invited_by"),
        nullable=True,
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupplierMessage(Base, TimestampMixin):
    __tablename__ = "supplier_message"
    __table_args__ = (
        CheckConstraint("kind IN ('clarification', 'delivery_action')", name="ck_supplier_message_kind"),
        CheckConstraint(
            "direction IN ('supplier_to_buyer', 'buyer_to_supplier')",
            name="ck_supplier_message_direction",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    access_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project_supplier_access.id", ondelete="CASCADE", name="fk_supplier_message_access"),
        nullable=False, index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE", name="fk_supplier_message_project"),
        nullable=False, index=True,
    )
    buyer_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_supplier_message_buyer_org"),
        nullable=False,
    )
    supplier_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_supplier_message_supplier_org"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    boq_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("boq_item.id", ondelete="SET NULL", name="fk_supplier_message_boq_item"),
        nullable=True,
    )
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_supplier_message_created_by"),
        nullable=True,
    )
    responded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_supplier_message_responded_by"),
        nullable=True,
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DeliveryCommitment(Base, TimestampMixin):
    __tablename__ = "delivery_commitment"
    __table_args__ = (
        UniqueConstraint("access_id", "boq_item_id", name="uq_delivery_commitment_access_item"),
        CheckConstraint(
            "lead_time_weeks IS NULL OR lead_time_weeks >= 0",
            name="ck_delivery_commitment_lead_time",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    access_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project_supplier_access.id", ondelete="CASCADE", name="fk_delivery_commitment_access"),
        nullable=False, index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE", name="fk_delivery_commitment_project"),
        nullable=False, index=True,
    )
    boq_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("boq_item.id", ondelete="CASCADE", name="fk_delivery_commitment_boq_item"),
        nullable=False,
    )
    buyer_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_delivery_commitment_buyer_org"),
        nullable=False,
    )
    supplier_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_delivery_commitment_supplier_org"),
        nullable=False,
    )
    committed_delivery_date: Mapped[date] = mapped_column(Date, nullable=False)
    lead_time_weeks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_delivery_commitment_created_by"),
        nullable=True,
    )
