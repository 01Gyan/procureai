"""Project — one procurement exercise (e.g. a single electrical tender)."""

from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import DisplayIdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.models.document import Document


class ProjectStatus(str, enum.Enum):
    """Lifecycle states a procurement project can be in.

    Stored as plain ``VARCHAR`` to keep additions cheap — adding a new value doesn't
    require a native PostgreSQL ENUM migration.
    """

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    ARCHIVED = "archived"


class Project(Base, TimestampMixin, DisplayIdMixin):
    __tablename__ = "project"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=ProjectStatus.DRAFT.value
    )
    # T31 MVP-2: owner org. NULL means legacy (pre-T31) record; new
    # buyer/supplier accounts never see legacy rows. Stamped by MVP-5.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    documents: Mapped[list["Document"]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Project id={self.id} name={self.name!r} status={self.status}>"
