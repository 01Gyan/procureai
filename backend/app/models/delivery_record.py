"""DeliveryRecord — an actual (or outstanding) delivery the buyer recorded (T20 input).

These rows are the only "historical evidence" the lead-time specialist may
cite. They are buyer-entered or imported from a buyer document; the
specialist never synthesises history.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class DeliveryRecord(Base, TimestampMixin):
    __tablename__ = "delivery_record"
    __table_args__ = (
        CheckConstraint(
            "source IN ('buyer_entered', 'import')", name="ck_delivery_record_source",
        ),
        CheckConstraint(
            "delivered_on IS NULL OR delivered_on >= ordered_on",
            name="ck_delivery_record_dates",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_delivery_record_organization"),
        nullable=False, index=True,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="SET NULL", name="fk_delivery_record_project"),
        nullable=True, index=True,
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("supplier.id", ondelete="SET NULL", name="fk_delivery_record_supplier"),
        nullable=True, index=True,
    )
    boq_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("boq_item.id", ondelete="SET NULL", name="fk_delivery_record_boq_item"),
        nullable=True,
    )
    # Buyer-chosen product category (free text, lower-cased on write).
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    ordered_on: Mapped[date] = mapped_column(Date, nullable=False)
    promised_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # NULL = still outstanding; outstanding rows are not lead-time samples.
    delivered_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="buyer_entered")
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("document.id", ondelete="SET NULL", name="fk_delivery_record_document"),
        nullable=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_delivery_record_created_by"),
        nullable=True,
    )
