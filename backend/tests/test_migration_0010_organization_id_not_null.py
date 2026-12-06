"""Tests for Alembic migration ``20261204_0010`` (organization_id NOT NULL).

Runs the migration's upgrade / downgrade directly against the T31
disposable dryrun database inside the shared ``db_session`` SAVEPOINT
fixture — every ALTER and every row insert rolls back on teardown, so
nothing persists in the dryrun schema and the original ``procureai``
database is never touched.

Covered cases:

1. ``_count_nulls`` returns the actual per-column NULL count.
2. ``_assert_zero_nulls`` is a no-op when every target column has zero
   NULLs.
3. ``_assert_zero_nulls`` raises ``RuntimeError`` listing each column
   with a non-zero NULL count — guard test required by the task.
4. End-to-end ``upgrade()`` succeeds when every row is stamped.
5. End-to-end ``upgrade()`` refuses to run if any target column has
   NULLs — the ALTERs never execute (columns stay nullable).
6. End-to-end ``downgrade()`` restores the nullable constraints after
   a successful upgrade.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.orm import Session


# --- Load the migration module by path -------------------------------------
_MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "20261204_0010_organization_id_not_null.py"
)
_spec = importlib.util.spec_from_file_location(
    "_migration_0010", _MIGRATION_PATH
)
assert _spec and _spec.loader
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


# --- Helpers --------------------------------------------------------------

_TABLES = ("project", "supplier", "document")


def _conn(db_session: Session):
    return db_session.connection()


def _clear_target_tables(db_session: Session) -> None:
    """Delete every row from the three target tables (SAVEPOINT scope).

    Documents reference projects via FK; delete documents first, then
    anything referencing project/supplier (boq_item, quote_item,
    item_match, compliance_check, anomaly_flag, review), then project
    and supplier themselves. The SAVEPOINT rolls everything back at
    teardown so this does not affect any other test.
    """
    for table in (
        "review",
        "anomaly_flag",
        "compliance_check",
        "item_match",
        "quote_item",
        "boq_item",
        "document",
        "project",
        "supplier",
    ):
        db_session.execute(text(f"DELETE FROM {table}"))
    db_session.flush()


def _seed_org(db_session: Session) -> uuid.UUID:
    org_id = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO organization (id, kind, name, status, "
            "created_at, updated_at) "
            "VALUES (:id, 'buyer', :name, 'active', NOW(), NOW())"
        ),
        {"id": org_id, "name": f"mig-0010-{org_id}"},
    )
    db_session.flush()
    return org_id


def _insert_project(
    db_session: Session, org_id: uuid.UUID | None
) -> uuid.UUID:
    pid = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO project (id, name, status, organization_id, "
            "created_at, updated_at) "
            "VALUES (:id, :name, 'draft', :org, NOW(), NOW())"
        ),
        {"id": pid, "name": f"mig-0010-p-{pid}", "org": org_id},
    )
    db_session.flush()
    return pid


def _insert_supplier(
    db_session: Session, org_id: uuid.UUID | None
) -> uuid.UUID:
    sid = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO supplier (id, name, organization_id, "
            "created_at, updated_at) "
            "VALUES (:id, :name, :org, NOW(), NOW())"
        ),
        {"id": sid, "name": f"mig-0010-s-{sid}", "org": org_id},
    )
    db_session.flush()
    return sid


def _insert_document(
    db_session: Session,
    project_id: uuid.UUID,
    org_id: uuid.UUID | None,
    uploader_org_id: uuid.UUID | None,
) -> uuid.UUID:
    did = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO document (id, project_id, type, filename, "
            "storage_ref, parse_status, organization_id, "
            "uploader_organization_id, created_at, updated_at) "
            "VALUES (:id, :pid, 'boq', 'f.pdf', 'ref', 'pending', "
            ":org, :uorg, NOW(), NOW())"
        ),
        {
            "id": did,
            "pid": project_id,
            "org": org_id,
            "uorg": uploader_org_id,
        },
    )
    db_session.flush()
    return did


def _is_nullable(db_session: Session, table: str, column: str) -> bool:
    row = db_session.execute(
        text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = :t AND column_name = :c"
        ),
        {"t": table, "c": column},
    ).scalar_one()
    return row == "YES"


# --- Tests ----------------------------------------------------------------


def test_count_nulls_reports_zero_when_all_stamped(db_session: Session):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    pid = _insert_project(db_session, org)
    _insert_supplier(db_session, org)
    _insert_document(db_session, pid, org, org)

    counts = migration._count_nulls(_conn(db_session))

    assert counts == {
        "project.organization_id": 0,
        "supplier.organization_id": 0,
        "document.organization_id": 0,
        "document.uploader_organization_id": 0,
    }


def test_count_nulls_reports_each_columns_actual_null_count(
    db_session: Session,
):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    # 2 NULL projects, 1 stamped project
    _insert_project(db_session, None)
    _insert_project(db_session, None)
    stamped_pid = _insert_project(db_session, org)
    # 1 NULL supplier
    _insert_supplier(db_session, None)
    # 1 doc with both orgs NULL, 1 with uploader NULL only
    _insert_document(db_session, stamped_pid, None, None)
    _insert_document(db_session, stamped_pid, org, None)

    counts = migration._count_nulls(_conn(db_session))

    assert counts == {
        "project.organization_id": 2,
        "supplier.organization_id": 1,
        "document.organization_id": 1,
        "document.uploader_organization_id": 2,
    }


def test_assert_zero_nulls_is_noop_when_all_stamped(db_session: Session):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    pid = _insert_project(db_session, org)
    _insert_supplier(db_session, org)
    _insert_document(db_session, pid, org, org)

    # Must not raise.
    migration._assert_zero_nulls(_conn(db_session))


def test_assert_zero_nulls_raises_with_per_column_counts(
    db_session: Session,
):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    _insert_project(db_session, None)
    _insert_supplier(db_session, None)
    _insert_supplier(db_session, None)
    pid_stamped = _insert_project(db_session, org)
    _insert_document(db_session, pid_stamped, None, org)

    with pytest.raises(RuntimeError) as exc:
        migration._assert_zero_nulls(_conn(db_session))

    msg = str(exc.value)
    # Error names every nonzero column with its count …
    assert "project.organization_id=1" in msg
    assert "supplier.organization_id=2" in msg
    assert "document.organization_id=1" in msg
    # … and points the operator at the backfill tool.
    assert "backfill_organization_ids.py" in msg
    # Columns that happen to be zero are not mentioned.
    assert "document.uploader_organization_id" not in msg


def _run(db_session: Session, fn):
    """Invoke the migration's upgrade/downgrade with alembic op wired
    to the test's SAVEPOINT connection."""
    ctx = MigrationContext.configure(_conn(db_session))
    with Operations.context(ctx):
        fn()


def test_upgrade_sets_not_null_when_no_null_rows(db_session: Session):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    pid = _insert_project(db_session, org)
    _insert_supplier(db_session, org)
    _insert_document(db_session, pid, org, org)

    # Precondition: head schema is still nullable.
    assert _is_nullable(db_session, "project", "organization_id")
    assert _is_nullable(db_session, "supplier", "organization_id")
    assert _is_nullable(db_session, "document", "organization_id")
    assert _is_nullable(db_session, "document", "uploader_organization_id")

    _run(db_session, migration.upgrade)

    # Postcondition: all four columns are NOT NULL.
    assert not _is_nullable(db_session, "project", "organization_id")
    assert not _is_nullable(db_session, "supplier", "organization_id")
    assert not _is_nullable(db_session, "document", "organization_id")
    assert not _is_nullable(
        db_session, "document", "uploader_organization_id"
    )


def test_upgrade_refuses_to_run_when_null_rows_present(
    db_session: Session,
):
    _clear_target_tables(db_session)
    _insert_project(db_session, None)  # one legacy NULL row

    with pytest.raises(RuntimeError) as exc:
        _run(db_session, migration.upgrade)
    assert "project.organization_id=1" in str(exc.value)

    # The schema MUST remain unchanged — guard fires before any ALTER.
    for table in _TABLES:
        assert _is_nullable(db_session, table, "organization_id")
    assert _is_nullable(db_session, "document", "uploader_organization_id")


def test_downgrade_restores_nullable(db_session: Session):
    _clear_target_tables(db_session)
    org = _seed_org(db_session)
    pid = _insert_project(db_session, org)
    _insert_supplier(db_session, org)
    _insert_document(db_session, pid, org, org)

    _run(db_session, migration.upgrade)
    assert not _is_nullable(db_session, "project", "organization_id")

    _run(db_session, migration.downgrade)

    for table in _TABLES:
        assert _is_nullable(db_session, table, "organization_id")
    assert _is_nullable(db_session, "document", "uploader_organization_id")

    # After downgrade a NULL row inserts cleanly again.
    _insert_project(db_session, None)
