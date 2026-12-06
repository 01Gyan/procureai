"""Organization registration request (T31 Phase 3.6h).

Pending/approved/rejected self-registration submitted by a would-be
Buyer or Supplier owner. The row carries the applicant's hashed
password; on approval the handler creates the Organization + User +
Membership atomically and stamps the FKs.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RegistrationStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class OrganizationRegistration(Base):
    __tablename__ = "organization_registration"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('buyer', 'supplier')",
            name="ck_registration_kind",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_registration_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    organization_name: Mapped[str] = mapped_column(String(200), nullable=False)
    applicant_full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    applicant_email: Mapped[str] = mapped_column(String(320), nullable=False)
    applicant_password_hash: Mapped[str] = mapped_column(
        String(255), nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=RegistrationStatus.PENDING.value,
    )
    rejection_reason: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
    )
    approved_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "organization.id", ondelete="SET NULL",
            name="fk_registration_approved_org",
        ),
        nullable=True,
    )
    approved_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "app_user.id", ondelete="SET NULL",
            name="fk_registration_approved_user",
        ),
        nullable=True,
    )
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "app_user.id", ondelete="SET NULL",
            name="fk_registration_reviewed_by",
        ),
        nullable=True,
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
