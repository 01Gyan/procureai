"""SupplierCredential — a supplier organization's self-declared licence,
certification, insurance, financial, legal or safety record (T22 input).

Self-declared rows are claims, not verified facts. The pre-qualification
specialist reports them as such and never upgrades an unverifiable claim
to PASS on its own.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class CredentialCategory(str, enum.Enum):
    LICENSE = "license"
    CERTIFICATION = "certification"
    INSURANCE = "insurance"
    FINANCIAL = "financial"
    LEGAL = "legal"
    SAFETY = "safety"
    OTHER = "other"


class SupplierCredential(Base, TimestampMixin):
    __tablename__ = "supplier_credential"
    __table_args__ = (
        CheckConstraint(
            "category IN ('license', 'certification', 'insurance', 'financial', "
            "'legal', 'safety', 'other')",
            name="ck_supplier_credential_category",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_supplier_credential_dates",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    supplier_organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT", name="fk_supplier_credential_org"),
        nullable=False, index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    issuer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reference_no: Mapped[str | None] = mapped_column(String(100), nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Public verification link supplied by the supplier. Never fetched
    # server-side (offline deployment); shown as "unverified external".
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="SET NULL", name="fk_supplier_credential_created_by"),
        nullable=True,
    )
