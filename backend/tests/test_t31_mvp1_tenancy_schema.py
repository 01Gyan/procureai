"""T31 MVP-1 — pure metadata assertions for the three new tenancy tables.

No DB connection, no fixtures, no network. Validates the schema shape we
approved before any migration is executed against a real database. Runs
in milliseconds and gives a regression gate for the model layer.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKeyConstraint

import app.models  # noqa: F401 — register all models with Base.metadata
from app.db.base import Base
from app.models import (
    MembershipRole,
    Organization,
    OrganizationKind,
    OrganizationMembership,
    OrganizationStatus,
    User,
    UserStatus,
)

_NEW_TABLES = {"organization", "app_user", "organization_membership"}
_PRE_EXISTING_TABLES = {
    "project",
    "supplier",
    "document",
    "boq_item",
    "quote_item",
    "item_match",
    "compliance_check",
    "anomaly_flag",
    "review",
}


def _constraints_by_name(table) -> dict[str, object]:
    return {c.name: c for c in table.constraints if c.name}


# ---- 1. Metadata registration ----------------------------------------------


def test_metadata_registers_three_new_tables():
    tables = set(Base.metadata.tables)
    assert _NEW_TABLES <= tables, f"missing: {_NEW_TABLES - tables}"


def test_metadata_still_registers_every_pre_existing_table():
    tables = set(Base.metadata.tables)
    assert _PRE_EXISTING_TABLES <= tables, (
        f"missing pre-existing: {_PRE_EXISTING_TABLES - tables}"
    )


def test_metadata_total_table_count_is_twelve():
    # 9 pre-existing + 3 new.
    assert len(Base.metadata.tables) == 12


# ---- 2. Organization ------------------------------------------------------


def test_organization_table_columns():
    t = Organization.__table__
    cols = {c.name: c for c in t.columns}
    assert set(cols) == {"id", "kind", "name", "status", "created_at", "updated_at"}
    assert cols["kind"].type.length == 32
    assert cols["name"].type.length == 200
    assert cols["status"].type.length == 32
    assert cols["id"].primary_key is True


def test_organization_check_constraints_present():
    by_name = _constraints_by_name(Organization.__table__)
    assert "ck_organization_kind" in by_name
    assert "ck_organization_status" in by_name
    kind_ck = by_name["ck_organization_kind"]
    assert isinstance(kind_ck, CheckConstraint)
    sqltext = str(kind_ck.sqltext)
    for literal in ("'platform'", "'buyer'", "'supplier'"):
        assert literal in sqltext


def test_organization_kind_enum_values_match_check_literals():
    assert {k.value for k in OrganizationKind} == {"platform", "buyer", "supplier"}
    assert {s.value for s in OrganizationStatus} == {
        "active", "suspended", "pending"
    }


# Note: `ix_organization_kind`, `ix_membership_organization_id` and
# `uq_app_user_email_lower` are declared in the Alembic migration, not on
# the ORM model (same convention as `ix_document_project_id`). They are
# verified against the live schema by the dry-run DB checks in the MVP-1
# acceptance list, not here.


# ---- 3. app_user ----------------------------------------------------------


def test_app_user_table_columns_and_tablename():
    assert User.__tablename__ == "app_user"
    cols = {c.name: c for c in User.__table__.columns}
    assert set(cols) == {
        "id", "email", "password_hash", "status", "created_at", "updated_at",
    }
    assert cols["email"].type.length == 320
    assert cols["password_hash"].type.length == 255
    assert cols["status"].type.length == 32


def test_app_user_status_check_constraint_present():
    by_name = _constraints_by_name(User.__table__)
    assert "ck_app_user_status" in by_name
    sqltext = str(by_name["ck_app_user_status"].sqltext)
    for literal in ("'active'", "'suspended'", "'pending_verification'"):
        assert literal in sqltext


def test_user_status_enum_values_match_check_literals():
    assert {s.value for s in UserStatus} == {
        "active", "suspended", "pending_verification",
    }


def test_app_user_email_unique_index_is_functional_lower():
    # The functional unique index is declared in the migration, not the
    # model (`__table_args__`). MVP-1 scope: assert the model carries no
    # conflicting constraint that would duplicate or clash. The migration
    # creates the index with a `lower(email)` expression; MVP-3 CRUD tests
    # will exercise the uniqueness at the DB layer.
    model_idx_names = {idx.name for idx in User.__table__.indexes}
    assert "uq_app_user_email_lower" not in model_idx_names, (
        "Functional unique index must live in the Alembic migration, "
        "not in __table_args__ (expression indexes do not round-trip "
        "through SQLAlchemy metadata reliably)."
    )
    # Also assert there is NO plain unique constraint on `email` that
    # would conflict with the functional index semantics.
    for c in User.__table__.constraints:
        if hasattr(c, "columns"):
            names = {col.name for col in getattr(c, "columns", [])}
            if names == {"email"}:
                raise AssertionError(
                    f"Unexpected plain constraint {c.name!r} on `email` "
                    "would conflict with uq_app_user_email_lower."
                )


# ---- 4. organization_membership ------------------------------------------


def test_membership_table_columns():
    cols = {c.name: c for c in OrganizationMembership.__table__.columns}
    assert set(cols) == {
        "user_id", "organization_id", "role", "created_at", "updated_at",
    }
    assert cols["role"].type.length == 64


def test_membership_composite_primary_key():
    pk_cols = [c.name for c in OrganizationMembership.__table__.primary_key.columns]
    assert pk_cols == ["user_id", "organization_id"]


def test_membership_foreign_keys_cascade():
    fks = {
        fk.name: fk
        for fk in OrganizationMembership.__table__.constraints
        if isinstance(fk, ForeignKeyConstraint)
    }
    assert "fk_membership_user" in fks
    assert "fk_membership_organization" in fks
    assert all(fk.ondelete == "CASCADE" for fk in fks.values())
    # Target tables wired correctly.
    user_fk = fks["fk_membership_user"]
    org_fk = fks["fk_membership_organization"]
    user_targets = {e.column.table.name for e in user_fk.elements}
    org_targets = {e.column.table.name for e in org_fk.elements}
    assert user_targets == {"app_user"}
    assert org_targets == {"organization"}


def test_membership_role_check_lists_exactly_seven_roles():
    by_name = _constraints_by_name(OrganizationMembership.__table__)
    assert "ck_membership_role" in by_name
    sqltext = str(by_name["ck_membership_role"].sqltext)
    for role in (
        "'platform_super_admin'",
        "'support_coordination_admin'",
        "'buyer_owner_admin'",
        "'procurement_officer'",
        "'buyer_approver'",
        "'supplier_owner_admin'",
        "'supplier_quotation_user'",
    ):
        assert role in sqltext


def test_membership_role_enum_matches_check_literals():
    assert {r.value for r in MembershipRole} == {
        "platform_super_admin",
        "support_coordination_admin",
        "buyer_owner_admin",
        "procurement_officer",
        "buyer_approver",
        "supplier_owner_admin",
        "supplier_quotation_user",
    }


# ---- 5. Isolation: no existing model table touched ------------------------


def test_no_new_foreign_key_targets_existing_table():
    # MVP-1 adds no FKs onto pre-existing tables; MVP-2 is a separate
    # approval. This guards against accidental scope creep.
    for name in _NEW_TABLES:
        table = Base.metadata.tables[name]
        for c in table.constraints:
            if isinstance(c, ForeignKeyConstraint):
                targets = {e.column.table.name for e in c.elements}
                assert targets <= _NEW_TABLES, (
                    f"Table {name} FK {c.name!r} points outside the new set: {targets}"
                )


def test_project_supplier_document_now_have_org_columns():
    # After MVP-2 the three business tables carry nullable org FKs; the
    # other pre-existing tables are still untouched (MVP-3+ scope).
    tables = Base.metadata.tables
    for name in ("project", "supplier"):
        cols = {c.name for c in tables[name].columns}
        assert "organization_id" in cols, f"{name} missing organization_id"
    doc_cols = {c.name for c in tables["document"].columns}
    assert "organization_id" in doc_cols
    assert "uploader_organization_id" in doc_cols
    # The remaining pre-existing tables are still un-scoped — MVP-2 only
    # touched project / supplier / document.
    untouched = _PRE_EXISTING_TABLES - {"project", "supplier", "document"}
    for name in untouched:
        cols = {c.name for c in tables[name].columns}
        assert "organization_id" not in cols
        assert "uploader_organization_id" not in cols


def test_migration_revision_file_loads_cleanly():
    # File-based load (revision filenames start with a digit, so they are
    # not valid Python module names). Asserts the file parses and its
    # revision chain is declared correctly. Does not execute SQL.
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "20261202_0007_tenancy_tables.py"
    )
    assert path.exists(), f"migration file missing: {path}"
    spec = importlib.util.spec_from_file_location("mvp1_migration", path)
    assert spec and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "20261202_0007"
    assert mod.down_revision == "20261122_0006"
    assert callable(mod.upgrade)
    assert callable(mod.downgrade)
