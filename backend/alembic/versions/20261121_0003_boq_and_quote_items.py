"""add boq_item and quote_item tables for structured ingestion

Revision ID: 20261121_0003
Revises: 20261121_0002
Create Date: 2026-11-21

Non-destructive: creates two new tables so parsed BOQ and quotation rows have
somewhere to live. Each table carries a (source_document_id, line_no) unique
constraint so idempotent re-parsing cannot create duplicates.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261121_0003"
down_revision: Union[str, None] = "20261121_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "boq_item",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_code", sa.String(length=100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("specification", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("source_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_boq_item_project"),
        sa.ForeignKeyConstraint(["source_document_id"], ["document.id"], ondelete="CASCADE", name="fk_boq_item_source_doc"),
        sa.UniqueConstraint("source_document_id", "line_no", name="uq_boq_item_source_line"),
    )
    op.create_index("ix_boq_item_project_id", "boq_item", ["project_id"])
    op.create_index("ix_boq_item_source_document_id", "boq_item", ["source_document_id"])

    op.create_table(
        "quote_item",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("quotation_ref", sa.String(length=200), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("specification", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("unit_price", sa.Numeric(14, 4), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("line_total", sa.Numeric(14, 4), nullable=True),
        sa.Column("discount_pct", sa.Numeric(6, 2), nullable=True),
        sa.Column("tax_pct", sa.Numeric(6, 2), nullable=True),
        sa.Column("freight", sa.Numeric(14, 4), nullable=True),
        sa.Column("lead_time_weeks", sa.Integer(), nullable=True),
        sa.Column("warranty_months", sa.Integer(), nullable=True),
        sa.Column("exclusions", sa.Text(), nullable=True),
        sa.Column("source_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_quote_item_project"),
        sa.ForeignKeyConstraint(["source_document_id"], ["document.id"], ondelete="CASCADE", name="fk_quote_item_source_doc"),
        sa.ForeignKeyConstraint(["supplier_id"], ["supplier.id"], ondelete="SET NULL", name="fk_quote_item_supplier"),
        sa.UniqueConstraint("source_document_id", "line_no", name="uq_quote_item_source_line"),
    )
    op.create_index("ix_quote_item_project_id", "quote_item", ["project_id"])
    op.create_index("ix_quote_item_source_document_id", "quote_item", ["source_document_id"])
    op.create_index("ix_quote_item_supplier_id", "quote_item", ["supplier_id"])


def downgrade() -> None:
    # DESTRUCTIVE — drops all parsed BOQ / quote item rows along with the tables.
    # Only run with explicit approval from the project owner.
    op.drop_index("ix_quote_item_supplier_id", table_name="quote_item")
    op.drop_index("ix_quote_item_source_document_id", table_name="quote_item")
    op.drop_index("ix_quote_item_project_id", table_name="quote_item")
    op.drop_table("quote_item")
    op.drop_index("ix_boq_item_source_document_id", table_name="boq_item")
    op.drop_index("ix_boq_item_project_id", table_name="boq_item")
    op.drop_table("boq_item")
