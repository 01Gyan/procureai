"""Organization invitation token (T31 Phase 3.6h).

Platform Admin invites a user into an existing organization at a bound
role. The plaintext token is sent to the invitee out-of-band; only its
SHA-256 digest is stored here. Single-use (``used_at`` stamped on
accept) and time-limited.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OrganizationInvitation(Base):
    __tablename__ = "organization_invitation"
    __table_args__ = (
        CheckConstraint(
            "role IN ("
            "'platform_super_admin',"
            "'support_coordination_admin',"
            "'buyer_owner_admin',"
            "'procurement_officer',"
            "'buyer_approver',"
            "'supplier_owner_admin',"
            "'supplier_quotation_user'"
            ")",
            name="ck_invitation_role",
        ),
        UniqueConstraint("token_hash", name="uq_invitation_token_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "organization.id", ondelete="CASCADE",
            name="fk_invitation_organization",
        ),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "app_user.id", ondelete="SET NULL",
            name="fk_invitation_invited_by",
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
