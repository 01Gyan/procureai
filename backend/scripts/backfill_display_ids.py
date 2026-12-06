"""Backfill global display IDs for pre-existing rows (ORG-/USR-/PRJ-/SUP-/DOC-).

Stamps ``display_id`` on rows left NULL by migration ``20261208_0014`` — the
legacy rows that existed before the column was added. New rows inserted after
the migration already carry an allocated ID, so they are skipped.

Guarantees:
  * UUID primary keys and every foreign-key relationship are untouched — only
    the previously-NULL ``display_id`` column is written.
  * A row that already holds a non-NULL ``display_id`` is NEVER overwritten.
  * IDs come from the same global PostgreSQL sequences the app uses
    (``app.services.display_id.allocate_display_id``), so no duplicate can be
    minted and numbering stays global per entity type.
  * Rows are stamped in deterministic creation order — ``(created_at, id)`` —
    so the assigned numbers follow creation time. ``created_at`` is NOT NULL
    (server-defaulted) on every covered table, so ordering is always reliable;
    rows sharing an exact ``created_at`` are tie-broken by ``id`` (reported).

OPERATIONAL ORDER (recommended): apply migration 0014 with the app STOPPED,
run this backfill (sequences are then at 1, so legacy rows stamp ORG-0001…
in creation order), then start the app so live inserts continue from there.
Running it against a live system is safe (IDs stay unique and global) but then
legacy numbers trail the live ones.

Dry-run by default: prints what WOULD be stamped and commits nothing. Pass
``--apply`` to write. Safety-gated exactly like the other operator scripts —
the production name ``procureai`` is hard-blocked, ``--confirm-target-db`` and
an exact ``--expected-database`` are required.

NOTE: per the current task's restrictions this script has NOT been executed
against any database.

Example (dry-run against a disposable DB):

    DATABASE_URL="postgresql+psycopg://u@127.0.0.1:5544/procureai_t31_dryrun" \\
      python -m scripts.backfill_display_ids \\
        --confirm-target-db --expected-database procureai_t31_dryrun
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from typing import Sequence

from sqlalchemy import create_engine, make_url, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Document, Organization, Project, Supplier, User
from app.services.display_id import DISPLAY_ID_ENTITIES, allocate_display_id
from scripts.seed_platform_admin import SafetyGateError, apply_safety_gates

# model class per covered table, in a stable order.
_MODELS = [Organization, User, Project, Supplier, Document]


def plan_backfill(rows: Sequence[object]) -> list[object]:
    """Pure: the rows that still need a display_id, in deterministic order.

    Rows already carrying a non-NULL display_id are dropped (never overwritten);
    the rest are ordered by (created_at, id) so numbering follows creation time.
    """
    pending = [r for r in rows if getattr(r, "display_id", None) is None]
    pending.sort(key=lambda r: (r.created_at, str(r.id)))
    return pending


@dataclass
class EntityReport:
    table: str
    total: int = 0
    already_stamped: int = 0
    stamped: int = 0
    tie_groups: int = 0  # groups of >1 row sharing an exact created_at
    samples: list[str] = field(default_factory=list)


def _count_ties(pending: Sequence[object]) -> int:
    seen: dict[object, int] = {}
    for r in pending:
        seen[r.created_at] = seen.get(r.created_at, 0) + 1
    return sum(1 for n in seen.values() if n > 1)


def run_backfill(db: Session, *, apply: bool) -> list[EntityReport]:
    """Stamp every covered entity. Commits only when ``apply`` is True."""
    reports: list[EntityReport] = []
    for model in _MODELS:
        table = model.__tablename__
        rows = list(db.scalars(select(model)).all())
        pending = plan_backfill(rows)
        rep = EntityReport(
            table=table,
            total=len(rows),
            already_stamped=len(rows) - len(pending),
            tie_groups=_count_ties(pending),
        )
        for row in pending:
            value = allocate_display_id(db.connection(), table)
            row.display_id = value
            if len(rep.samples) < 3:
                rep.samples.append(value)
            rep.stamped += 1
        reports.append(rep)

    if apply:
        db.commit()
    else:
        db.rollback()
    return reports


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="backfill_display_ids",
        description="Backfill global display IDs onto legacy rows (dry-run by default).",
    )
    parser.add_argument("--confirm-target-db", action="store_true", required=True)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--expected-host", default=None)
    parser.add_argument("--expected-port", type=int, default=None)
    parser.add_argument(
        "--apply", action="store_true",
        help="Commit the stamps. Omitted = dry-run (rolls back).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    url = make_url(get_settings().database_url)
    try:
        apply_safety_gates(args, url)
    except SafetyGateError as exc:
        print(f"SAFETY GATE: {exc}", file=sys.stderr)
        return 2

    engine = create_engine(url)
    with Session(engine) as db:
        reports = run_backfill(db, apply=args.apply)

    mode = "APPLIED" if args.apply else "DRY-RUN (nothing written)"
    print(f"display-id backfill — {mode}")
    for r in reports:
        tie = f", {r.tie_groups} created_at tie-group(s) ordered by id" if r.tie_groups else ""
        sample = f" e.g. {', '.join(r.samples)}" if r.samples else ""
        print(
            f"  {DISPLAY_ID_ENTITIES[r.table][0]} {r.table}: "
            f"{r.total} rows, {r.already_stamped} already had an id, "
            f"{r.stamped} stamped{sample}{tie}"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
