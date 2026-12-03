"""add tenancy tables: organization, app_user, organization_membership

Revision ID: 20261202_0007
Revises: 20261122_0006
Create Date: 2026-12-02

Non-destructive forward: creates three new tables used by the T31 MVP
(Organization, User, OrganizationMembership). No existing table or row is
touched. All three tables are empty after the migration completes; seed
data is inserted by scripts/seed_platform_admin.py (MVP-3), not by this
migration.

shortcut: ``app_user`` is used instead of ``user`` to avoid quoting the
PostgreSQL reserved word in every raw-SQL migration and functional index.

shortcut: role and kind are TEXT + CHECK rather than native PostgreSQL
ENUM types so Phase-C role additions do not require ALTER TYPE.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261202_0007"
down_revision: Union[str, None] = "20261122_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- organization ---------------------------------------------------
    op.create_table(
        "organization",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="active",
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
        sa.CheckConstraint(
            "kind IN ('platform', 'buyer', 'supplier')",
            name="ck_organization_kind",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'pending')",
            name="ck_organization_status",
        ),
    )
    op.create_index("ix_organization_kind", "organization", ["kind"])

    # --- app_user -------------------------------------------------------
    op.create_table(
        "app_user",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="active",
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
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'pending_verification')",
            name="ck_app_user_status",
        ),
    )
    # Case-insensitive unique email via functional index (no citext required).
    op.create_index(
        "uq_app_user_email_lower",
        "app_user",
        [sa.text("lower(email)")],
        unique=True,
    )

    # --- organization_membership ----------------------------------------
    op.create_table(
        "organization_membership",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "organization_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("role", sa.String(length=64), nullable=False),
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
        sa.PrimaryKeyConstraint(
            "user_id", "organization_id", name="pk_organization_membership"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["app_user.id"],
            ondelete="CASCADE", name="fk_membership_user",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"],
            ondelete="CASCADE", name="fk_membership_organization",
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
            name="ck_membership_role",
        ),
    )
    op.create_index(
        "ix_membership_organization_id",
        "organization_membership",
        ["organization_id"],
    )


def downgrade() -> None:
    # Reverses upgrade() exactly: drops only the objects created above.
    # No existing table (project, supplier, document, etc.) is affected.
    # Any rows seeded into these three tables are lost — explicit operator
    # action required.
    op.drop_index(
        "ix_membership_organization_id", table_name="organization_membership"
    )
    op.drop_table("organization_membership")
    op.drop_index("uq_app_user_email_lower", table_name="app_user")
    op.drop_table("app_user")
    op.drop_index("ix_organization_kind", table_name="organization")
    op.drop_table("organization")
