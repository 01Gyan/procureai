"""Load structured attributes from the synthetic dataset into the DB.

Used by tests and ad-hoc scripts. Not an API endpoint — attribute extraction
from free-text specifications is a separate, future task; the synthetic
dataset carries the structured form we need for SpecCheck validation now.

The envelope on both tables is identical:
    {"attributes": {name: value, ...}, "mandatory": [name, ...]}
On the quote side `mandatory` is always an empty list.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.document import Document, DocumentType
from app.models.quote_item import QuoteItem


class SeedValidationError(Exception):
    """Raised when BOQ mapping cannot be safely resolved; nothing is written."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class SeedOutcome:
    boq_updated: int
    quote_updated: int
    warnings: list[str] = field(default_factory=list)


def _validate_boq_mapping(
    boq_rows: list[BoqItem], boq_file_data: dict,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Non-empty errors must abort the write."""
    errors: list[str] = []
    warnings: list[str] = []
    entries = boq_file_data.get("entries") or []
    file_line_nos: list[int] = []
    for i, e in enumerate(entries):
        try:
            file_line_nos.append(int(e["boq_line_no"]))
        except (KeyError, TypeError, ValueError):
            errors.append(f"malformed_boq_entry_at_index:{i}")
    # Duplicates in the source file are always an error.
    seen: set[int] = set()
    duplicates: set[int] = set()
    for n in file_line_nos:
        if n in seen:
            duplicates.add(n)
        seen.add(n)
    if duplicates:
        errors.append(f"duplicate_boq_line_no_in_file:{sorted(duplicates)}")
    db_line_nos = {r.line_no for r in boq_rows}
    missing_in_file = sorted(db_line_nos - set(file_line_nos))
    if missing_in_file:
        errors.append(f"missing_file_entry_for_boq_lines:{missing_in_file}")
    extra_in_file = sorted(set(file_line_nos) - db_line_nos)
    if extra_in_file:
        # Extras aren't a safety issue — surface for review but proceed.
        warnings.append(f"file_has_unused_boq_entries:{extra_in_file}")
    return errors, warnings


def _resolve_quote_scope(
    db: Session, project_id,
    source_document_id: uuid.UUID | None,
    quote_item_ids: Iterable[uuid.UUID] | None,
) -> tuple[set[uuid.UUID] | None, list[str]]:
    """Return (allowed_quote_item_ids, errors).

    ``None`` means "no restriction" (legacy behaviour — every QuoteItem in the
    project is eligible). An empty set is a HARD scope that excludes every
    row; the caller writes nothing. Any error in resolving the scope is
    returned as a ``SeedValidationError`` payload — nothing is written when
    the scope cannot be resolved safely.
    """
    errors: list[str] = []
    if source_document_id is None and quote_item_ids is None:
        return None, errors

    allowed: set[uuid.UUID] = set()

    if source_document_id is not None:
        doc = db.get(Document, source_document_id)
        if doc is None:
            errors.append(f"unknown_quotation_document:{source_document_id}")
        elif doc.project_id != project_id:
            errors.append(
                f"document_not_in_project:{source_document_id}"
            )
        elif doc.type.lower() not in {
            DocumentType.QUOTATION.value, DocumentType.RFQ.value,
        }:
            errors.append(
                f"not_a_quotation_document:{source_document_id}:type={doc.type}"
            )
        else:
            rows = db.scalars(
                select(QuoteItem.id).where(
                    QuoteItem.project_id == project_id,
                    QuoteItem.source_document_id == source_document_id,
                )
            ).all()
            allowed.update(rows)

    if quote_item_ids is not None:
        asked = {uuid.UUID(str(q)) for q in quote_item_ids}
        if not asked:
            errors.append("quote_item_ids_cannot_be_empty_if_provided")
        else:
            existing = set(db.scalars(
                select(QuoteItem.id).where(
                    QuoteItem.project_id == project_id,
                    QuoteItem.id.in_(asked),
                )
            ).all())
            missing = asked - existing
            if missing:
                errors.append(
                    "unknown_or_cross_project_quote_item_ids:"
                    + ",".join(str(x) for x in sorted(missing))
                )
            if source_document_id is None:
                allowed = existing
            else:
                # Intersection: the row must be in the named document AND in
                # the explicit id list, so the caller cannot accidentally
                # reach into another document via the id list.
                allowed = allowed & existing
    return allowed, errors


def seed_project_attributes(
    db: Session, project_id, boq_file: Path, quote_file: Path,
    *,
    source_document_id: uuid.UUID | None = None,
    quote_item_ids: Iterable[uuid.UUID] | None = None,
) -> SeedOutcome:
    """Validated + idempotent seed. Raises ``SeedValidationError`` on any
    unsafe BOQ mapping (missing, duplicate, malformed) or unresolvable quote
    scope (unknown document, cross-project id, empty explicit id list)
    without writing.

    Writes are limited to ``BoqItem.attributes`` and ``QuoteItem.attributes``.
    Nothing else is touched — ``item_match``, ``review``, ``compliance_check``
    rows are preserved. Rerunning the seeder on the same project + source
    files is idempotent (same final state, no row proliferation).

    The optional ``source_document_id`` / ``quote_item_ids`` arguments scope
    the DATASHEET (quote-side) write to a specific quotation document or an
    explicit QuoteItem id list. They are intentionally orthogonal to the BOQ
    seed, which always covers every BOQ row in the project. When both scope
    arguments are given the write targets the intersection. When neither is
    given the legacy prefix-match behaviour is preserved (backwards
    compatible for existing callers).
    """
    boq_rows = list(db.scalars(
        select(BoqItem).where(BoqItem.project_id == project_id)
    ).all())
    boq_data = json.loads(Path(boq_file).read_text(encoding="utf-8"))
    errors, warnings = _validate_boq_mapping(boq_rows, boq_data)

    allowed_quote_ids, scope_errors = _resolve_quote_scope(
        db, project_id, source_document_id, quote_item_ids,
    )
    errors.extend(scope_errors)
    if errors:
        raise SeedValidationError(errors)

    boq_updated = seed_boq_attributes_from_file(db, project_id, boq_file)
    quote_updated = seed_quote_attributes_from_file(
        db, project_id, quote_file, allowed_quote_ids=allowed_quote_ids,
    )
    return SeedOutcome(
        boq_updated=boq_updated,
        quote_updated=quote_updated,
        warnings=warnings,
    )


def seed_boq_attributes_from_file(
    db: Session, project_id, file_path: Path,
) -> int:
    data = json.loads(Path(file_path).read_text(encoding="utf-8"))
    by_line_no = {int(e["boq_line_no"]): e for e in data["entries"]}
    rows = db.scalars(
        select(BoqItem).where(BoqItem.project_id == project_id)
    ).all()
    updated = 0
    for row in rows:
        entry = by_line_no.get(row.line_no)
        if not entry:
            continue
        row.attributes = {
            "attributes": entry.get("attributes", {}),
            "mandatory": entry.get("mandatory", []),
        }
        updated += 1
    db.flush()
    return updated


def seed_quote_attributes_from_file(
    db: Session, project_id, file_path: Path,
    *,
    allowed_quote_ids: set[uuid.UUID] | None = None,
) -> int:
    """Stamp quote-side attributes from a JSON datasheet file.

    ``allowed_quote_ids``:
      * ``None`` → legacy prefix-match over every QuoteItem in the project
        (backward compatible for callers that don't scope their seed).
      * non-empty set → restrict writes to those QuoteItem ids only; every
        other row — even one whose ``quotation_ref`` matches a file entry —
        is left alone. The caller is responsible for giving an id set that
        belongs to the project.
      * empty set → no row is a candidate; returns 0 without writing.
    """
    data = json.loads(Path(file_path).read_text(encoding="utf-8"))
    entries = data["entries"]
    rows = db.scalars(
        select(QuoteItem).where(QuoteItem.project_id == project_id)
    ).all()
    updated = 0
    for row in rows:
        if not row.quotation_ref:
            continue
        if allowed_quote_ids is not None and row.id not in allowed_quote_ids:
            continue
        # The datasheets.json's quotation_ref carries a trailing " L<n>" the
        # parser does not keep; match on the header prefix plus line number.
        for e in entries:
            full_ref = e.get("quotation_ref") or ""
            if (
                full_ref.startswith(row.quotation_ref)
                and int(e.get("quote_line_no", -1)) == row.line_no
            ):
                row.attributes = {
                    "attributes": e.get("attributes", {}),
                    "mandatory": [],
                }
                updated += 1
                break
    db.flush()
    return updated
