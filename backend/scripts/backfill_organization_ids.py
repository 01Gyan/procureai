"""Backfill tenant ownership columns from operator-supplied CSV mappings.

Phase 3.6e-07 Step 1 (T31 MVP-3). Stamps:

* ``project.organization_id``
* ``supplier.organization_id``
* ``document.organization_id``
* ``document.uploader_organization_id``

Never guesses: every stamp comes from a CSV row an operator wrote. The
script runs in **dry-run** mode by default; ``--apply`` commits.

CSV formats (header row required; blank cells rejected):

* ``--projects-csv``   -> ``project_id,organization_id``
* ``--suppliers-csv``  -> ``supplier_id,organization_id``
* ``--documents-csv``  -> ``document_id,organization_id,uploader_organization_id``

Safety: reuses ``apply_safety_gates`` from ``seed_platform_admin`` so
``procureai`` can never be targeted and the operator must spell out
``--expected-database``. All writes happen in one transaction — any
error rolls everything back.

What the script will NOT do:

* create organizations, users or memberships;
* overwrite a column that is already non-NULL (that row is reported as
  a *conflict* when the CSV value differs, or as *skipped* when equal);
* infer mappings from supplier name, project ownership, uploader
  identity, document.project_id, or anything else — one row per CSV
  entry, no implicit anything.

Run (dry-run, the default — prints the report, rolls back):
    python -m scripts.backfill_organization_ids \\
        --confirm-target-db \\
        --expected-database procureai_t31_dryrun \\
        --expected-host 127.0.0.1 \\
        --expected-port 5544 \\
        --projects-csv  tmp/projects.csv \\
        --suppliers-csv tmp/suppliers.csv \\
        --documents-csv tmp/documents.csv

Add ``--apply`` to commit; ``--report-json <path>`` to persist the
structured report.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SessionLocal
from app.models.document import Document
from app.models.organization import Organization
from app.models.project import Project
from app.models.supplier import Supplier
from scripts.seed_platform_admin import SafetyGateError, apply_safety_gates


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class BackfillError(Exception):
    """Bad CSV, duplicate row ids, or other operator-facing failure."""


# ---------------------------------------------------------------------------
# Report types
# ---------------------------------------------------------------------------


@dataclass
class TableReport:
    """Per-table outcome. All counts are ints; lists hold string UUIDs."""

    before_null: int = 0
    after_null: int = 0
    rows_updated: int = 0
    rows_skipped_already_set: int = 0  # already non-NULL and matches CSV
    missing_in_db: list[str] = field(default_factory=list)  # CSV id not in DB
    conflicts: list[dict[str, str]] = field(default_factory=list)  # existing != CSV

    def to_jsonable(self) -> dict:
        return asdict(self)


@dataclass
class BackfillReport:
    applied: bool
    projects: TableReport = field(default_factory=TableReport)
    suppliers: TableReport = field(default_factory=TableReport)
    documents_org: TableReport = field(default_factory=TableReport)
    documents_uploader: TableReport = field(default_factory=TableReport)
    unknown_organization_ids: list[str] = field(default_factory=list)

    def to_jsonable(self) -> dict:
        return {
            "applied": self.applied,
            "projects": self.projects.to_jsonable(),
            "suppliers": self.suppliers.to_jsonable(),
            "documents_org": self.documents_org.to_jsonable(),
            "documents_uploader": self.documents_uploader.to_jsonable(),
            "unknown_organization_ids": self.unknown_organization_ids,
        }

    def has_blocking_errors(self) -> bool:
        if self.unknown_organization_ids:
            return True
        for t in (self.projects, self.suppliers,
                  self.documents_org, self.documents_uploader):
            if t.conflicts or t.missing_in_db:
                return True
        return False


# ---------------------------------------------------------------------------
# CSV loaders
# ---------------------------------------------------------------------------


def _parse_uuid(raw: str, field_name: str, row_no: int) -> uuid.UUID:
    cleaned = (raw or "").strip()
    if not cleaned:
        raise BackfillError(f"row {row_no}: {field_name} is empty")
    try:
        return uuid.UUID(cleaned)
    except ValueError as exc:
        raise BackfillError(
            f"row {row_no}: {field_name} {cleaned!r} is not a UUID"
        ) from exc


def _require_headers(
    reader: csv.DictReader, expected: Sequence[str], source: str,
) -> None:
    missing = [h for h in expected if h not in (reader.fieldnames or ())]
    if missing:
        raise BackfillError(
            f"{source}: missing required column(s) {missing}; "
            f"expected header {list(expected)}"
        )


def load_projects_csv(path: Path) -> dict[uuid.UUID, uuid.UUID]:
    """``project_id -> organization_id``. Duplicate project_id → error."""
    mapping: dict[uuid.UUID, uuid.UUID] = {}
    # utf-8-sig so an Excel-exported CSV (UTF-8 BOM) does not make the
    # first header look like ﻿project_id.
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        _require_headers(reader, ["project_id", "organization_id"], str(path))
        for i, row in enumerate(reader, start=2):
            pid = _parse_uuid(row["project_id"], "project_id", i)
            oid = _parse_uuid(row["organization_id"], "organization_id", i)
            if pid in mapping:
                raise BackfillError(
                    f"{path}: duplicate project_id {pid} at row {i}"
                )
            mapping[pid] = oid
    return mapping


def load_suppliers_csv(path: Path) -> dict[uuid.UUID, uuid.UUID]:
    mapping: dict[uuid.UUID, uuid.UUID] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        _require_headers(reader, ["supplier_id", "organization_id"], str(path))
        for i, row in enumerate(reader, start=2):
            sid = _parse_uuid(row["supplier_id"], "supplier_id", i)
            oid = _parse_uuid(row["organization_id"], "organization_id", i)
            if sid in mapping:
                raise BackfillError(
                    f"{path}: duplicate supplier_id {sid} at row {i}"
                )
            mapping[sid] = oid
    return mapping


def load_documents_csv(
    path: Path,
) -> dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]]:
    """``document_id -> (owner_org, uploader_org)``."""
    mapping: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        _require_headers(
            reader,
            ["document_id", "organization_id", "uploader_organization_id"],
            str(path),
        )
        for i, row in enumerate(reader, start=2):
            did = _parse_uuid(row["document_id"], "document_id", i)
            oid = _parse_uuid(row["organization_id"], "organization_id", i)
            uid = _parse_uuid(
                row["uploader_organization_id"],
                "uploader_organization_id", i,
            )
            if did in mapping:
                raise BackfillError(
                    f"{path}: duplicate document_id {did} at row {i}"
                )
            mapping[did] = (oid, uid)
    return mapping


# ---------------------------------------------------------------------------
# Pure core: run_backfill(db, …)
# ---------------------------------------------------------------------------


def _collect_org_ids(
    projects: dict[uuid.UUID, uuid.UUID],
    suppliers: dict[uuid.UUID, uuid.UUID],
    documents: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]],
) -> set[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    ids.update(projects.values())
    ids.update(suppliers.values())
    for owner, uploader in documents.values():
        ids.add(owner)
        ids.add(uploader)
    return ids


def _stamp_single_column(
    db: Session,
    model: type,
    mapping: dict[uuid.UUID, uuid.UUID],
    column_name: str,
) -> TableReport:
    report = TableReport()
    # Before-null count for this column.
    col = getattr(model, column_name)
    report.before_null = (
        db.query(model).filter(col.is_(None)).count()
    )
    if not mapping:
        report.after_null = report.before_null
        return report

    rows = db.scalars(
        select(model).where(model.id.in_(list(mapping.keys())))
    ).all()
    by_id = {r.id: r for r in rows}

    for row_id, target_org in mapping.items():
        row = by_id.get(row_id)
        if row is None:
            report.missing_in_db.append(str(row_id))
            continue
        current = getattr(row, column_name)
        if current is None:
            setattr(row, column_name, target_org)
            report.rows_updated += 1
        elif current == target_org:
            report.rows_skipped_already_set += 1
        else:
            report.conflicts.append({
                "id": str(row_id),
                "existing_organization_id": str(current),
                "csv_organization_id": str(target_org),
            })
    db.flush()
    report.after_null = (
        db.query(model).filter(col.is_(None)).count()
    )
    return report


def _stamp_documents(
    db: Session,
    mapping: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]],
) -> tuple[TableReport, TableReport]:
    """Two reports share a single pass over the Document rows."""
    org_report = TableReport()
    uploader_report = TableReport()
    org_report.before_null = (
        db.query(Document).filter(Document.organization_id.is_(None)).count()
    )
    uploader_report.before_null = (
        db.query(Document)
        .filter(Document.uploader_organization_id.is_(None))
        .count()
    )
    if not mapping:
        org_report.after_null = org_report.before_null
        uploader_report.after_null = uploader_report.before_null
        return org_report, uploader_report

    rows = db.scalars(
        select(Document).where(Document.id.in_(list(mapping.keys())))
    ).all()
    by_id = {r.id: r for r in rows}

    for doc_id, (owner_org, uploader_org) in mapping.items():
        row = by_id.get(doc_id)
        if row is None:
            # One "missing" entry per missing document (not per column) — the
            # operator fix is the same.
            org_report.missing_in_db.append(str(doc_id))
            continue
        # organization_id
        if row.organization_id is None:
            row.organization_id = owner_org
            org_report.rows_updated += 1
        elif row.organization_id == owner_org:
            org_report.rows_skipped_already_set += 1
        else:
            org_report.conflicts.append({
                "id": str(doc_id),
                "existing_organization_id": str(row.organization_id),
                "csv_organization_id": str(owner_org),
            })
        # uploader_organization_id
        if row.uploader_organization_id is None:
            row.uploader_organization_id = uploader_org
            uploader_report.rows_updated += 1
        elif row.uploader_organization_id == uploader_org:
            uploader_report.rows_skipped_already_set += 1
        else:
            uploader_report.conflicts.append({
                "id": str(doc_id),
                "existing_organization_id": str(row.uploader_organization_id),
                "csv_organization_id": str(uploader_org),
            })
    db.flush()
    org_report.after_null = (
        db.query(Document).filter(Document.organization_id.is_(None)).count()
    )
    uploader_report.after_null = (
        db.query(Document)
        .filter(Document.uploader_organization_id.is_(None))
        .count()
    )
    return org_report, uploader_report


def run_backfill(
    db: Session,
    *,
    projects: dict[uuid.UUID, uuid.UUID] | None = None,
    suppliers: dict[uuid.UUID, uuid.UUID] | None = None,
    documents: dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]] | None = None,
    apply: bool,
) -> BackfillReport:
    """Stamp columns from the mappings; caller owns commit / rollback.

    Pure function: DOES NOT commit. The CLI commits on ``apply`` and
    rolls back on dry-run or on any raised exception.
    """
    projects = projects or {}
    suppliers = suppliers or {}
    documents = documents or {}

    report = BackfillReport(applied=apply)

    # --- Validate every referenced organization_id exists -------------
    org_ids_needed = _collect_org_ids(projects, suppliers, documents)
    if org_ids_needed:
        found = set(
            db.scalars(
                select(Organization.id).where(
                    Organization.id.in_(list(org_ids_needed))
                )
            ).all()
        )
        missing_orgs = sorted(str(oid) for oid in (org_ids_needed - found))
        if missing_orgs:
            report.unknown_organization_ids = missing_orgs
            # Do not stamp anything if any org is unknown — it would
            # leave the DB half-stamped under an operator typo.
            return report

    # --- Stamp each table ---------------------------------------------
    report.projects = _stamp_single_column(
        db, Project, projects, "organization_id",
    )
    report.suppliers = _stamp_single_column(
        db, Supplier, suppliers, "organization_id",
    )
    report.documents_org, report.documents_uploader = _stamp_documents(
        db, documents,
    )
    return report


# ---------------------------------------------------------------------------
# Report printer
# ---------------------------------------------------------------------------


def _print_report(report: BackfillReport, stream) -> None:
    def _line(label: str, tr: TableReport) -> None:
        print(
            f"  {label:<24} null before={tr.before_null:<6} "
            f"null after={tr.after_null:<6} "
            f"updated={tr.rows_updated:<5} "
            f"skipped_already_set={tr.rows_skipped_already_set:<5} "
            f"missing_in_db={len(tr.missing_in_db):<4} "
            f"conflicts={len(tr.conflicts)}",
            file=stream,
        )

    verb = "APPLIED" if report.applied else "DRY-RUN (no commit)"
    print(f"Backfill result: {verb}", file=stream)
    if report.unknown_organization_ids:
        print(
            f"  unknown_organization_ids (refusing to stamp): "
            f"{len(report.unknown_organization_ids)}",
            file=stream,
        )
        for oid in report.unknown_organization_ids:
            print(f"    - {oid}", file=stream)
        return

    _line("project.org", report.projects)
    _line("supplier.org", report.suppliers)
    _line("document.org", report.documents_org)
    _line("document.uploader_org", report.documents_uploader)

    def _dump_list(label: str, items: Iterable) -> None:
        items = list(items)
        if not items:
            return
        print(f"  {label} ({len(items)}):", file=stream)
        for x in items[:50]:
            print(f"    - {x}", file=stream)
        if len(items) > 50:
            print(f"    ... and {len(items) - 50} more", file=stream)

    for name, tr in (
        ("projects.missing_in_db", report.projects),
        ("projects.conflicts", report.projects),
        ("suppliers.missing_in_db", report.suppliers),
        ("suppliers.conflicts", report.suppliers),
        ("documents.missing_in_db", report.documents_org),
        ("documents_org.conflicts", report.documents_org),
        ("documents_uploader.conflicts", report.documents_uploader),
    ):
        if name.endswith(".missing_in_db"):
            _dump_list(name, tr.missing_in_db)
        else:
            _dump_list(name, tr.conflicts)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backfill_organization_ids",
        description=(
            "Backfill project.organization_id, supplier.organization_id, "
            "document.organization_id and document.uploader_organization_id "
            "from operator-supplied CSV mappings. Dry-run by default."
        ),
    )
    # Safety gates (same contract as scripts.seed_platform_admin).
    parser.add_argument("--confirm-target-db", action="store_true", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-host", default=None)
    parser.add_argument("--expected-port", type=int, default=None)

    parser.add_argument("--projects-csv", type=Path, default=None)
    parser.add_argument("--suppliers-csv", type=Path, default=None)
    parser.add_argument("--documents-csv", type=Path, default=None)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Commit the stamps. Without this flag the run is a dry-run.",
    )
    parser.add_argument(
        "--report-json",
        type=Path,
        default=None,
        help="Optional path to write the structured JSON report.",
    )
    return parser


def _load_csvs(args: argparse.Namespace) -> tuple[
    dict[uuid.UUID, uuid.UUID],
    dict[uuid.UUID, uuid.UUID],
    dict[uuid.UUID, tuple[uuid.UUID, uuid.UUID]],
]:
    projects = load_projects_csv(args.projects_csv) if args.projects_csv else {}
    suppliers = load_suppliers_csv(args.suppliers_csv) if args.suppliers_csv else {}
    documents = load_documents_csv(args.documents_csv) if args.documents_csv else {}
    if not (projects or suppliers or documents):
        raise BackfillError(
            "no CSV supplied — pass at least one of --projects-csv, "
            "--suppliers-csv, --documents-csv"
        )
    return projects, suppliers, documents


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.database_url:
        raise SafetyGateError("DATABASE_URL is empty")
    url = make_url(settings.database_url)
    apply_safety_gates(args, url)

    try:
        projects, suppliers, documents = _load_csvs(args)
    except BackfillError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        report = run_backfill(
            db,
            projects=projects,
            suppliers=suppliers,
            documents=documents,
            apply=args.apply,
        )
        if args.apply and not report.has_blocking_errors():
            db.commit()
        else:
            db.rollback()
            # report.applied reflects what was COMMITTED, not what was
            # requested — otherwise an operator rereading the persisted
            # JSON would see applied: true on a rolled-back run.
            report.applied = False
    except Exception as exc:
        db.rollback()
        print(
            f"error: backfill failed ({type(exc).__name__}); rolled back",
            file=sys.stderr,
        )
        return 1
    finally:
        db.close()

    _print_report(report, sys.stdout)
    if args.report_json is not None:
        args.report_json.write_text(
            json.dumps(report.to_jsonable(), indent=2), encoding="utf-8",
        )
    # Exit 1 when apply was requested but blocking errors stopped it.
    if args.apply and report.has_blocking_errors():
        print(
            "error: --apply requested but blocking errors found; "
            "nothing was committed",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SafetyGateError as exc:
        print(f"refusing to run: {exc.message}", file=sys.stderr)
        sys.exit(exc.code or 2)
