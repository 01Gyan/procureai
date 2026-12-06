"""specialist platform tables (T20/T22/T23/T27/T28)

Revision ID: 20261207_0013
Revises: 20261206_0012
Create Date: 2026-12-07

Non-destructive forward: creates eight NEW tables and their indexes. No
existing table, column, constraint or row is altered or touched.

* agent_run                — T27 execution trace + T28 job queue (one table).
* project_milestone        — T23 schedule milestones per project.
* project_milestone_item   — milestone → BOQ item dependency links.
* delivery_record          — T20 buyer-entered delivery history.
* project_supplier_access  — buyer shares one project with one supplier org.
* supplier_message         — clarifications / delivery-action requests.
* delivery_commitment      — supplier-declared delivery date per BOQ line.
* supplier_credential      — T22 supplier licences / certifications (claims).

Every tenant-owned table carries an organization FK (RESTRICT) so tenant
filters are enforceable in SQL. Downgrade drops only these eight tables.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261207_0013"
down_revision: Union[str, None] = "20261206_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    ]


def upgrade() -> None:
    # ---- agent_run -------------------------------------------------------
    op.create_table(
        "agent_run",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column("agent", sa.String(64), nullable=False),
        sa.Column("agent_version", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default=sa.text("'sync'")),
        sa.Column("task_key", sa.String(200), nullable=True),
        sa.Column("correlation_id", sa.String(64), nullable=True),
        sa.Column("parent_run_id", _UUID, nullable=True),
        sa.Column("input_params", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("output", _JSONB, nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("evidence_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("human_review_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("human_review_reason", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("requested_by_user_id", _UUID, nullable=True),
        sa.Column("requested_role", sa.String(64), nullable=True),
        sa.Column("worker_id", sa.String(64), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_agent_run_organization"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="SET NULL", name="fk_agent_run_project"),
        sa.ForeignKeyConstraint(["parent_run_id"], ["agent_run.id"], ondelete="SET NULL", name="fk_agent_run_parent"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_agent_run_requested_by"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'retrying')",
            name="ck_agent_run_status",
        ),
        sa.CheckConstraint("mode IN ('sync', 'async')", name="ck_agent_run_mode"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts >= 1", name="ck_agent_run_attempts"),
    )
    op.create_index("ix_agent_run_organization_id", "agent_run", ["organization_id"])
    op.create_index("ix_agent_run_project_id", "agent_run", ["project_id"])
    op.create_index("ix_agent_run_agent", "agent_run", ["agent"])
    op.create_index("ix_agent_run_status", "agent_run", ["status"])
    op.create_index("ix_agent_run_correlation_id", "agent_run", ["correlation_id"])
    op.create_index("ix_agent_run_parent_run_id", "agent_run", ["parent_run_id"])
    op.create_index("ix_agent_run_claim", "agent_run", ["status", "next_attempt_at", "queued_at"])
    # At most one ACTIVE run per dedupe key; completed/failed history is kept.
    op.create_index(
        "uq_agent_run_active_task_key", "agent_run", ["task_key"], unique=True,
        postgresql_where=sa.text(
            "task_key IS NOT NULL AND status IN ('queued', 'running', 'retrying')"
        ),
    )

    # ---- project_milestone + items ----------------------------------------
    op.create_table(
        "project_milestone",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("project_id", _UUID, nullable=False),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_milestone_project"),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_milestone_organization"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_milestone_created_by"),
    )
    op.create_index("ix_project_milestone_project_id", "project_milestone", ["project_id"])
    op.create_index("ix_project_milestone_organization_id", "project_milestone", ["organization_id"])

    op.create_table(
        "project_milestone_item",
        sa.Column("milestone_id", _UUID, primary_key=True),
        sa.Column("boq_item_id", _UUID, primary_key=True),
        sa.ForeignKeyConstraint(["milestone_id"], ["project_milestone.id"], ondelete="CASCADE", name="fk_milestone_item_milestone"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="CASCADE", name="fk_milestone_item_boq"),
    )
    op.create_index("ix_project_milestone_item_boq_item_id", "project_milestone_item", ["boq_item_id"])

    # ---- delivery_record ----------------------------------------------------
    op.create_table(
        "delivery_record",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("organization_id", _UUID, nullable=False),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column("supplier_id", _UUID, nullable=True),
        sa.Column("boq_item_id", _UUID, nullable=True),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("ordered_on", sa.Date(), nullable=False),
        sa.Column("promised_on", sa.Date(), nullable=True),
        sa.Column("delivered_on", sa.Date(), nullable=True),
        sa.Column("source", sa.String(32), nullable=False, server_default=sa.text("'buyer_entered'")),
        sa.Column("source_document_id", _UUID, nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_delivery_record_organization"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="SET NULL", name="fk_delivery_record_project"),
        sa.ForeignKeyConstraint(["supplier_id"], ["supplier.id"], ondelete="SET NULL", name="fk_delivery_record_supplier"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="SET NULL", name="fk_delivery_record_boq_item"),
        sa.ForeignKeyConstraint(["source_document_id"], ["document.id"], ondelete="SET NULL", name="fk_delivery_record_document"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_delivery_record_created_by"),
        sa.CheckConstraint("source IN ('buyer_entered', 'import')", name="ck_delivery_record_source"),
        sa.CheckConstraint("delivered_on IS NULL OR delivered_on >= ordered_on", name="ck_delivery_record_dates"),
    )
    op.create_index("ix_delivery_record_organization_id", "delivery_record", ["organization_id"])
    op.create_index("ix_delivery_record_project_id", "delivery_record", ["project_id"])
    op.create_index("ix_delivery_record_supplier_id", "delivery_record", ["supplier_id"])
    op.create_index("ix_delivery_record_category", "delivery_record", ["category"])

    # ---- project_supplier_access ---------------------------------------------
    op.create_table(
        "project_supplier_access",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("project_id", _UUID, nullable=False),
        sa.Column("buyer_organization_id", _UUID, nullable=False),
        sa.Column("supplier_organization_id", _UUID, nullable=False),
        sa.Column("supplier_id", _UUID, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'invited'")),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("response_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("share_compliance_feedback", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("invited_by_user_id", _UUID, nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_psa_project"),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_psa_buyer_org"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_psa_supplier_org"),
        sa.ForeignKeyConstraint(["supplier_id"], ["supplier.id"], ondelete="SET NULL", name="fk_psa_supplier"),
        sa.ForeignKeyConstraint(["invited_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_psa_invited_by"),
        sa.UniqueConstraint("project_id", "supplier_organization_id", name="uq_psa_project_supplier_org"),
        sa.CheckConstraint(
            "status IN ('invited', 'accepted', 'declined', 'submitted', 'withdrawn')",
            name="ck_psa_status",
        ),
    )
    op.create_index("ix_project_supplier_access_project_id", "project_supplier_access", ["project_id"])
    op.create_index("ix_project_supplier_access_buyer_organization_id", "project_supplier_access", ["buyer_organization_id"])
    op.create_index("ix_project_supplier_access_supplier_organization_id", "project_supplier_access", ["supplier_organization_id"])

    # ---- supplier_message -----------------------------------------------------
    op.create_table(
        "supplier_message",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("access_id", _UUID, nullable=False),
        sa.Column("project_id", _UUID, nullable=False),
        sa.Column("buyer_organization_id", _UUID, nullable=False),
        sa.Column("supplier_organization_id", _UUID, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("direction", sa.String(32), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("boq_item_id", _UUID, nullable=True),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        sa.Column("responded_by_user_id", _UUID, nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["access_id"], ["project_supplier_access.id"], ondelete="CASCADE", name="fk_supplier_message_access"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_supplier_message_project"),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_supplier_message_buyer_org"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_supplier_message_supplier_org"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="SET NULL", name="fk_supplier_message_boq_item"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_supplier_message_created_by"),
        sa.ForeignKeyConstraint(["responded_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_supplier_message_responded_by"),
        sa.CheckConstraint("kind IN ('clarification', 'delivery_action')", name="ck_supplier_message_kind"),
        sa.CheckConstraint(
            "direction IN ('supplier_to_buyer', 'buyer_to_supplier')",
            name="ck_supplier_message_direction",
        ),
    )
    op.create_index("ix_supplier_message_access_id", "supplier_message", ["access_id"])
    op.create_index("ix_supplier_message_project_id", "supplier_message", ["project_id"])

    # ---- delivery_commitment --------------------------------------------------
    op.create_table(
        "delivery_commitment",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("access_id", _UUID, nullable=False),
        sa.Column("project_id", _UUID, nullable=False),
        sa.Column("boq_item_id", _UUID, nullable=False),
        sa.Column("buyer_organization_id", _UUID, nullable=False),
        sa.Column("supplier_organization_id", _UUID, nullable=False),
        sa.Column("committed_delivery_date", sa.Date(), nullable=False),
        sa.Column("lead_time_weeks", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["access_id"], ["project_supplier_access.id"], ondelete="CASCADE", name="fk_delivery_commitment_access"),
        sa.ForeignKeyConstraint(["project_id"], ["project.id"], ondelete="CASCADE", name="fk_delivery_commitment_project"),
        sa.ForeignKeyConstraint(["boq_item_id"], ["boq_item.id"], ondelete="CASCADE", name="fk_delivery_commitment_boq_item"),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_delivery_commitment_buyer_org"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_delivery_commitment_supplier_org"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_delivery_commitment_created_by"),
        sa.UniqueConstraint("access_id", "boq_item_id", name="uq_delivery_commitment_access_item"),
        sa.CheckConstraint(
            "lead_time_weeks IS NULL OR lead_time_weeks >= 0",
            name="ck_delivery_commitment_lead_time",
        ),
    )
    op.create_index("ix_delivery_commitment_access_id", "delivery_commitment", ["access_id"])
    op.create_index("ix_delivery_commitment_project_id", "delivery_commitment", ["project_id"])

    # ---- supplier_credential --------------------------------------------------
    op.create_table(
        "supplier_credential",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("supplier_organization_id", _UUID, nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("issuer", sa.String(200), nullable=True),
        sa.Column("reference_no", sa.String(100), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", _UUID, nullable=True),
        *_ts(),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organization.id"], ondelete="RESTRICT", name="fk_supplier_credential_org"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_user.id"], ondelete="SET NULL", name="fk_supplier_credential_created_by"),
        sa.CheckConstraint(
            "category IN ('license', 'certification', 'insurance', 'financial', "
            "'legal', 'safety', 'other')",
            name="ck_supplier_credential_category",
        ),
        sa.CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until >= valid_from",
            name="ck_supplier_credential_dates",
        ),
    )
    op.create_index("ix_supplier_credential_supplier_organization_id", "supplier_credential", ["supplier_organization_id"])


def downgrade() -> None:
    # Drops ONLY the eight tables this revision created (reverse FK order).
    op.drop_table("supplier_credential")
    op.drop_table("delivery_commitment")
    op.drop_table("supplier_message")
    op.drop_table("project_supplier_access")
    op.drop_table("delivery_record")
    op.drop_table("project_milestone_item")
    op.drop_table("project_milestone")
    op.drop_index("uq_agent_run_active_task_key", table_name="agent_run")
    op.drop_table("agent_run")
