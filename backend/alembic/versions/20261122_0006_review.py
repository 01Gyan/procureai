"""add review table and compliance_check override columns

Revision ID: 20261122_0006
Revises: 20261122_0005
Create Date: 2026-11-22

Non-destructive forward:
  - Creates ``review`` for per-(project, supplier) human decisions.
  - Adds ``override_result`` + ``override_reason`` to ``compliance_check``
    so a reviewer can disagree with the automated comparator without
    destroying the original finding.

shortcut: ``review`` keeps one current decision per (project_id, supplier_id)
via UNIQUE. Prior decisions are preserved inside the row's
``superseded_snapshots`` JSONB array, but the history lives on the same
mutable row and is NOT an append-only audit log. The forthcoming
``audit_event`` table (docs/ROADMAP.md 29-30 Nov) will provide that.

shortcut: ``identity_verified`` is stored and surfaced but always False
until authentication lands. A client-supplied ``reviewer`` name is a
label, not a proof of identity.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261122_0006"
down_revision: Union[str, None] = "20261122_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # compliance_check overrides — original automated columns are never touched.
    op.add_column(
        "compliance_check",
        sa.Column("override_result", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "compliance_check",
        sa.Column("override_reason", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_cc_override_result",
        "compliance_check",
        "override_result IS NULL "
        "OR override_result IN ('compliant', 'non_compliant', 'unknown')",
    )

    op.create_table(
        "review",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("reviewer", sa.String(length=200), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "identity_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "eligibility_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "score_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "risks_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "superseded_snapshots",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["project.id"],
            ondelete="CASCADE", name="fk_review_project",
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["supplier.id"],
            ondelete="CASCADE", name="fk_review_supplier",
        ),
        sa.UniqueConstraint(
            "project_id", "supplier_id",
            name="uq_review_project_supplier",
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected', 'needs_more_info')",
            name="ck_review_decision",
        ),
    )
    op.create_index("ix_review_project_id", "review", ["project_id"])
    op.create_index("ix_review_supplier_id", "review", ["supplier_id"])


def downgrade() -> None:
    # DESTRUCTIVE — drops every review decision and the compliance override
    # columns (reviewer overrides on compliance_check rows are lost). Only run
    # with explicit approval from the project owner.
    op.drop_index("ix_review_supplier_id", table_name="review")
    op.drop_index("ix_review_project_id", table_name="review")
    op.drop_table("review")
    op.drop_constraint("ck_cc_override_result", "compliance_check", type_="check")
    op.drop_column("compliance_check", "override_reason")
    op.drop_column("compliance_check", "override_result")
