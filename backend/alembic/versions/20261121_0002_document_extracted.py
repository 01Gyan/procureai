"""add document.extracted JSONB column

Revision ID: 20261121_0002
Revises: 20261121_0001
Create Date: 2026-11-21

Non-destructive: adds a single nullable JSONB column to the existing
`document` table so PDF extraction output (page-indexed text + metadata)
can be persisted alongside the row. No data is touched.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261121_0002"
down_revision: Union[str, None] = "20261121_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document",
        sa.Column("extracted", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    # DESTRUCTIVE — drops any extracted text already persisted.
    # Only run with explicit approval from the project owner.
    op.drop_column("document", "extracted")
