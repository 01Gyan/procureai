"""Organization membership — a user's role inside one organization.

Composite primary key (user_id, organization_id) — a user can belong to
multiple organizations but at most once per organization. The MVP's
login flow resolves exactly one membership to stamp the session; multi-
membership switching is a post-MVP feature.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin


class MembershipRole(str, enum.Enum):
    """The seven T31 roles. Validated at both Python and DB levels."""

    PLATFORM_SUPER_ADMIN = "platform_super_admin"
    SUPPORT_COORDINATION_ADMIN = "support_coordination_admin"
    BUYER_OWNER_ADMIN = "buyer_owner_admin"
    PROCUREMENT_OFFICER = "procurement_officer"
    BUYER_APPROVER = "buyer_approver"
    SUPPLIER_OWNER_ADMIN = "supplier_owner_admin"
    SUPPLIER_QUOTATION_USER = "supplier_quotation_user"


class OrganizationMembership(Base, TimestampMixin):
    __tablename__ = "organization_membership"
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
            name="ck_membership_role",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("app_user.id", ondelete="CASCADE", name="fk_membership_user"),
        primary_key=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "organization.id", ondelete="CASCADE", name="fk_membership_organization"
        ),
        primary_key=True,
    )
    role: Mapped[str] = mapped_column(String(64), nullable=False)
