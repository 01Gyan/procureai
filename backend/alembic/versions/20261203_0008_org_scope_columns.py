"""add nullable organization scope columns to project, supplier, document

Revision ID: 20261203_0008
Revises: 20261202_0007
Create Date: 2026-12-03

Non-destructive forward: adds a single nullable ``organization_id`` to
``project`` and ``supplier`` and two nullable columns to ``document``
(``organization_id`` = owner org, ``uploader_organization_id`` = the
org whose user physically uploaded the bytes). All four columns are
nullable UUIDs with ``ON DELETE RESTRICT`` FKs to ``organization.id``
and plain B-tree indexes.

No existing row is touched. Legacy rows remain at ``organization_id IS
NULL`` by design (the T31 MVP "two-worlds" isolation model). Stamping
of new rows happens later in MVP-5; this migration only widens the
schema.

shortcut: no backfill, no server_default. New writes stamp the column
from session context once MVP-5 lands.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261203_0008"
down_revision: Union[str, None] = "20261202_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- project.organization_id ----------------------------------------
    op.add_column(
        "project",
        sa.Column(
            "organization_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_project_organization",
        "project",
        "organization",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_project_organization_id", "project", ["organization_id"]
    )

    # --- supplier.organization_id ---------------------------------------
    op.add_column(
        "supplier",
        sa.Column(
            "organization_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_supplier_organization",
        "supplier",
        "organization",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_supplier_organization_id", "supplier", ["organization_id"]
    )

    # --- document.organization_id + document.uploader_organization_id ----
    op.add_column(
        "document",
        sa.Column(
            "organization_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.add_column(
        "document",
        sa.Column(
            "uploader_organization_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_document_organization",
        "document",
        "organization",
        ["organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_document_uploader_organization",
        "document",
        "organization",
        ["uploader_organization_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_document_organization_id", "document", ["organization_id"]
    )
    op.create_index(
        "ix_document_uploader_organization_id",
        "document",
        ["uploader_organization_id"],
    )


def downgrade() -> None:
    # Reverses upgrade() exactly: drops only the objects created above.
    # No existing column, index, FK or row is affected.
    op.drop_index(
        "ix_document_uploader_organization_id", table_name="document"
    )
    op.drop_index("ix_document_organization_id", table_name="document")
    op.drop_constraint(
        "fk_document_uploader_organization", "document", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_document_organization", "document", type_="foreignkey"
    )
    op.drop_column("document", "uploader_organization_id")
    op.drop_column("document", "organization_id")

    op.drop_index("ix_supplier_organization_id", table_name="supplier")
    op.drop_constraint(
        "fk_supplier_organization", "supplier", type_="foreignkey"
    )
    op.drop_column("supplier", "organization_id")

    op.drop_index("ix_project_organization_id", table_name="project")
    op.drop_constraint(
        "fk_project_organization", "project", type_="foreignkey"
    )
    op.drop_column("project", "organization_id")
