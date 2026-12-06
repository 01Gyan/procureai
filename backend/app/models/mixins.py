"""Reusable column mixins."""

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column, validates


class TimestampMixin:
    """Adds timezone-aware ``created_at`` and ``updated_at`` columns.

    The database generates both defaults with ``now()`` so values are consistent even
    when rows are inserted by raw SQL (seed scripts, migrations, backfills).
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DisplayIdMixin:
    """Adds a human-readable ``display_id`` (ORG-0001, PRJ-0001, …).

    Separate from the UUID primary key — the UUID stays authoritative for every
    relationship and API path. Allocated automatically on insert by the
    ``before_insert`` hook in ``app.services.display_id`` and **immutable**
    afterwards: reassigning it to a different value raises. Nullable so existing
    (pre-migration) rows are valid until the one-off backfill stamps them; the
    DB-level unique index (migration 20261208_0014) permits multiple NULLs and
    rejects duplicate non-NULL values.
    """

    display_id: Mapped[str | None] = mapped_column(String(20), nullable=True)

    @validates("display_id")
    def _display_id_is_immutable(self, key: str, value: str | None) -> str | None:
        current = getattr(self, key, None)
        if current is not None and value != current:
            raise ValueError(f"{key} is immutable once assigned ({current!r} -> {value!r})")
        return value
