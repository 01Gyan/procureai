"""Platform user — an authenticated identity (T31 MVP-1).

Email is stored case-preserving as VARCHAR(320); the DB enforces
case-insensitive uniqueness via a functional UNIQUE INDEX on
``lower(email)``. Application code normalises to lower-case on both
INSERT and lookup.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import CheckConstraint, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import DisplayIdMixin, TimestampMixin


class UserStatus(str, enum.Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    PENDING_VERIFICATION = "pending_verification"


class User(Base, TimestampMixin, DisplayIdMixin):
    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'suspended', 'pending_verification')",
            name="ck_app_user_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=UserStatus.ACTIVE.value
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r} status={self.status}>"
