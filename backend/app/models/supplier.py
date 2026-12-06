"""Supplier — a vendor who may submit quotations."""

import uuid

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import DisplayIdMixin, TimestampMixin


class Supplier(Base, TimestampMixin, DisplayIdMixin):
    __tablename__ = "supplier"
    __table_args__ = (UniqueConstraint("name", name="uq_supplier_name"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact: Mapped[str | None] = mapped_column(Text, nullable=True)
    # T31 MVP-2: owner org. NULL = legacy supplier record; new accounts
    # never see legacy rows. uq_supplier_name remains a global unique
    # constraint — see R-SUP in the MVP-2 handoff.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    def __repr__(self) -> str:
        return f"<Supplier id={self.id} name={self.name!r}>"
