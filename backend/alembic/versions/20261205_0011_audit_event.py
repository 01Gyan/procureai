"""add audit_event table for tenant-scoped audit history (T31 Phase 3.6f-01)

Revision ID: 20261205_0011
Revises: 20261204_0010
Create Date: 2026-12-05

Non-destructive forward: creates one new table (``audit_event``) with
three indexes. No existing table, column or row is touched.

Design decisions (approved in Phase 3.6f plan):

* ``organization_id`` is NOT NULL and references ``organization(id)`` with
  ``ON DELETE RESTRICT`` — an org with audit history cannot be
  hard-deleted; same rule 0008 uses for every org FK on business tables.
* ``actor_user_id`` is nullable and references ``app_user(id)`` with
  ``ON DELETE SET NULL`` so a deleted user leaves the audit row intact
  with attribution severed; this intentionally differs from
  ``fk_membership_user`` (CASCADE) because audit rows are immutable
  history, not derived state.
* ``action`` is VARCHAR(64) + CHECK that matches ``^[a-z][a-z0-9_]*\\.
  [a-z][a-z0-9_]*$`` (noun.verb, snake_case) — stable vocabulary, no
  native enum (follows 0007 shortcut: TEXT + CHECK over ALTER TYPE).
* ``metadata`` is JSONB with ``'{}'`` server default. The application
  emitter is the trust boundary: it allow-lists keys and fails closed on
  anything sensitive before calling ``db.add``. The DB holds only what
  the emitter wrote.
* ``occurred_at`` is the one timestamp; audit rows are immutable, so no
  ``updated_at`` is created (deviation from TimestampMixin is deliberate
  and matches the approved shape).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261205_0011"
down_revision: Union[str, None] = "20261204_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_event",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column("actor_role", sa.String(length=64), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column(
            "entity_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organization.id"],
            ondelete="RESTRICT", name="fk_audit_event_organization",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["app_user.id"],
            ondelete="SET NULL", name="fk_audit_event_actor_user",
        ),
        sa.CheckConstraint(
            r"action ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'",
            name="ck_audit_event_action_format",
        ),
    )
    op.create_index(
        "ix_audit_event_org_occurred",
        "audit_event",
        ["organization_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_event_entity",
        "audit_event",
        ["entity_type", "entity_id"],
    )
    op.create_index(
        "ix_audit_event_actor",
        "audit_event",
        ["actor_user_id"],
    )


def downgrade() -> None:
    # Reverses upgrade() exactly: drops the three indexes then the table.
    # No existing table, column, FK or row is affected.
    op.drop_index("ix_audit_event_actor", table_name="audit_event")
    op.drop_index("ix_audit_event_entity", table_name="audit_event")
    op.drop_index("ix_audit_event_org_occurred", table_name="audit_event")
    op.drop_table("audit_event")
