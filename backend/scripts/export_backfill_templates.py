"""Export CSV templates listing the ids of rows still missing an
``organization_id`` (or ``uploader_organization_id`` on document).

Phase 3.6e-07 Step 3 (T31 MVP-3). Generates three CSV files whose
headers match exactly what ``scripts.backfill_organization_ids``
consumes:

* ``projects.csv``   -> ``project_id,organization_id``
* ``suppliers.csv``  -> ``supplier_id,organization_id``
* ``documents.csv``  -> ``document_id,organization_id,uploader_organization_id``

Every row of every template holds **only the id** from the database;
the ``organization_id`` / ``uploader_organization_id`` cells are left
blank. The operator fills them in from a business-ownership decision
and runs the backfill — this script never guesses ownership and never
mutates the database.

Row inclusion rules:

* ``project``  -> included when ``organization_id IS NULL``.
* ``supplier`` -> included when ``organization_id IS NULL``.
* ``document`` -> included when **either** ``organization_id`` or
  ``uploader_organization_id`` is NULL. Both cells are left blank —
  the operator must spell out both columns in the backfill CSV even
  when only one was NULL (the backfill treats an already-stamped
  column as a skip).

Safety: reuses ``apply_safety_gates`` from ``seed_platform_admin`` so
the production ``procureai`` database can never be targeted and the
operator must spell out ``--expected-database``. The session is opened
but never written to; the script explicitly rolls back at teardown.

Run:
    python -m scripts.export_backfill_templates \\
        --confirm-target-db \\
        --expected-database procureai_t31_dryrun \\
        --expected-host 127.0.0.1 \\
        --expected-port 5544 \\
        --out-dir  tmp/backfill_templates
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Sequence

from sqlalchemy import or_, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import SessionLocal
from app.models.document import Document
from app.models.project import Project
from app.models.supplier import Supplier
from scripts.seed_platform_admin import SafetyGateError, apply_safety_gates


# Headers must match scripts.backfill_organization_ids verbatim.
_PROJECTS_HEADER = ["project_id", "organization_id"]
_SUPPLIERS_HEADER = ["supplier_id", "organization_id"]
_DOCUMENTS_HEADER = [
    "document_id", "organization_id", "uploader_organization_id",
]


# ---------------------------------------------------------------------------
# Report type
# ---------------------------------------------------------------------------


@dataclass
class ExportReport:
    # Matches the four-key shape of backfill_organization_ids' NULL
    # counting so the operator reads one vocabulary across both scripts.
    null_counts: dict[str, int] = field(default_factory=dict)
    rows_written: dict[str, int] = field(default_factory=dict)
    files_written: dict[str, str] = field(default_factory=dict)

    def to_jsonable(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Pure core: run_export(db, out_dir)
# ---------------------------------------------------------------------------


def _count_nulls(db: Session) -> dict[str, int]:
    return {
        "project.organization_id": db.query(Project)
            .filter(Project.organization_id.is_(None)).count(),
        "supplier.organization_id": db.query(Supplier)
            .filter(Supplier.organization_id.is_(None)).count(),
        "document.organization_id": db.query(Document)
            .filter(Document.organization_id.is_(None)).count(),
        "document.uploader_organization_id": db.query(Document)
            .filter(Document.uploader_organization_id.is_(None)).count(),
    }


def _write_csv(
    path: Path, header: Sequence[str], id_rows: Sequence[str],
) -> int:
    # utf-8 (no BOM); backfill loaders accept both utf-8 and utf-8-sig.
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        for rid in id_rows:
            # Only the id column is populated; the org columns are blank.
            writer.writerow([rid] + [""] * (len(header) - 1))
    return len(id_rows)


def run_export(db: Session, *, out_dir: Path) -> ExportReport:
    """Query ids with NULL ownership columns and write the templates.

    Pure of DB writes — only reads. The caller still owns the session.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    projects = [
        str(pid)
        for pid in db.scalars(
            select(Project.id)
            .where(Project.organization_id.is_(None))
            .order_by(Project.id)
        ).all()
    ]
    suppliers = [
        str(sid)
        for sid in db.scalars(
            select(Supplier.id)
            .where(Supplier.organization_id.is_(None))
            .order_by(Supplier.id)
        ).all()
    ]
    documents = [
        str(did)
        for did in db.scalars(
            select(Document.id)
            .where(or_(
                Document.organization_id.is_(None),
                Document.uploader_organization_id.is_(None),
            ))
            .order_by(Document.id)
        ).all()
    ]

    projects_path = out_dir / "projects.csv"
    suppliers_path = out_dir / "suppliers.csv"
    documents_path = out_dir / "documents.csv"

    report = ExportReport()
    report.null_counts = _count_nulls(db)
    report.rows_written = {
        "projects": _write_csv(projects_path, _PROJECTS_HEADER, projects),
        "suppliers": _write_csv(suppliers_path, _SUPPLIERS_HEADER, suppliers),
        "documents": _write_csv(documents_path, _DOCUMENTS_HEADER, documents),
    }
    report.files_written = {
        "projects": str(projects_path),
        "suppliers": str(suppliers_path),
        "documents": str(documents_path),
    }
    return report


# ---------------------------------------------------------------------------
# Report printer
# ---------------------------------------------------------------------------


def _print_report(report: ExportReport, stream) -> None:
    print("Backfill-template export — NO database mutation", file=stream)
    print("  NULL counts:", file=stream)
    for col, n in report.null_counts.items():
        print(f"    {col:<40} {n}", file=stream)
    print("  Rows written:", file=stream)
    for table, n in report.rows_written.items():
        print(
            f"    {table:<12} {n:<6} -> {report.files_written[table]}",
            file=stream,
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="export_backfill_templates",
        description=(
            "Write CSV templates listing the ids of project / supplier / "
            "document rows whose organization_id (or document "
            "uploader_organization_id) is still NULL. Headers match "
            "scripts.backfill_organization_ids verbatim."
        ),
    )
    # Same safety-gate contract as the backfill script.
    parser.add_argument(
        "--confirm-target-db", action="store_true", required=True,
    )
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-host", default=None)
    parser.add_argument("--expected-port", type=int, default=None)

    parser.add_argument(
        "--out-dir", type=Path, required=True,
        help="Directory to write projects.csv, suppliers.csv, documents.csv.",
    )
    parser.add_argument(
        "--report-json", type=Path, default=None,
        help="Optional path to persist the JSON export report.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.database_url:
        raise SafetyGateError("DATABASE_URL is empty")
    url = make_url(settings.database_url)
    apply_safety_gates(args, url)

    db = SessionLocal()
    try:
        report = run_export(db, out_dir=args.out_dir)
    except Exception as exc:
        db.rollback()
        print(
            f"error: export failed ({type(exc).__name__}: {exc}); "
            "no files guaranteed",
            file=sys.stderr,
        )
        return 1
    finally:
        # Defence in depth: the function does not write, but a future
        # editor adding a stray flush could.
        db.rollback()
        db.close()

    _print_report(report, sys.stdout)
    if args.report_json is not None:
        args.report_json.write_text(
            json.dumps(report.to_jsonable(), indent=2), encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SafetyGateError as exc:
        print(f"refusing to run: {exc.message}", file=sys.stderr)
        sys.exit(exc.code or 2)
