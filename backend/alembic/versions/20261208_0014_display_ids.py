"""global entity display ids (ORG-/USR-/PRJ-/SUP-/DOC-)

Revision ID: 20261208_0014
Revises: 20261206_0012
Create Date: 2026-12-08

Adds a human-readable ``display_id`` to the five top-level entities
(``organization``, ``app_user``, ``project``, ``supplier``, ``document``)
alongside their existing UUID primary keys. The UUID stays the authoritative
key for every relationship, foreign key and API path — nothing about existing
identity changes.

Numbering is GLOBAL per entity type across the whole platform, drawn from one
dedicated PostgreSQL SEQUENCE per type. ``nextval()`` is atomic, so concurrent
inserts never collide; we never use ``MAX()+1``. A unique index on each column
is the final duplicate backstop (it permits multiple NULLs, so legacy rows stay
valid until the one-off backfill stamps them — see
``scripts/backfill_display_ids.py``).

Each column also gets a DB-level DEFAULT that formats ``nextval()`` as
``PREFIX-0001`` as defence in depth for any non-ORM insert path; ORM inserts
supply the value via the app ``before_insert`` hook, so the default is used only
when a raw INSERT omits the column. ``ADD COLUMN`` runs with NO default first,
then ``SET DEFAULT`` — so existing rows are left NULL (never auto-stamped in
arbitrary physical order); deterministic creation-time stamping is the
backfill's job.

This migration is non-destructive: it reads nothing and mutates no existing
business row. If a column already held duplicate non-NULL values the unique
index build would fail and the migration would abort without stamping anything.

BRANCH NOTE: this revision chains from ``20261206_0012`` (the live head), NOT
from the DEFERRED ``20261207_0013_specialist_platform``. That is intentional —
display IDs are independent of 0013's eight new tables and must be applicable
without it. The repository therefore has TWO heads (0013 and 0014). To apply
display IDs alone, run ``alembic upgrade 20261208_0014``. When 0013 is later
adopted, linearise with ``alembic merge heads`` (the two touch disjoint
objects, so the merge is empty) — do not edit 0013.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261208_0014"
down_revision: Union[str, None] = "20261206_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# table -> (prefix, sequence name). Kept in lockstep with
# app.services.display_id.DISPLAY_ID_ENTITIES.
_ENTITIES: list[tuple[str, str, str]] = [
    ("organization", "ORG", "organization_display_id_seq"),
    ("app_user", "USR", "app_user_display_id_seq"),
    ("project", "PRJ", "project_display_id_seq"),
    ("supplier", "SUP", "supplier_display_id_seq"),
    ("document", "DOC", "document_display_id_seq"),
]


def _index_name(table: str) -> str:
    return f"uq_{table}_display_id"


def upgrade() -> None:
    for table, prefix, sequence in _ENTITIES:
        op.execute(f"CREATE SEQUENCE {sequence} AS bigint START WITH 1 INCREMENT BY 1")
        # No default on ADD COLUMN -> existing rows stay NULL (not auto-stamped).
        op.execute(f"ALTER TABLE {table} ADD COLUMN display_id varchar(20)")
        # Future inserts that omit the column get a formatted, atomic value.
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN display_id "
            f"SET DEFAULT ('{prefix}-' || lpad(nextval('{sequence}')::text, 4, '0'))"
        )
        # Sequence belongs to the column (dropped with it on downgrade-free drops).
        op.execute(f"ALTER SEQUENCE {sequence} OWNED BY {table}.display_id")
        # UNIQUE INDEX (not constraint) so multiple NULL legacy rows are allowed.
        op.execute(
            f"CREATE UNIQUE INDEX {_index_name(table)} ON {table} (display_id)"
        )


def downgrade() -> None:
    for table, _prefix, sequence in reversed(_ENTITIES):
        op.execute(f"DROP INDEX IF EXISTS {_index_name(table)}")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS display_id")
        # OWNED BY makes the column drop remove the sequence; guard anyway.
        op.execute(f"DROP SEQUENCE IF EXISTS {sequence}")
