"""Organization — a buyer, supplier or platform tenant (T31 MVP-1)."""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import DisplayIdMixin, TimestampMixin


class OrganizationKind(str, enum.Enum):
    """Tenant archetype. Validated at both the Python and DB levels."""

    PLATFORM = "platform"
    BUYER = "buyer"
    SUPPLIER = "supplier"


class OrganizationStatus(str, enum.Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    PENDING = "pending"


class Organization(Base, TimestampMixin, DisplayIdMixin):
    __tablename__ = "organization"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('platform', 'buyer', 'supplier')",
            name="ck_organization_kind",
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'pending')",
            name="ck_organization_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OrganizationStatus.ACTIVE.value
    )

    def __repr__(self) -> str:
        return f"<Organization id={self.id} kind={self.kind} name={self.name!r}>"
