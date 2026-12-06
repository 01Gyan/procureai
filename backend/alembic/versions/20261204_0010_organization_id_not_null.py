"""enforce NOT NULL on organization_id columns

Revision ID: 20261204_0010
Revises: 20261203_0009
Create Date: 2026-12-04

Hardens the T31 MVP-2 ownership columns:

* ``project.organization_id``
* ``supplier.organization_id``
* ``document.organization_id``
* ``document.uploader_organization_id``

All four are already populated on new writes since Phase 3.6e-05 / 06E
(V2 tenant stamping). Legacy NULL rows must have been backfilled first
via ``backend/scripts/backfill_organization_ids.py`` (Phase 3.6e-07
Step 1). The upgrade refuses to alter the schema if any target column
still contains NULL rows — reporting the exact per-column counts — so
an incomplete backfill fails loudly rather than silently losing rows
to a half-applied migration.

The downgrade restores the pre-upgrade nullable constraints without
touching any row.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "20261204_0010"
down_revision: Union[str, None] = "20261203_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (table, column) pairs — order must match upgrade/downgrade ALTERs.
_TARGETS: tuple[tuple[str, str], ...] = (
    ("project", "organization_id"),
    ("supplier", "organization_id"),
    ("document", "organization_id"),
    ("document", "uploader_organization_id"),
)


def _count_nulls(bind) -> dict[str, int]:
    """Return ``{"table.column": null_count}`` for every target."""
    counts: dict[str, int] = {}
    for table, column in _TARGETS:
        n = bind.execute(
            text(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NULL")
        ).scalar_one()
        counts[f"{table}.{column}"] = int(n)
    return counts


def _assert_zero_nulls(bind) -> None:
    """Refuse the migration if any target column still has NULL rows."""
    counts = _count_nulls(bind)
    nonzero = {k: v for k, v in counts.items() if v > 0}
    if nonzero:
        formatted = ", ".join(f"{k}={v}" for k, v in nonzero.items())
        raise RuntimeError(
            "Cannot enforce NOT NULL on organization_id columns — "
            f"legacy NULL rows still present: {formatted}. "
            "Run backend/scripts/backfill_organization_ids.py with the "
            "operator-supplied CSV mappings first, then retry."
        )


def upgrade() -> None:
    bind = op.get_bind()
    _assert_zero_nulls(bind)
    for table, column in _TARGETS:
        op.alter_column(table, column, nullable=False)


def downgrade() -> None:
    # Reverse order (purely cosmetic for ALTERs; no FK cascade issues).
    for table, column in reversed(_TARGETS):
        op.alter_column(table, column, nullable=True)
