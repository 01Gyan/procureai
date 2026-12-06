"""T31 Phase 3.6e-07 Step 1 — backfill-tooling tests.

Exercises CSV loaders, the pure ``run_backfill`` core, and the CLI's
dry-run / apply paths via the SAVEPOINT-rolled-back ``db_session``
fixture. Never runs ``main()`` against a real connection; never writes
to the original ``procureai`` DB.
"""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.document import Document, DocumentType
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.project import Project
from app.models.supplier import Supplier
from scripts.backfill_organization_ids import (
    BackfillError,
    BackfillReport,
    _build_parser,
    load_documents_csv,
    load_projects_csv,
    load_suppliers_csv,
    run_backfill,
)
from scripts.seed_platform_admin import SafetyGateError, apply_safety_gates


_DRYRUN_URL = make_url(
    "postgresql+psycopg://dryrun@127.0.0.1:5544/procureai_t31_dryrun"
)


# ---------- helpers ---------------------------------------------------------


def _mk_org(db: Session, name: str = "buyer-1") -> Organization:
    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"{name}-{uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    db.flush()
    return org


def _mk_project(db: Session, *, org_id=None, name="P") -> Project:
    proj = Project(
        name=f"{name}-{uuid.uuid4()}", status="draft", organization_id=org_id,
    )
    db.add(proj)
    db.flush()
    return proj


def _mk_supplier(db: Session, *, org_id=None, name="S") -> Supplier:
    s = Supplier(name=f"{name}-{uuid.uuid4()}", organization_id=org_id)
    db.add(s)
    db.flush()
    return s


def _mk_document(
    db: Session, project: Project, *,
    organization_id=None, uploader_organization_id=None,
) -> Document:
    doc = Document(
        project_id=project.id,
        type=DocumentType.BOQ.value,
        filename=f"{uuid.uuid4()}.pdf",
        storage_ref="/dev/null",
        parse_status="pending",
        organization_id=organization_id,
        uploader_organization_id=uploader_organization_id,
    )
    db.add(doc)
    db.flush()
    return doc


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    path.write_text(
        ",".join(header) + "\n" + "\n".join(",".join(r) for r in rows) + "\n",
        encoding="utf-8",
    )
    return path


# ---------- CSV loaders -----------------------------------------------------


def test_load_projects_csv_happy(tmp_path: Path) -> None:
    pid = uuid.uuid4()
    oid = uuid.uuid4()
    csv_path = _write_csv(
        tmp_path / "p.csv",
        ["project_id", "organization_id"],
        [[str(pid), str(oid)]],
    )
    assert load_projects_csv(csv_path) == {pid: oid}


def test_load_projects_csv_missing_header(tmp_path: Path) -> None:
    csv_path = tmp_path / "p.csv"
    csv_path.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(BackfillError, match="missing required column"):
        load_projects_csv(csv_path)


def test_load_projects_csv_duplicate_id_rejected(tmp_path: Path) -> None:
    pid = uuid.uuid4()
    csv_path = _write_csv(
        tmp_path / "p.csv",
        ["project_id", "organization_id"],
        [[str(pid), str(uuid.uuid4())], [str(pid), str(uuid.uuid4())]],
    )
    with pytest.raises(BackfillError, match="duplicate project_id"):
        load_projects_csv(csv_path)


def test_load_projects_csv_blank_and_bad_uuid(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path / "p.csv",
        ["project_id", "organization_id"],
        [["", str(uuid.uuid4())]],
    )
    with pytest.raises(BackfillError, match="project_id is empty"):
        load_projects_csv(csv_path)

    csv_path = _write_csv(
        tmp_path / "p2.csv",
        ["project_id", "organization_id"],
        [["not-a-uuid", str(uuid.uuid4())]],
    )
    with pytest.raises(BackfillError, match="is not a UUID"):
        load_projects_csv(csv_path)


def test_load_documents_csv_requires_both_org_columns(tmp_path: Path) -> None:
    csv_path = tmp_path / "d.csv"
    csv_path.write_text(
        "document_id,organization_id\n"  # uploader column missing
        f"{uuid.uuid4()},{uuid.uuid4()}\n",
        encoding="utf-8",
    )
    with pytest.raises(BackfillError, match="uploader_organization_id"):
        load_documents_csv(csv_path)


def test_load_suppliers_csv_happy(tmp_path: Path) -> None:
    sid = uuid.uuid4()
    oid = uuid.uuid4()
    csv_path = _write_csv(
        tmp_path / "s.csv",
        ["supplier_id", "organization_id"],
        [[str(sid), str(oid)]],
    )
    assert load_suppliers_csv(csv_path) == {sid: oid}


# ---------- run_backfill: unknown-org gate ---------------------------------


def test_run_backfill_refuses_unknown_organization(db_session: Session) -> None:
    proj = _mk_project(db_session)  # organization_id NULL
    phantom = uuid.uuid4()
    report = run_backfill(
        db_session,
        projects={proj.id: phantom},
        apply=False,
    )
    assert report.unknown_organization_ids == [str(phantom)]
    # No stamping attempted at all when an org id is unknown.
    assert report.projects.rows_updated == 0
    assert report.has_blocking_errors() is True
    # Row still NULL.
    db_session.expire_all()
    assert db_session.get(Project, proj.id).organization_id is None


# ---------- run_backfill: happy path ---------------------------------------


def test_run_backfill_dry_run_stamps_in_memory_then_caller_rolls_back(
    db_session: Session,
) -> None:
    org = _mk_org(db_session)
    proj = _mk_project(db_session)
    sup = _mk_supplier(db_session)
    doc = _mk_document(db_session, proj)

    report = run_backfill(
        db_session,
        projects={proj.id: org.id},
        suppliers={sup.id: org.id},
        documents={doc.id: (org.id, org.id)},
        apply=False,
    )

    assert report.applied is False
    assert report.projects.rows_updated == 1
    assert report.suppliers.rows_updated == 1
    assert report.documents_org.rows_updated == 1
    assert report.documents_uploader.rows_updated == 1
    assert report.projects.before_null >= 1
    assert report.projects.after_null == report.projects.before_null - 1
    assert not report.has_blocking_errors()
    # The pure function stamps in memory; it's the CLI (not the function)
    # that decides commit vs rollback on dry-run.
    assert db_session.get(Project, proj.id).organization_id == org.id


def test_run_backfill_handles_empty_mapping(db_session: Session) -> None:
    """No CSV supplied per table → only before/after NULL counts filled."""
    report = run_backfill(db_session, apply=False)
    assert report.projects.rows_updated == 0
    assert report.projects.before_null == report.projects.after_null
    assert not report.has_blocking_errors()


# ---------- run_backfill: conflict + missing + skip-already-set ------------


def test_run_backfill_reports_conflicts_missing_and_skips(
    db_session: Session,
) -> None:
    org_a = _mk_org(db_session, "A")
    org_b = _mk_org(db_session, "B")

    already_set_matching = _mk_project(db_session, org_id=org_a.id)
    already_set_conflict = _mk_project(db_session, org_id=org_a.id)
    to_stamp = _mk_project(db_session)  # NULL
    missing_id = uuid.uuid4()  # not in DB

    report = run_backfill(
        db_session,
        projects={
            already_set_matching.id: org_a.id,  # skip
            already_set_conflict.id: org_b.id,  # conflict
            to_stamp.id: org_a.id,              # stamp
            missing_id: org_a.id,               # missing_in_db
        },
        apply=False,
    )

    assert report.projects.rows_updated == 1
    assert report.projects.rows_skipped_already_set == 1
    assert report.projects.missing_in_db == [str(missing_id)]
    assert len(report.projects.conflicts) == 1
    c = report.projects.conflicts[0]
    assert c["id"] == str(already_set_conflict.id)
    assert c["existing_organization_id"] == str(org_a.id)
    assert c["csv_organization_id"] == str(org_b.id)
    assert report.has_blocking_errors() is True


def test_run_backfill_document_columns_tracked_independently(
    db_session: Session,
) -> None:
    """A document where only one of the two org columns is already set
    must count skip/conflict for that column and still stamp the other."""
    org_a = _mk_org(db_session, "A")
    org_b = _mk_org(db_session, "B")
    proj = _mk_project(db_session, org_id=org_a.id)
    # organization_id already = org_a; uploader_organization_id still NULL.
    doc = _mk_document(db_session, proj, organization_id=org_a.id)

    report = run_backfill(
        db_session,
        documents={doc.id: (org_a.id, org_b.id)},  # owner match, uploader new
        apply=False,
    )

    assert report.documents_org.rows_updated == 0
    assert report.documents_org.rows_skipped_already_set == 1
    assert report.documents_org.conflicts == []
    assert report.documents_uploader.rows_updated == 1
    assert report.documents_uploader.conflicts == []
    assert not report.has_blocking_errors()


# ---------- Rollback-on-error -----------------------------------------------


def test_run_backfill_exception_propagates_without_committing(
    db_session: Session, monkeypatch,
) -> None:
    """The pure function must never commit. When a downstream pass
    raises, the exception propagates to the caller, which owns
    rollback (the CLI does this; the SAVEPOINT fixture does it here)."""
    org = _mk_org(db_session)
    proj = _mk_project(db_session)

    from scripts import backfill_organization_ids as mod

    commits: list[int] = []
    monkeypatch.setattr(db_session, "commit", lambda: commits.append(1))

    def _boom(*_a, **_kw):
        raise RuntimeError("simulated failure in documents pass")

    monkeypatch.setattr(mod, "_stamp_documents", _boom)

    with pytest.raises(RuntimeError, match="simulated failure"):
        run_backfill(
            db_session,
            projects={proj.id: org.id},
            documents={uuid.uuid4(): (org.id, org.id)},
            apply=True,  # even with apply=True the function never commits
        )

    assert commits == [], "run_backfill must never call db.commit()"


# ---------- CLI safety gates (via apply_safety_gates helper) ---------------


def _args(**kwargs) -> argparse.Namespace:
    base = dict(
        confirm_target_db=True,
        expected_database="procureai_t31_dryrun",
        expected_host="127.0.0.1",
        expected_port=5544,
        projects_csv=None,
        suppliers_csv=None,
        documents_csv=None,
        apply=False,
        report_json=None,
    )
    base.update(kwargs)
    return argparse.Namespace(**base)


def test_safety_gates_accept_procureai_under_single_db_policy() -> None:
    # The backfill script inherits apply_safety_gates from seed_platform_admin.
    # Under the single-DB policy `procureai` is allowed; the OTHER gates
    # (host, port, expected-database mismatch, --confirm-target-db) still
    # fire — covered by the sibling tests in this file.
    from scripts.seed_platform_admin import _HARD_BLOCKED_DB_NAMES

    assert "procureai" not in _HARD_BLOCKED_DB_NAMES
    url = make_url("postgresql+psycopg://x@127.0.0.1:5433/procureai")
    apply_safety_gates(
        _args(expected_database="procureai",
              expected_host="127.0.0.1", expected_port=5433),
        url,
    )  # must not raise


def test_safety_gates_accept_dryrun_db() -> None:
    apply_safety_gates(_args(), _DRYRUN_URL)  # no exception


def test_cli_parser_rejects_without_confirm_target_db() -> None:
    parser = _build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([
            "--expected-database", "procureai_t31_dryrun",
        ])


# ---------- Review-pass regressions ----------------------------------------


def test_csv_loaders_strip_utf8_bom(tmp_path: Path) -> None:
    """Excel exports UTF-8 CSVs with a BOM. The loader must not confuse
    the first header with \\ufeff<name>."""
    pid, oid = uuid.uuid4(), uuid.uuid4()
    p = tmp_path / "p.csv"
    p.write_bytes(
        b"\xef\xbb\xbfproject_id,organization_id\n"
        + f"{pid},{oid}\n".encode("utf-8")
    )
    assert load_projects_csv(p) == {pid: oid}

    sid = uuid.uuid4()
    s = tmp_path / "s.csv"
    s.write_bytes(
        b"\xef\xbb\xbfsupplier_id,organization_id\n"
        + f"{sid},{oid}\n".encode("utf-8")
    )
    assert load_suppliers_csv(s) == {sid: oid}

    did = uuid.uuid4()
    d = tmp_path / "d.csv"
    d.write_bytes(
        b"\xef\xbb\xbfdocument_id,organization_id,uploader_organization_id\n"
        + f"{did},{oid},{oid}\n".encode("utf-8")
    )
    assert load_documents_csv(d) == {did: (oid, oid)}


def test_main_apply_with_blocking_errors_rolls_back_and_report_is_not_applied(
    tmp_path: Path, monkeypatch, db_session: Session,
) -> None:
    """--apply + a conflict row → rollback, exit 1, persisted JSON says
    applied: false. The pre-fix bug left applied: true in the JSON."""
    from scripts import backfill_organization_ids as mod

    org_a = _mk_org(db_session, "A")
    org_b = _mk_org(db_session, "B")
    conflicting = _mk_project(db_session, org_id=org_a.id)
    to_stamp = _mk_project(db_session)  # NULL

    # Route main's SessionLocal() through the test's SAVEPOINT session,
    # and neutralise its commit so we can't accidentally flush data to the
    # dryrun DB past the fixture's rollback boundary.
    monkeypatch.setattr(mod, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(db_session, "commit", lambda: None)
    monkeypatch.setattr(db_session, "close", lambda: None)

    class _S:
        database_url = "postgresql+psycopg://x@127.0.0.1:5544/procureai_t31_dryrun"
    monkeypatch.setattr(mod, "get_settings", lambda: _S())

    pcsv = tmp_path / "p.csv"
    pcsv.write_text(
        "project_id,organization_id\n"
        f"{conflicting.id},{org_b.id}\n"  # conflict
        f"{to_stamp.id},{org_a.id}\n",    # would stamp, but blocked
        encoding="utf-8",
    )
    report_json = tmp_path / "report.json"

    rc = mod.main([
        "--confirm-target-db",
        "--expected-database", "procureai_t31_dryrun",
        "--expected-host", "127.0.0.1",
        "--expected-port", "5544",
        "--projects-csv", str(pcsv),
        "--apply",
        "--report-json", str(report_json),
    ])
    assert rc == 1
    body = json.loads(report_json.read_text(encoding="utf-8"))
    assert body["applied"] is False, (
        "--apply blocked by conflicts must not record applied:true"
    )
    assert body["projects"]["conflicts"], "conflict must be surfaced"
