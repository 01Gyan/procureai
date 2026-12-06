"""Tests for ``scripts/export_backfill_templates.py``.

Every test runs inside the shared ``db_session`` SAVEPOINT fixture
against the T31 disposable dryrun DB — nothing persists, the original
``procureai`` database is never touched. The script itself must not
mutate the DB, which several tests explicitly assert.
"""

from __future__ import annotations

import csv
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from scripts import export_backfill_templates as mod
from scripts.backfill_organization_ids import (  # header-shape lock
    load_documents_csv,
    load_projects_csv,
    load_suppliers_csv,
)
from scripts.seed_platform_admin import SafetyGateError


# --- Row seeders ----------------------------------------------------------

def _seed_org(db: Session) -> uuid.UUID:
    oid = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO organization (id, kind, name, status, "
            "created_at, updated_at) "
            "VALUES (:id, 'buyer', :name, 'active', NOW(), NOW())"
        ),
        {"id": oid, "name": f"export-{oid}"},
    )
    db.flush()
    return oid


def _insert_project(db: Session, org: uuid.UUID | None) -> uuid.UUID:
    pid = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO project (id, name, status, organization_id, "
            "created_at, updated_at) "
            "VALUES (:id, :n, 'draft', :o, NOW(), NOW())"
        ),
        {"id": pid, "n": f"p-{pid}", "o": org},
    )
    db.flush()
    return pid


def _insert_supplier(db: Session, org: uuid.UUID | None) -> uuid.UUID:
    sid = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO supplier (id, name, organization_id, "
            "created_at, updated_at) "
            "VALUES (:id, :n, :o, NOW(), NOW())"
        ),
        {"id": sid, "n": f"s-{sid}", "o": org},
    )
    db.flush()
    return sid


def _insert_document(
    db: Session,
    project_id: uuid.UUID,
    org: uuid.UUID | None,
    uploader_org: uuid.UUID | None,
) -> uuid.UUID:
    did = uuid.uuid4()
    db.execute(
        text(
            "INSERT INTO document (id, project_id, type, filename, "
            "storage_ref, parse_status, organization_id, "
            "uploader_organization_id, created_at, updated_at) "
            "VALUES (:id, :pid, 'boq', 'f.pdf', 'ref', 'pending', "
            ":o, :uo, NOW(), NOW())"
        ),
        {"id": did, "pid": project_id, "o": org, "uo": uploader_org},
    )
    db.flush()
    return did


def _clear(db: Session) -> None:
    for tbl in (
        "review", "anomaly_flag", "compliance_check", "item_match",
        "quote_item", "boq_item", "document", "project", "supplier",
    ):
        db.execute(text(f"DELETE FROM {tbl}"))
    db.flush()


def _read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        rows = list(reader)
    return rows[0], rows[1:]


# --- Tests ---------------------------------------------------------------


def test_count_nulls_matches_each_column_independently(
    db_session: Session,
):
    _clear(db_session)
    org = _seed_org(db_session)
    # 2 null projects, 1 stamped
    _insert_project(db_session, None)
    _insert_project(db_session, None)
    stamped_pid = _insert_project(db_session, org)
    # 1 null supplier
    _insert_supplier(db_session, None)
    # docs: (None, None) and (org, None) — org null on 1 row, uploader null on 2
    _insert_document(db_session, stamped_pid, None, None)
    _insert_document(db_session, stamped_pid, org, None)

    counts = mod._count_nulls(db_session)
    assert counts == {
        "project.organization_id": 2,
        "supplier.organization_id": 1,
        "document.organization_id": 1,
        "document.uploader_organization_id": 2,
    }


def test_run_export_zero_null_rows_writes_header_only(
    db_session: Session, tmp_path: Path,
):
    _clear(db_session)
    org = _seed_org(db_session)
    pid = _insert_project(db_session, org)
    _insert_supplier(db_session, org)
    _insert_document(db_session, pid, org, org)

    out = tmp_path / "templates"
    report = mod.run_export(db_session, out_dir=out)

    assert report.null_counts == {
        "project.organization_id": 0,
        "supplier.organization_id": 0,
        "document.organization_id": 0,
        "document.uploader_organization_id": 0,
    }
    assert report.rows_written == {"projects": 0, "suppliers": 0, "documents": 0}

    for name in ("projects.csv", "suppliers.csv", "documents.csv"):
        header, rows = _read_csv(out / name)
        assert rows == []
        assert header  # headers always present


def test_run_export_lists_each_null_row_with_blank_org_cells(
    db_session: Session, tmp_path: Path,
):
    _clear(db_session)
    org = _seed_org(db_session)
    null_p1 = _insert_project(db_session, None)
    null_p2 = _insert_project(db_session, None)
    _insert_project(db_session, org)  # must NOT appear
    null_s = _insert_supplier(db_session, None)
    _insert_supplier(db_session, org)
    both_null = _insert_document(db_session, null_p1, None, None)
    only_uploader = _insert_document(db_session, null_p1, org, None)
    only_owner = _insert_document(db_session, null_p1, None, org)
    _insert_document(db_session, null_p1, org, org)  # must NOT appear

    out = tmp_path / "templates"
    report = mod.run_export(db_session, out_dir=out)

    # --- projects.csv ------------------------------------------------
    header, rows = _read_csv(out / "projects.csv")
    assert header == ["project_id", "organization_id"]
    got_ids = sorted(r[0] for r in rows)
    assert got_ids == sorted([str(null_p1), str(null_p2)])
    # org cell is blank for every exported row
    for r in rows:
        assert r[1] == ""

    # --- suppliers.csv -----------------------------------------------
    header, rows = _read_csv(out / "suppliers.csv")
    assert header == ["supplier_id", "organization_id"]
    assert [r[0] for r in rows] == [str(null_s)]
    assert rows[0][1] == ""

    # --- documents.csv (any NULL column -> included; both cells blank) --
    header, rows = _read_csv(out / "documents.csv")
    assert header == [
        "document_id", "organization_id", "uploader_organization_id",
    ]
    got_ids = sorted(r[0] for r in rows)
    assert got_ids == sorted(
        [str(both_null), str(only_uploader), str(only_owner)]
    )
    for r in rows:
        assert r[1] == "" and r[2] == ""

    assert report.rows_written == {
        "projects": 2, "suppliers": 1, "documents": 3,
    }


def test_run_export_output_is_backfill_loader_compatible(
    db_session: Session, tmp_path: Path,
):
    """The three CSV loaders in the backfill script must parse the
    export's headers without raising. (Blank cells still fail the
    backfill loader's UUID check — that is the operator's TODO —
    so we strip rows before feeding them in.)"""
    _clear(db_session)
    _insert_project(db_session, None)
    _insert_supplier(db_session, None)
    pid = _insert_project(db_session, None)
    _insert_document(db_session, pid, None, None)

    out = tmp_path / "templates"
    mod.run_export(db_session, out_dir=out)

    # Rewrite each CSV with only the header row, so the backfill
    # loaders see a valid-headers-but-empty file and return {}.
    for name in ("projects.csv", "suppliers.csv", "documents.csv"):
        header, _ = _read_csv(out / name)
        (out / name).write_text(
            ",".join(header) + "\n", encoding="utf-8",
        )

    assert load_projects_csv(out / "projects.csv") == {}
    assert load_suppliers_csv(out / "suppliers.csv") == {}
    assert load_documents_csv(out / "documents.csv") == {}


def test_run_export_does_not_mutate_the_database(
    db_session: Session, tmp_path: Path, monkeypatch,
):
    """Export must never commit or flush writes — if it did, the
    rows we insert here would be altered. We additionally patch
    ``db_session.commit`` to detect any accidental commit call."""
    _clear(db_session)
    org = _seed_org(db_session)
    p_null = _insert_project(db_session, None)
    p_stamped = _insert_project(db_session, org)

    commits: list = []
    orig_commit = db_session.commit
    monkeypatch.setattr(
        db_session, "commit",
        lambda *a, **k: (commits.append(1), orig_commit(*a, **k))[1],
    )

    mod.run_export(db_session, out_dir=tmp_path / "out")

    # organization_id on the null row is still NULL;
    # organization_id on the stamped row is unchanged.
    db_session.expire_all()
    row_null = db_session.execute(
        text("SELECT organization_id FROM project WHERE id = :id"),
        {"id": p_null},
    ).scalar_one()
    row_stamped = db_session.execute(
        text("SELECT organization_id FROM project WHERE id = :id"),
        {"id": p_stamped},
    ).scalar_one()
    assert row_null is None
    assert row_stamped == org
    assert commits == []  # never committed


def test_header_lines_match_backfill_loader_vocabulary_verbatim():
    """A rename in the backfill script would silently break templates.
    Lock the three header lists byte-for-byte."""
    assert mod._PROJECTS_HEADER == ["project_id", "organization_id"]
    assert mod._SUPPLIERS_HEADER == ["supplier_id", "organization_id"]
    assert mod._DOCUMENTS_HEADER == [
        "document_id", "organization_id", "uploader_organization_id",
    ]


def test_safety_gates_reject_production_db(tmp_path: Path, monkeypatch):
    """The production DB name ``procureai`` is hard-refused."""
    from app.config import Settings

    monkeypatch.setattr(
        mod, "get_settings",
        lambda: Settings(
            database_url=(
                "postgresql+psycopg://x:y@127.0.0.1:5432/procureai"
            ),
        ),
    )
    with pytest.raises(SafetyGateError):
        mod.main([
            "--confirm-target-db",
            "--expected-database", "procureai",
            "--out-dir", str(tmp_path / "out"),
        ])


def test_cli_requires_confirm_target_db_flag(tmp_path: Path):
    """argparse makes ``--confirm-target-db`` mandatory."""
    with pytest.raises(SystemExit):
        mod.main([
            "--expected-database", "procureai_t31_dryrun",
            "--out-dir", str(tmp_path / "out"),
        ])


# --- End-to-end integration ----------------------------------------------


def test_integration_mixed_null_rows_end_to_end(
    db_session: Session, tmp_path: Path, monkeypatch,
):
    """One scenario, every exit the task names in one place:

    * mixed NULL / stamped rows across all three tables;
    * all four NULL counts reported correctly;
    * each CSV lists the exact id set with blank org cells;
    * never commits;
    * the inserted rows are invisible to a *fresh* engine connection
      opened outside this test's SAVEPOINT — proving they roll back.
    """
    from app.db.session import get_engine  # local import: engine is lazy

    _clear(db_session)
    org = _seed_org(db_session)

    # projects: 3 null, 1 stamped
    null_p_ids = {_insert_project(db_session, None) for _ in range(3)}
    stamped_p = _insert_project(db_session, org)

    # suppliers: 2 null, 1 stamped
    null_s_ids = {_insert_supplier(db_session, None) for _ in range(2)}
    _insert_supplier(db_session, org)

    # documents: cover every NULL permutation except both-stamped-excluded
    doc_both_null = _insert_document(db_session, stamped_p, None, None)
    doc_owner_null = _insert_document(db_session, stamped_p, None, org)
    doc_uploader_null = _insert_document(db_session, stamped_p, org, None)
    doc_fully_stamped = _insert_document(db_session, stamped_p, org, org)
    included_doc_ids = {doc_both_null, doc_owner_null, doc_uploader_null}

    # Detect any accidental commit.
    commits: list = []
    orig_commit = db_session.commit
    monkeypatch.setattr(
        db_session, "commit",
        lambda *a, **k: (commits.append(1), orig_commit(*a, **k))[1],
    )

    out = tmp_path / "integration_export"
    report = mod.run_export(db_session, out_dir=out)

    # --- NULL counts match the seeded truth exactly ------------------
    assert report.null_counts == {
        "project.organization_id": 3,                 # 3 null projects
        "supplier.organization_id": 2,                # 2 null suppliers
        "document.organization_id": 2,                # both_null + owner_null
        "document.uploader_organization_id": 2,       # both_null + uploader_null
    }
    assert report.rows_written == {
        "projects": 3, "suppliers": 2, "documents": 3,
    }

    # --- Projects CSV: ids match + blank org column -----------------
    header, rows = _read_csv(out / "projects.csv")
    assert header == ["project_id", "organization_id"]
    assert sorted(r[0] for r in rows) == sorted(str(x) for x in null_p_ids)
    assert str(stamped_p) not in {r[0] for r in rows}
    for r in rows:
        assert r[1] == ""

    # --- Suppliers CSV ------------------------------------------------
    header, rows = _read_csv(out / "suppliers.csv")
    assert header == ["supplier_id", "organization_id"]
    assert sorted(r[0] for r in rows) == sorted(str(x) for x in null_s_ids)
    for r in rows:
        assert r[1] == ""

    # --- Documents CSV: 3 included, fully-stamped excluded -----------
    header, rows = _read_csv(out / "documents.csv")
    assert header == [
        "document_id", "organization_id", "uploader_organization_id",
    ]
    exported_doc_ids = {r[0] for r in rows}
    assert exported_doc_ids == {str(x) for x in included_doc_ids}
    assert str(doc_fully_stamped) not in exported_doc_ids
    for r in rows:
        assert r[1] == "" and r[2] == ""

    # --- No commit happened ------------------------------------------
    assert commits == []

    # --- Rollback invariant: the inserted ids are invisible outside
    # the test's SAVEPOINT. Open a brand-new engine connection (with
    # its own transaction) and confirm it sees none of them. If the
    # script had committed, these rows would show up.
    with get_engine().connect() as fresh_conn:
        for table, ids in (
            ("project", null_p_ids | {stamped_p}),
            ("supplier", null_s_ids),
            ("document", included_doc_ids | {doc_fully_stamped}),
        ):
            got = fresh_conn.execute(
                text(f"SELECT COUNT(*) FROM {table} "
                     f"WHERE id = ANY(:ids)"),
                {"ids": [str(i) for i in ids]},
            ).scalar_one()
            assert got == 0, (
                f"{table}: {got} of the test's inserted rows are visible "
                "to a fresh connection — the script must not commit"
            )
