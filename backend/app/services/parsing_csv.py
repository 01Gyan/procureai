"""CSV BOQ extraction.

Stdlib-only (``csv`` + ``io``). Reuses the header-alias matcher from
``parsing_excel`` so a single alias table covers both formats. UTF-8 and
UTF-8-with-BOM are both accepted (``utf-8-sig`` transparently drops the BOM).

Priced-row criterion matches the Excel parser:
  * Sl.No. cell parses as a positive integer.
  * Estimated-Rate cell parses as a positive Decimal.
  * Description cell is non-empty text.
Rows that fail any check are skipped — same conservative stance as elsewhere.
"""

from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

from app.services.parsing import ParseBoqResult, ParsedBoqItem, ParseError
from app.services.parsing_excel import _match_header_label


# --- Public entry points --------------------------------------------------


def extract_csv_metadata(path: Path) -> dict[str, Any]:
    """Minimal metadata extraction so ``/documents/{id}/extract`` can mark a
    CSV upload as parsed without doing a full row-by-row read."""
    rows = _read_rows(path)
    return {
        "format": "csv",
        "encoding": "utf-8-sig",
        "row_count": len(rows),
        "max_col_count": max((len(r) for r in rows), default=0),
    }


def parse_boq_csv(path: Path, original_filename: str = "") -> ParseBoqResult:
    """Parse a BOQ CSV. Header row discovered by scanning the first 30 rows
    for a row with ≥3 recognised header labels. Column mapping is by header
    label (case-insensitive, whitespace-collapsed, prefix-match via
    ``_match_header_label``). Never invents missing data."""
    if path.suffix.lower() != ".csv":
        raise ParseError(f"unsupported_csv_extension:{path.suffix}")

    try:
        rows = _read_rows(path)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    if not rows:
        return ParseBoqResult(items=[], doc_warnings=["empty_csv"])

    header_row_idx, headers = _find_header_row(rows, limit=30)
    if header_row_idx is None or not headers:
        return ParseBoqResult(
            items=[], doc_warnings=["unsupported_boq_layout:no_header_row"],
        )

    required = ("sl", "desc", "qty", "unit", "estimated_rate")
    missing = [h for h in required if h not in headers]
    if missing:
        return ParseBoqResult(
            items=[],
            doc_warnings=[f"unsupported_boq_layout:missing_header_columns:{','.join(missing)}"],
        )

    return _extract_priced_rows(
        original_filename=original_filename or path.name,
        headers=headers,
        rows=rows,
        header_row_idx=header_row_idx,
    )


# --- Internals -------------------------------------------------------------


def _read_rows(path: Path) -> list[list[str]]:
    """Read a CSV using ``utf-8-sig`` (handles BOM transparently). Dialect
    sniffing is left to csv.reader's default (comma + double-quote), which
    covers the Excel-exported case without a fragile Sniffer heuristic."""
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        return [[(cell or "").strip() for cell in row] for row in reader]


def _find_header_row(
    rows: list[list[str]], limit: int = 30,
) -> tuple[int | None, dict[str, int]]:
    """Return (row index, headers dict). ``headers`` maps canonical name →
    0-based column index. Returns (None, {}) if no header row is found."""
    for i, row in enumerate(rows[:limit]):
        mapping: dict[str, int] = {}
        for col_idx, value in enumerate(row):
            if not value:
                continue
            canonical = _match_header_label(value)
            if canonical and canonical not in mapping:
                mapping[canonical] = col_idx
        if len(mapping) >= 3:
            return i, mapping
    return None, {}


def _try_number(text: str) -> Decimal | None:
    """Parse a cell that might be ``"1,234.50"`` / ``"10"`` / ``"10.00"``.
    Strips thousands commas. Returns None on any failure."""
    if text is None:
        return None
    s = str(text).strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except (InvalidOperation, ValueError):
        return None


def _extract_priced_rows(
    original_filename: str,
    headers: dict[str, int],
    rows: list[list[str]],
    header_row_idx: int,
) -> ParseBoqResult:
    doc_warnings: list[str] = []
    data_rows = rows[header_row_idx + 1:]

    def letter(col_idx: int) -> str:
        return get_column_letter(col_idx + 1)

    header_letters = {k: letter(v) for k, v in headers.items()}
    header_names = {k: rows[header_row_idx][v] for k, v in headers.items()}

    items: list[ParsedBoqItem] = []
    priced_counter = 0
    skipped_parent = 0

    for row_offset, row in enumerate(data_rows, start=1):
        # Preserve the original (1-based) CSV row number including the header.
        csv_row = header_row_idx + 1 + row_offset
        if not any(cell for cell in row):
            continue  # blank spacer row

        def cell_at(key: str) -> str:
            idx = headers.get(key)
            if idx is None or idx >= len(row):
                return ""
            return row[idx]

        sl_text = cell_at("sl")
        desc_text = cell_at("desc")
        est_text = cell_at("estimated_rate")

        sl_num = _try_number(sl_text)
        est_num = _try_number(est_text)
        has_desc = bool(desc_text and not desc_text.replace(".", "").replace("-", "").isdigit())

        # Priced-row criterion.
        if sl_num is None or sl_num <= 0:
            continue
        if est_num is None or est_num <= 0:
            if has_desc:
                skipped_parent += 1
            continue
        if not has_desc:
            continue

        priced_counter += 1
        qty_num = _try_number(cell_at("qty"))
        unit_text = cell_at("unit") or None
        code_text = cell_at("code") if "code" in headers else ""
        total_num = _try_number(cell_at("total_amount")) if "total_amount" in headers else None

        row_warnings: list[str] = []
        if qty_num is None:
            row_warnings.append("missing_quantity" if not cell_at("qty") else f"non_numeric_quantity:{cell_at('qty')}")
        if not unit_text:
            row_warnings.append("missing_unit")

        cells_ref: dict[str, str] = {
            "description": f"{header_letters['desc']}{csv_row}",
            "quantity": f"{header_letters['qty']}{csv_row}",
            "unit": f"{header_letters['unit']}{csv_row}",
            "estimated_rate": f"{header_letters['estimated_rate']}{csv_row}",
        }
        if "code" in headers:
            cells_ref["item_code"] = f"{header_letters['code']}{csv_row}"
        if "total_amount" in headers:
            cells_ref["total_amount"] = f"{header_letters['total_amount']}{csv_row}"

        source_ref: dict[str, Any] = {
            "filename": original_filename,
            "sheet": "csv",  # CSV has no sheet concept; placeholder keeps the schema stable
            "csv_row": csv_row,
            "sl_no": int(sl_num) if sl_num == int(sl_num) else float(sl_num),
            "cells": cells_ref,
            "columns": header_names,
            # Authority's estimated rate — reference only, NOT a supplier bid.
            "estimated_rate": str(est_num),
        }
        if total_num is not None:
            source_ref["estimated_total_amount"] = str(total_num)

        items.append(ParsedBoqItem(
            line_no=priced_counter,
            item_code=(code_text.strip() or None) if code_text else None,
            description=desc_text.strip(),
            specification=None,  # CSV has no separate spec column
            quantity=qty_num,
            unit=unit_text.strip() if unit_text else None,
            source_ref=source_ref,
            warnings=row_warnings,
        ))

    if not items:
        doc_warnings.append("no_items_extracted")
    if skipped_parent:
        doc_warnings.append(f"skipped_parent_rows:{skipped_parent}")
    return ParseBoqResult(items=items, doc_warnings=doc_warnings)
