"""registration + invitation tables (T31 Phase 3.6h)

Revision ID: 20261206_0012
Revises: 20261205_0011
Create Date: 2026-12-06

Non-destructive forward: adds two tables, five indexes. No existing
table, column or row touched.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261206_0012"
down_revision: Union[str, None] = "20261205_0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "organization_registration",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("organization_name", sa.String(length=200), nullable=False),
        sa.Column("applicant_full_name", sa.String(length=200), nullable=False),
        sa.Column("applicant_email", sa.String(length=320), nullable=False),
        sa.Column("applicant_password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("rejection_reason", sa.String(length=500), nullable=True),
        sa.Column(
            "approved_organization_id", postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "approved_user_id", postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "reviewed_by_user_id", postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "submitted_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.text("now()"),
        ),
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), nullable=True,
        ),
        sa.CheckConstraint(
            "kind IN ('buyer', 'supplier')",
            name="ck_registration_kind",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_registration_status",
        ),
        sa.ForeignKeyConstraint(
            ["approved_organization_id"], ["organization.id"],
            ondelete="SET NULL", name="fk_registration_approved_org",
        ),
        sa.ForeignKeyConstraint(
            ["approved_user_id"], ["app_user.id"],
            ondelete="SET NULL", name="fk_registration_approved_user",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by_user_id"], ["app_user.id"],
            ondelete="SET NULL", name="fk_registration_reviewed_by",
        ),
    )
    op.create_index(
        "ix_registration_status_submitted",
        "organization_registration",
        ["status", sa.text("submitted_at DESC")],
    )
    # Only one pending registration per normalized email at a time.
    op.create_index(
        "uq_registration_pending_email",
        "organization_registration",
        [sa.text("lower(applicant_email)")],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    # Only one pending registration per normalized org name + kind at a time.
    op.create_index(
        "uq_registration_pending_org_name",
        "organization_registration",
        [sa.text("lower(organization_name)"), "kind"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "organization_invitation",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id", postgresql.UUID(as_uuid=True), nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "expires_at", sa.DateTime(timezone=True), nullable=False,
        ),
        sa.Column(
            "used_at", sa.DateTime(timezone=True), nullable=True,
        ),
        sa.Column(
            "invited_by_user_id", postgresql.UUID(as_uuid=True), nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            nullable=False, server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "role IN ("
            "'platform_super_admin',"
            "'support_coordination_admin',"
            "'buyer_owner_admin',"
            "'procurement_officer',"
            "'buyer_approver',"
            "'supplier_owner_admin',"
            "'supplier_quotation_user'"
            ")",
            name="ck_invitation_role",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"],
            ondelete="CASCADE", name="fk_invitation_organization",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"], ["app_user.id"],
            ondelete="SET NULL", name="fk_invitation_invited_by",
        ),
        sa.UniqueConstraint("token_hash", name="uq_invitation_token_hash"),
    )
    op.create_index(
        "ix_invitation_org", "organization_invitation", ["organization_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_invitation_org", table_name="organization_invitation")
    op.drop_table("organization_invitation")
    op.drop_index(
        "uq_registration_pending_org_name",
        table_name="organization_registration",
    )
    op.drop_index(
        "uq_registration_pending_email",
        table_name="organization_registration",
    )
    op.drop_index(
        "ix_registration_status_submitted",
        table_name="organization_registration",
    )
    op.drop_table("organization_registration")
