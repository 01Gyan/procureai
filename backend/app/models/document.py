"""Document — an uploaded file (BOQ, RFQ, quotation, datasheet) tied to a project."""

from __future__ import annotations

import enum
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import DisplayIdMixin, TimestampMixin

if TYPE_CHECKING:
    from app.models.project import Project


class DocumentType(str, enum.Enum):
    BOQ = "boq"
    RFQ = "rfq"
    QUOTATION = "quotation"
    DATASHEET = "datasheet"


class DocumentParseStatus(str, enum.Enum):
    PENDING = "pending"
    PARSED = "parsed"
    FAILED = "failed"


class Document(Base, TimestampMixin, DisplayIdMixin):
    __tablename__ = "document"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("project.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # One of DocumentType values; the API layer validates against the enum.
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    # Where the raw bytes live — local path today, object-storage URL later.
    storage_ref: Mapped[str] = mapped_column(String(1000), nullable=False)
    parse_status: Mapped[str] = mapped_column(
        String(50), nullable=False, default=DocumentParseStatus.PENDING.value
    )
    # Page-indexed extracted text plus extraction metadata (extractor version,
    # extracted_at, error reason on failure). Null until extraction runs.
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # T31 MVP-2: owner org = project's org at upload time; uploader org =
    # org of the user who physically uploaded. Equal for buyer self-uploads,
    # different for supplier quote uploads into a buyer project. Both NULL
    # on legacy rows; stamped by MVP-5.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    uploader_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organization.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    project: Mapped["Project"] = relationship(back_populates="documents")

    def __repr__(self) -> str:
        return (
            f"<Document id={self.id} type={self.type} filename={self.filename!r} "
            f"status={self.parse_status}>"
        )
