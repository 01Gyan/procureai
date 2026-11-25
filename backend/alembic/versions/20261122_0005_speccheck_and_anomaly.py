"""add structured attributes + compliance_check + anomaly_flag

Revision ID: 20261122_0005
Revises: 20261122_0004
Create Date: 2026-11-22

Non-destructive forward:
  - adds nullable JSONB `attributes` column to `boq_item` and `quote_item`
    (envelope: {"attributes": {...}, "mandatory": [...]});
  - creates `compliance_check` and `anomaly_flag` tables.

item_match_id on compliance_check is NOT NULL on purpose: PostgreSQL treats
each NULL as distinct, so a nullable column inside a UNIQUE constraint would
allow duplicate findings against the same (boq_item, quote_item, attribute)
triple. Every compliance finding comes from a match; no "orphan" check path
exists.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261122_0005"
down_revision: Union[str, None] = "20261122_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "boq_item",
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "quote_item",
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.create_table(
        "compliance_check",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("boq_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quote_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_match_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attribute", sa.String(length=100), nullable=False),
        sa.Column("required_value", sa.Text(), nullable=False),
        sa.Column("quoted_value", sa.Text(), nullable=True),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("mandatory", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("provisional", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("rule_applied", sa.String(length=64), nullable=True),
        sa.Column("required_source_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("quoted_source_ref", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("reviewed_by", sa.String(length=200), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_cc_project"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="CASCADE", name="fk_cc_boq"),
        sa.ForeignKeyConstraint(["quote_item_id"], ["quote_item.id"], ondelete="CASCADE", name="fk_cc_quote"),
        sa.ForeignKeyConstraint(["item_match_id"], ["item_match.id"], ondelete="CASCADE", name="fk_cc_match"),
        sa.UniqueConstraint("item_match_id", "attribute", name="uq_cc_match_attribute"),
        sa.CheckConstraint(
            "result IN ('compliant', 'non_compliant', 'unknown')",
            name="ck_cc_result",
        ),
    )
    op.create_index("ix_cc_project_id", "compliance_check", ["project_id"])
    op.create_index("ix_cc_boq_item_id", "compliance_check", ["boq_item_id"])
    op.create_index("ix_cc_quote_item_id", "compliance_check", ["quote_item_id"])
    op.create_index("ix_cc_result", "compliance_check", ["result"])
    op.create_index("ix_cc_mandatory", "compliance_check", ["mandatory"])
    op.create_index("ix_cc_provisional", "compliance_check", ["provisional"])

    op.create_table(
        "anomaly_flag",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("boq_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("quote_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False),
        sa.Column("score", sa.Numeric(10, 4), nullable=True),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("provisional", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("peer_group_size", sa.Integer(), nullable=False),
        sa.Column("reviewed_by", sa.String(length=200), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_af_project"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="CASCADE", name="fk_af_boq"),
        sa.ForeignKeyConstraint(["quote_item_id"], ["quote_item.id"], ondelete="CASCADE", name="fk_af_quote"),
        sa.UniqueConstraint("quote_item_id", name="uq_af_quote"),
        sa.CheckConstraint(
            "method IN ('mad', 'mad_zero', 'isolation_forest')",
            name="ck_af_method",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'reviewed_ok', 'reviewed_issue')",
            name="ck_af_status",
        ),
    )
    op.create_index("ix_af_project_id", "anomaly_flag", ["project_id"])
    op.create_index("ix_af_boq_item_id", "anomaly_flag", ["boq_item_id"])
    op.create_index("ix_af_status", "anomaly_flag", ["status"])


def downgrade() -> None:
    # DESTRUCTIVE — drops all SpecCheck and anomaly findings along with the
    # tables and the JSONB attributes columns. Only run with explicit approval.
    op.drop_index("ix_af_status", table_name="anomaly_flag")
    op.drop_index("ix_af_boq_item_id", table_name="anomaly_flag")
    op.drop_index("ix_af_project_id", table_name="anomaly_flag")
    op.drop_table("anomaly_flag")
    op.drop_index("ix_cc_provisional", table_name="compliance_check")
    op.drop_index("ix_cc_mandatory", table_name="compliance_check")
    op.drop_index("ix_cc_result", table_name="compliance_check")
    op.drop_index("ix_cc_quote_item_id", table_name="compliance_check")
    op.drop_index("ix_cc_boq_item_id", table_name="compliance_check")
    op.drop_index("ix_cc_project_id", table_name="compliance_check")
    op.drop_table("compliance_check")
    op.drop_column("quote_item", "attributes")
    op.drop_column("boq_item", "attributes")
