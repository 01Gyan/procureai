"""organization name uniqueness per kind (buyer/supplier only)

Revision ID: 20261203_0009
Revises: 20261203_0008
Create Date: 2026-12-03

Adds a single functional partial unique index enforcing case-insensitive
whitespace-trimmed uniqueness of ``organization.name`` WITHIN each kind
for Buyer and Supplier tenants only. Platform rows are excluded from the
predicate, so a Buyer and a Supplier may share the same name, but two
Buyers (or two Suppliers) may not — regardless of case or surrounding
whitespace, and regardless of ``status`` (active and suspended rows both
participate; reactivating a suspended tenant must not create a clash).

Enforcement path: the index raises ``UniqueViolation`` on duplicate
insert. The API handler catches ``IntegrityError`` and maps it to a
bare 409 response — no raw name echoed, matching the Platform Admin
no-enumeration convention.

This migration is non-destructive. It reads nothing, writes nothing,
drops nothing. If duplicates exist, ``CREATE UNIQUE INDEX`` fails and
the migration aborts; existing rows are never auto-mutated.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_0009"
down_revision: Union[str, None] = "20261203_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INDEX_NAME = "uq_organization_name_per_kind"


def upgrade() -> None:
    op.create_index(
        _INDEX_NAME,
        "organization",
        [sa.text("kind"), sa.text("lower(btrim(name))")],
        unique=True,
        postgresql_where=sa.text("kind IN ('buyer', 'supplier')"),
    )


def downgrade() -> None:
    op.drop_index(_INDEX_NAME, table_name="organization")
