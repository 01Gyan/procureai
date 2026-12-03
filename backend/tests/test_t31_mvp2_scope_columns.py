"""T31 MVP-2 — pure metadata assertions for the four new nullable org
scope columns on ``project`` / ``supplier`` / ``document``.

No DB connection, no fixtures, no network. Validates the schema shape
we approved before any migration is executed against a real database.
Runs in milliseconds and gives a regression gate for the model layer.
"""

from __future__ import annotations

from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import UUID

import app.models  # noqa: F401 — register every model with Base.metadata
from app.db.base import Base
from app.models import Document, Project, Supplier

_EXPECTED_COLUMNS = {
    "project": ("organization_id",),
    "supplier": ("organization_id",),
    "document": ("organization_id", "uploader_organization_id"),
}

_EXPECTED_FKS = {
    # fk name -> (table, local column, delete rule)
    "fk_project_organization": ("project", "organization_id"),
    "fk_supplier_organization": ("supplier", "organization_id"),
    "fk_document_organization": ("document", "organization_id"),
    "fk_document_uploader_organization": (
        "document", "uploader_organization_id",
    ),
}


# ---- 1. Columns exist, are nullable, and are UUID -------------------------


def test_project_organization_id_nullable_uuid():
    col = Project.__table__.columns["organization_id"]
    assert col.nullable is True
    assert isinstance(col.type, UUID)


def test_supplier_organization_id_nullable_uuid():
    col = Supplier.__table__.columns["organization_id"]
    assert col.nullable is True
    assert isinstance(col.type, UUID)


def test_document_organization_id_nullable_uuid():
    col = Document.__table__.columns["organization_id"]
    assert col.nullable is True
    assert isinstance(col.type, UUID)


def test_document_uploader_organization_id_nullable_uuid():
    col = Document.__table__.columns["uploader_organization_id"]
    assert col.nullable is True
    assert isinstance(col.type, UUID)


# ---- 2. Foreign keys target organization.id -------------------------------


def _find_fk(table_name: str, local_column: str) -> ForeignKeyConstraint:
    tbl = Base.metadata.tables[table_name]
    for fk in tbl.constraints:
        if not isinstance(fk, ForeignKeyConstraint):
            continue
        local = {col.name for col in fk.columns}
        if local == {local_column}:
            return fk
    raise AssertionError(
        f"No ForeignKeyConstraint on {table_name}.{local_column}"
    )


def test_project_organization_fk_targets_organization_id():
    fk = _find_fk("project", "organization_id")
    targets = {e.column.table.name for e in fk.elements}
    target_cols = {e.column.name for e in fk.elements}
    assert targets == {"organization"}
    assert target_cols == {"id"}


def test_supplier_organization_fk_targets_organization_id():
    fk = _find_fk("supplier", "organization_id")
    targets = {e.column.table.name for e in fk.elements}
    target_cols = {e.column.name for e in fk.elements}
    assert targets == {"organization"}
    assert target_cols == {"id"}


def test_document_organization_fk_targets_organization_id():
    fk = _find_fk("document", "organization_id")
    targets = {e.column.table.name for e in fk.elements}
    target_cols = {e.column.name for e in fk.elements}
    assert targets == {"organization"}
    assert target_cols == {"id"}


def test_document_uploader_organization_fk_targets_organization_id():
    fk = _find_fk("document", "uploader_organization_id")
    targets = {e.column.table.name for e in fk.elements}
    target_cols = {e.column.name for e in fk.elements}
    assert targets == {"organization"}
    assert target_cols == {"id"}


# ---- 3. ON DELETE RESTRICT on each of the four new FKs --------------------


def test_project_organization_fk_is_restrict():
    assert _find_fk("project", "organization_id").ondelete == "RESTRICT"


def test_supplier_organization_fk_is_restrict():
    assert _find_fk("supplier", "organization_id").ondelete == "RESTRICT"


def test_document_organization_fk_is_restrict():
    assert _find_fk("document", "organization_id").ondelete == "RESTRICT"


def test_document_uploader_organization_fk_is_restrict():
    assert (
        _find_fk("document", "uploader_organization_id").ondelete == "RESTRICT"
    )


# ---- 4. B-tree indexes are declared on each new column --------------------
# Per existing convention (Document.project_id), `index=True` on the model
# column registers the index at the metadata level; the migration also
# creates it explicitly with a matching name.


def _column_has_metadata_index(table_name: str, column_name: str) -> bool:
    tbl = Base.metadata.tables[table_name]
    for idx in tbl.indexes:
        cols = {c.name for c in idx.columns}
        if cols == {column_name}:
            return True
    return False


def test_project_organization_id_indexed():
    assert _column_has_metadata_index("project", "organization_id")


def test_supplier_organization_id_indexed():
    assert _column_has_metadata_index("supplier", "organization_id")


def test_document_organization_id_indexed():
    assert _column_has_metadata_index("document", "organization_id")


def test_document_uploader_organization_id_indexed():
    assert _column_has_metadata_index("document", "uploader_organization_id")


# ---- 5. No unrelated tables grew org columns -------------------------------


def test_only_three_business_tables_got_org_columns():
    expected_owners = {"project", "supplier", "document"}
    for name, table in Base.metadata.tables.items():
        col_names = {c.name for c in table.columns}
        has_org = "organization_id" in col_names
        if name in {"organization", "organization_membership"}:
            # Tenancy tables themselves — expected to reference `organization`
            # via their own semantics, not via an `organization_id` column on
            # `organization` and via `organization_id` on membership (PK).
            continue
        if has_org:
            assert name in expected_owners, (
                f"Unexpected organization_id column added to table {name!r}"
            )


# ---- 6. uq_supplier_name constraint is preserved (R-SUP guard) -------------


def test_supplier_name_global_unique_constraint_preserved():
    # Deliberate R-SUP limitation documented in MVP-2 inspection report:
    # the global unique constraint on supplier.name stays until a later
    # phase replaces it with a per-org partial unique. MVP-2 must not
    # touch it.
    by_name = {
        c.name for c in Supplier.__table__.constraints if c.name
    }
    assert "uq_supplier_name" in by_name


# ---- 7. Migration revision file loads and chains correctly ----------------


def test_mvp2_migration_revision_file_loads_cleanly():
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "20261203_0008_org_scope_columns.py"
    )
    assert path.exists(), f"migration file missing: {path}"
    spec = importlib.util.spec_from_file_location("mvp2_migration", path)
    assert spec and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "20261203_0008"
    assert mod.down_revision == "20261202_0007"
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)
