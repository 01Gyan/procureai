"""add item_match table for BOQ ↔ quotation line suggestions

Revision ID: 20261122_0004
Revises: 20261121_0003
Create Date: 2026-11-22

Non-destructive: creates one new table. Carries CHECK constraints so the DB
rejects invalid similarity scores or statuses even if application code is
bypassed. (boq_item_id, quote_item_id) is UNIQUE so re-runs cannot duplicate.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261122_0004"
down_revision: Union[str, None] = "20261121_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "item_match",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("boq_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quote_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("similarity_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="suggested"),
        sa.Column("quantity_mismatch", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("unit_mismatch", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("confirmed_by", sa.String(200), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.String(200), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_item_match_project"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="CASCADE", name="fk_item_match_boq"),
        sa.ForeignKeyConstraint(["quote_item_id"], ["quote_item.id"], ondelete="CASCADE", name="fk_item_match_quote"),
        sa.UniqueConstraint("boq_item_id", "quote_item_id", name="uq_item_match_boq_quote"),
        sa.CheckConstraint(
            "similarity_score >= 0 AND similarity_score <= 1",
            name="ck_item_match_score_range",
        ),
        sa.CheckConstraint(
            "status IN ('suggested', 'confirmed', 'rejected')",
            name="ck_item_match_status",
        ),
    )
    op.create_index("ix_item_match_project_id", "item_match", ["project_id"])
    op.create_index("ix_item_match_boq_item_id", "item_match", ["boq_item_id"])
    op.create_index("ix_item_match_quote_item_id", "item_match", ["quote_item_id"])
    op.create_index("ix_item_match_status", "item_match", ["status"])


def downgrade() -> None:
    # DESTRUCTIVE — drops every item_match row including confirmed / rejected
    # human decisions. Only run with explicit approval from the project owner.
    op.drop_index("ix_item_match_status", table_name="item_match")
    op.drop_index("ix_item_match_quote_item_id", table_name="item_match")
    op.drop_index("ix_item_match_boq_item_id", table_name="item_match")
    op.drop_index("ix_item_match_project_id", table_name="item_match")
    op.drop_table("item_match")
