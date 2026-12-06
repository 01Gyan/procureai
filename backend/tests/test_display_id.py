"""Global Entity Display IDs — pure/DB-free tests.

The allocator is exercised with a fake Connection that models a native
PostgreSQL sequence (atomic per-name counter). No real database is touched;
everything here runs under the sentinel DATABASE_URL.
"""

from __future__ import annotations

import datetime as dt
import re
import types
import uuid

import pytest

from app.models.document import Document
from app.models.organization import Organization
from app.models.project import Project
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.project import ProjectRead
from app.services.display_id import (
    DISPLAY_ID_ENTITIES,
    DisplayIdError,
    allocate_display_id,
    assign_display_id,
    format_display_id,
)


# ---- fake sequence-backed connection -------------------------------------


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class _FakeConn:
    """Models one atomic global counter per sequence name (like nextval)."""

    def __init__(self):
        self.counters: dict[str, int] = {}
        self.statements: list[str] = []

    def execute(self, statement, *args):
        sql = str(statement)
        self.statements.append(sql)
        m = re.search(r"nextval\('([^']+)'\)", sql)
        assert m, f"allocator must call nextval(), got: {sql}"
        name = m.group(1)
        self.counters[name] = self.counters.get(name, 0) + 1
        return _Result(self.counters[name])


# ---- formatting ----------------------------------------------------------


def test_format_prefix_and_zero_padding():
    assert format_display_id("ORG", 1) == "ORG-0001"
    assert format_display_id("PRJ", 42) == "PRJ-0042"


def test_format_grows_past_four_digits():
    assert format_display_id("DOC", 12345) == "DOC-12345"


@pytest.mark.parametrize("prefix,number", [("", 1), ("ORG", 0), ("ORG", -5)])
def test_format_rejects_invalid(prefix, number):
    with pytest.raises(DisplayIdError):
        format_display_id(prefix, number)


# ---- entity registry -----------------------------------------------------


def test_every_core_entity_has_a_distinct_prefix_and_sequence():
    assert set(DISPLAY_ID_ENTITIES) == {
        "organization", "app_user", "project", "supplier", "document"
    }
    prefixes = [p for p, _ in DISPLAY_ID_ENTITIES.values()]
    sequences = [s for _, s in DISPLAY_ID_ENTITIES.values()]
    assert prefixes == ["ORG", "USR", "PRJ", "SUP", "DOC"]
    assert len(set(prefixes)) == 5 and len(set(sequences)) == 5  # all independent


# ---- allocation ----------------------------------------------------------


def test_allocation_uses_nextval_never_max():
    conn = _FakeConn()
    allocate_display_id(conn, "organization")
    sql = conn.statements[-1].lower()
    assert "nextval" in sql and "max(" not in sql


def test_sequential_allocation_is_monotonic_and_unique():
    conn = _FakeConn()
    ids = [allocate_display_id(conn, "organization") for _ in range(5)]
    assert ids == ["ORG-0001", "ORG-0002", "ORG-0003", "ORG-0004", "ORG-0005"]
    assert len(set(ids)) == 5  # duplicate prevention


def test_sequences_are_independent_per_entity_type():
    conn = _FakeConn()
    assert allocate_display_id(conn, "organization") == "ORG-0001"
    assert allocate_display_id(conn, "project") == "PRJ-0001"  # own counter
    assert allocate_display_id(conn, "organization") == "ORG-0002"
    assert allocate_display_id(conn, "supplier") == "SUP-0001"


def test_numbering_is_global_not_per_tenant():
    # The allocator takes only (connection, table) — there is no org/tenant
    # parameter, so numbering cannot be scoped per tenant. Interleaving
    # "different tenants" draws from the one global organization counter.
    conn = _FakeConn()
    tenant_a_first = allocate_display_id(conn, "organization")
    tenant_b_second = allocate_display_id(conn, "organization")
    tenant_a_third = allocate_display_id(conn, "organization")
    assert [tenant_a_first, tenant_b_second, tenant_a_third] == [
        "ORG-0001", "ORG-0002", "ORG-0003"
    ]


def test_unknown_table_raises():
    with pytest.raises(DisplayIdError):
        allocate_display_id(_FakeConn(), "boq_item")


# ---- before_insert hook --------------------------------------------------


def test_hook_allocates_when_absent():
    conn = _FakeConn()
    target = types.SimpleNamespace(__tablename__="project", display_id=None)
    assign_display_id(None, conn, target)
    assert target.display_id == "PRJ-0001"


def test_hook_never_overwrites_an_existing_id():
    conn = _FakeConn()
    target = types.SimpleNamespace(__tablename__="project", display_id="PRJ-0099")
    assign_display_id(None, conn, target)
    assert target.display_id == "PRJ-0099"  # untouched
    assert conn.statements == []  # no sequence drawn


# ---- immutability + UUID preservation ------------------------------------


@pytest.mark.parametrize("model", [Organization, User, Project, Supplier, Document])
def test_uuid_primary_key_is_preserved_alongside_display_id(model):
    cols = model.__table__.c
    assert cols["id"].primary_key is True        # UUID PK unchanged
    assert "display_id" in cols
    assert cols["display_id"].primary_key is False  # separate, non-key


def test_display_id_is_immutable_once_set():
    org = Organization()
    org.display_id = "ORG-0001"          # first assignment allowed
    assert org.display_id == "ORG-0001"
    org.display_id = "ORG-0001"          # idempotent re-set allowed
    with pytest.raises(ValueError):
        org.display_id = "ORG-0002"      # reassignment rejected
    with pytest.raises(ValueError):
        org.display_id = None            # clearing a set id rejected


# ---- API response compatibility ------------------------------------------


def _project_obj(**over):
    base = dict(
        id=uuid.uuid4(), display_id="PRJ-0007", name="Tender",
        description=None, status="draft",
        created_at=dt.datetime.now(dt.timezone.utc),
        updated_at=dt.datetime.now(dt.timezone.utc),
    )
    base.update(over)
    return types.SimpleNamespace(**base)


def test_read_schema_exposes_display_id():
    r = ProjectRead.model_validate(_project_obj())
    assert r.display_id == "PRJ-0007" and isinstance(r.id, uuid.UUID)


def test_read_schema_defaults_display_id_for_legacy_rows():
    obj = _project_obj()
    del obj.display_id  # legacy row: attribute absent
    r = ProjectRead.model_validate(obj)
    assert r.display_id is None  # backward compatible, never errors


# ---- backfill planner (pure, no DB) --------------------------------------


def _row(n: int, created: str, display_id: str | None = None):
    return types.SimpleNamespace(
        id=uuid.UUID(int=n),
        created_at=dt.datetime.fromisoformat(created),
        display_id=display_id,
    )


def test_backfill_skips_already_stamped_rows():
    from scripts.backfill_display_ids import plan_backfill

    rows = [
        _row(1, "2024-01-01T00:00:00", display_id="ORG-0001"),  # keep
        _row(2, "2024-02-01T00:00:00"),                          # needs id
    ]
    pending = plan_backfill(rows)
    assert [r.id.int for r in pending] == [2]  # stamped row never revisited


def test_backfill_orders_by_created_at_then_id():
    from scripts.backfill_display_ids import plan_backfill

    rows = [
        _row(3, "2024-03-01T00:00:00"),
        _row(1, "2024-01-01T00:00:00"),
        _row(2, "2024-01-01T00:00:00"),  # same timestamp as id=1 -> id tiebreak
    ]
    pending = plan_backfill(rows)
    assert [r.id.int for r in pending] == [1, 2, 3]  # deterministic creation order
