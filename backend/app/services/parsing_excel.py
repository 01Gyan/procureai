"""Header-driven BOQ extraction from .xls and .xlsx workbooks.

Separate from ``parsing.py`` (PDF-coordinate parser) to keep the two code paths
independently testable. Both produce the same ``ParseBoqResult`` shape so the
persistence layer stays untouched.

Column mapping is driven by **header labels** (e.g. ``"Sl. No."``,
``"Item Description"``, ``"Quantity"``, ``"Units"``, ``"Estimated Rate"``),
matched case-insensitively against a small alias set. Fixed row positions are
never required — the header row is discovered by scanning the first N rows for
one that contains ≥3 recognised header labels.

Priced-row criterion (conservative):
  * ``Sl. No.`` column holds a numeric value, AND
  * ``Estimated Rate`` column holds a numeric value > 0, AND
  * ``Item Description`` column holds a non-empty TEXT value.
Rows that fail any check are skipped — this cleanly excludes category/parent
rows, the column-ordinal metadata row some tender templates carry, and blank
spacer rows. No value is ever invented.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

import openpyxl
import xlrd
from openpyxl.utils import get_column_letter

from app.services.parsing import ParseBoqResult, ParsedBoqItem, ParseError


# --- Header-label alias set -----------------------------------------------

_HEADER_ALIASES: dict[str, set[str]] = {
    "sl": {"sl", "sl no", "sl no.", "sl. no", "sl. no.",
           "s no", "s.no", "s. no", "sr no", "sr. no", "sr no.",
           "item no", "item no.", "serial no", "serial no.",
           "no", "no."},
    "desc": {"item description", "description", "particulars",
             "item", "work description", "scope"},
    "code": {"item code", "code", "item code / make", "make",
             "catalogue code", "material code"},
    "qty": {"quantity", "qty", "qnty", "qty in nos",
            "nos", "quantity in nos",
            "required quantity", "required qty"},
    "unit": {"unit", "units", "uom", "uom unit", "unit of measure"},
    "estimated_rate": {"estimated rate", "rate", "est rate",
                       "estimated rate in rs", "rate in rs",
                       "unit rate", "basic rate estimated"},
    "basic_rate": {"basic rate", "basic rate in figures to be entered by the bidder",
                   "quoted rate", "bid rate"},
    "total_amount": {"total amount", "total amount with taxes",
                     "amount", "value", "total"},
}


def _norm_header(s: str) -> str:
    """Collapse whitespace / newlines / underscores, lowercase, strip trailing
    punctuation. Underscore-separated headers (``Item_No``, ``Required_Quantity``)
    are a common export shape; we treat ``_`` as whitespace so they normalise
    to the same tokens as space-separated labels."""
    text = " ".join((s or "").lower().replace("\n", " ").replace("_", " ").split())
    while text and text[-1] in ".:,;/ ":
        text = text[:-1]
    return text.strip()


def _match_header_label(cell_text: str) -> str | None:
    """Prefix-match on normalised header so trailing unit / clarifier noise
    ('estimated rate in rs. p', 'total amount with taxes in rs p') still maps
    to the right canonical column. Longest alias wins when multiple match."""
    n = _norm_header(cell_text)
    if not n:
        return None
    best_canonical: str | None = None
    best_len = 0
    for canonical, aliases in _HEADER_ALIASES.items():
        for a in aliases:
            if (n == a or n.startswith(a + " ")) and len(a) > best_len:
                best_canonical = canonical
                best_len = len(a)
    return best_canonical


# --- Canonical row shape -------------------------------------------------

@dataclass
class _CanonRow:
    excel_row: int                      # 1-indexed Excel row number
    cells: dict[int, tuple[Any, bool]]  # col_idx -> (value, is_text)


@dataclass
class _CanonSheet:
    name: str
    rows: list[_CanonRow]


# --- Public entry points --------------------------------------------------

def extract_excel_metadata(path: Path) -> dict[str, Any]:
    """Minimal metadata extraction so the /documents/{id}/extract endpoint can
    mark an Excel upload as parsed without doing a full row-by-row read."""
    sheets_meta: list[dict[str, Any]] = []
    ext = path.suffix.lower()
    try:
        canon_sheets = _load_all_sheets(path, ext)
    except ParseError:
        raise
    for cs in canon_sheets:
        sheets_meta.append({
            "name": cs.name,
            "row_count": len(cs.rows),
            "max_col_idx_populated": (
                max((max(r.cells.keys(), default=-1) for r in cs.rows), default=-1)
            ),
        })
    return {"format": ext.lstrip("."), "sheets": sheets_meta}


def parse_boq_excel(path: Path, original_filename: str = "") -> ParseBoqResult:
    """Parse a BOQ workbook. Supports .xls (via xlrd) and .xlsx (via openpyxl).

    Detects a BOQ-looking sheet by name, then the header row inside it, then
    maps columns by header label and emits one ParsedBoqItem per priced row.
    """
    ext = path.suffix.lower()
    if ext not in (".xls", ".xlsx"):
        raise ParseError(f"unsupported_excel_extension:{ext}")

    try:
        sheets = _load_all_sheets(path, ext)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001 — never let one bad upload crash the service
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    if not sheets:
        return ParseBoqResult(items=[], doc_warnings=["no_sheets_in_workbook"])

    chosen = _pick_boq_sheet(sheets)
    if chosen is None:
        return ParseBoqResult(
            items=[],
            doc_warnings=[
                "no_boq_sheet_detected:tried=" + ",".join(s.name for s in sheets)
            ],
        )

    header_row_idx, headers = _find_header_row(chosen.rows)
    if header_row_idx is None or not headers:
        return ParseBoqResult(
            items=[],
            doc_warnings=[f"unsupported_boq_layout:no_header_row_in_sheet:{chosen.name}"],
        )

    # `estimated_rate` is authority-side and absent from buyer BOQs; keep it
    # OPTIONAL so buyer workbooks still parse. Missing presence is recorded
    # per-row as `missing_estimated_rate` instead of a document-wide reject.
    required = ("sl", "desc", "qty", "unit")
    missing = [h for h in required if h not in headers]
    if missing:
        return ParseBoqResult(
            items=[],
            doc_warnings=[f"unsupported_boq_layout:missing_header_columns:{','.join(missing)}"],
        )

    return _extract_priced_rows(
        chosen.name, original_filename, headers, chosen.rows, header_row_idx,
    )


# --- Sheet loading (xls + xlsx converge here) ----------------------------

def _load_all_sheets(path: Path, ext: str) -> list[_CanonSheet]:
    if ext == ".xls":
        return _load_xls(path)
    return _load_xlsx(path)


def _load_xls(path: Path) -> list[_CanonSheet]:
    wb = xlrd.open_workbook(str(path), on_demand=True)
    out: list[_CanonSheet] = []
    try:
        for name in wb.sheet_names():
            s = wb.sheet_by_name(name)
            rows: list[_CanonRow] = []
            for r in range(s.nrows):
                cells: dict[int, tuple[Any, bool]] = {}
                for c in range(s.ncols):
                    v = s.cell_value(r, c)
                    if v is None or v == "":
                        continue
                    is_text = s.cell_type(r, c) == xlrd.XL_CELL_TEXT
                    cells[c] = (v, is_text)
                if cells:
                    rows.append(_CanonRow(excel_row=r + 1, cells=cells))
            out.append(_CanonSheet(name=name, rows=rows))
    finally:
        # xlrd has no close(), but release memory for sheets loaded on_demand.
        pass
    return out


def _load_xlsx(path: Path) -> list[_CanonSheet]:
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    out: list[_CanonSheet] = []
    try:
        for name in wb.sheetnames:
            s = wb[name]
            rows: list[_CanonRow] = []
            for excel_row_idx, row in enumerate(s.iter_rows(values_only=False), start=1):
                cells: dict[int, tuple[Any, bool]] = {}
                for cell in row:
                    v = cell.value
                    if v is None or v == "":
                        continue
                    is_text = isinstance(v, str)
                    cells[cell.column - 1] = (v, is_text)  # 0-indexed
                if cells:
                    rows.append(_CanonRow(excel_row=excel_row_idx, cells=cells))
            out.append(_CanonSheet(name=name, rows=rows))
    finally:
        wb.close()
    return out


# --- Sheet + header-row selection ----------------------------------------

def _pick_boq_sheet(sheets: list[_CanonSheet]) -> _CanonSheet | None:
    """First choice: a sheet whose name CONTAINS 'boq' (case-insensitive,
    covers 'BoQ1', 'Buyer_BOQ', 'Final BOQ') or 'bill of quantit'. Fallback:
    the first sheet whose first 30 rows contain ≥3 recognised header labels."""
    for cs in sheets:
        n = cs.name.lower()
        if "boq" in n or "bill of quantit" in n:
            return cs
    for cs in sheets:
        if _find_header_row(cs.rows, limit=30)[0] is not None:
            return cs
    return None


def _find_header_row(
    rows: list[_CanonRow], limit: int = 30,
) -> tuple[int | None, dict[str, int]]:
    """Return (row index in `rows`, headers dict) for the first row whose cells
    include ≥3 recognised header labels. ``headers`` maps canonical name →
    column index (0-based). Returns (None, {}) if no header row is found."""
    for i, row in enumerate(rows[:limit]):
        mapping: dict[str, int] = {}
        for col_idx, (value, is_text) in row.cells.items():
            if not is_text:
                continue
            canonical = _match_header_label(str(value))
            if canonical and canonical not in mapping:
                mapping[canonical] = col_idx
        if len(mapping) >= 3:
            return i, mapping
    return None, {}


# --- Sl.No. coercion ------------------------------------------------------

def _coerce_sl_number(sl_val: Any) -> float | int | None:
    """Return the numeric value of a Sl.No. cell, or None if it isn't numeric.

    Accepts real ints/floats as well as text-formatted numeric strings like
    "1", "02", "3.0" — some workbooks text-format the column. Booleans and
    anything containing non-numeric characters are rejected.
    """
    if isinstance(sl_val, bool):
        return None
    if isinstance(sl_val, (int, float)):
        return sl_val
    if isinstance(sl_val, str):
        s = sl_val.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return int(f) if f.is_integer() else f
    return None


def _is_numeric_sl(sl_val: Any) -> bool:
    return _coerce_sl_number(sl_val) is not None


# --- Priced-row extraction -----------------------------------------------

def _extract_priced_rows(
    sheet_name: str,
    original_filename: str,
    headers: dict[str, int],
    all_rows: list[_CanonRow],
    header_row_idx_in_list: int,
) -> ParseBoqResult:
    warnings_doc: list[str] = []
    data_rows = all_rows[header_row_idx_in_list + 1:]

    def letter(col_idx: int) -> str:
        return get_column_letter(col_idx + 1)

    header_letters = {k: letter(v) for k, v in headers.items()}
    items: list[ParsedBoqItem] = []
    priced_counter = 0
    skipped_parent = 0
    skipped_other = 0

    has_est_header = "estimated_rate" in headers

    for row in data_rows:
        sl_val = row.cells.get(headers["sl"], (None, False))[0]
        desc_val, desc_is_text = row.cells.get(headers["desc"], (None, False))
        est_val = (
            row.cells.get(headers["estimated_rate"], (None, False))[0]
            if has_est_header else None
        )

        # Accept Sl.No. that comes through as a number OR as a numeric string
        # ("1", "2.0") — some workbooks text-format the column. Any truly
        # non-numeric value (letters, blanks) still fails the check.
        is_numeric_sl = _is_numeric_sl(sl_val)
        has_text_desc = desc_is_text and isinstance(desc_val, str) and desc_val.strip()

        if has_est_header:
            # Authority template: Sl.No. numeric + desc text + estimated rate
            # numeric > 0 is the long-standing priced-row rule. Parent rows
            # (no rate) are counted-and-skipped as before.
            is_numeric_est = (
                isinstance(est_val, (int, float))
                and not isinstance(est_val, bool)
                and est_val > 0
            )
            if not (is_numeric_sl and is_numeric_est and has_text_desc):
                if is_numeric_sl and not is_numeric_est:
                    skipped_parent += 1
                else:
                    skipped_other += 1
                continue
        else:
            # Buyer BOQ: no Estimated Rate column at all. Row identity is
            # Sl.No. numeric + desc text; the authority rate is recorded as
            # missing and surfaced per-row below.
            if not (is_numeric_sl and has_text_desc):
                skipped_other += 1
                continue

        priced_counter += 1
        qty_val = row.cells.get(headers["qty"], (None, False))[0]
        unit_val = row.cells.get(headers["unit"], (None, False))[0]
        code_val = (
            row.cells.get(headers["code"], (None, False))[0]
            if "code" in headers else None
        )
        total_val = (
            row.cells.get(headers["total_amount"], (None, False))[0]
            if "total_amount" in headers else None
        )

        row_warnings: list[str] = []
        quantity: Decimal | None = None
        if isinstance(qty_val, (int, float)) and not isinstance(qty_val, bool):
            try:
                quantity = Decimal(str(qty_val))
            except (InvalidOperation, ValueError):
                row_warnings.append(f"non_numeric_quantity:{qty_val}")
        elif qty_val in (None, ""):
            row_warnings.append("missing_quantity")
        else:
            row_warnings.append(f"non_numeric_quantity:{qty_val}")

        unit = str(unit_val).strip() if unit_val not in (None, "") else None
        if not unit:
            row_warnings.append("missing_unit")

        cells_ref: dict[str, str] = {
            "description": f"{header_letters['desc']}{row.excel_row}",
            "quantity": f"{header_letters['qty']}{row.excel_row}",
            "unit": f"{header_letters['unit']}{row.excel_row}",
        }
        if has_est_header:
            cells_ref["estimated_rate"] = f"{header_letters['estimated_rate']}{row.excel_row}"
        if "code" in headers:
            cells_ref["item_code"] = f"{header_letters['code']}{row.excel_row}"
        if "total_amount" in headers:
            cells_ref["total_amount"] = f"{header_letters['total_amount']}{row.excel_row}"

        if has_est_header:
            try:
                estimated_rate_str: str | None = str(Decimal(str(est_val)))
            except (InvalidOperation, ValueError):
                estimated_rate_str = str(est_val)
        else:
            # Buyer BOQ: no authority rate; surface as a per-row warning so
            # downstream review can see the gap on this line.
            estimated_rate_str = None
            row_warnings.append("missing_estimated_rate")

        sl_number = _coerce_sl_number(sl_val)
        source_ref: dict[str, Any] = {
            "filename": original_filename or "",
            "sheet": sheet_name,
            "excel_row": row.excel_row,
            "sl_no": sl_number if sl_number is not None else sl_val,
            "cells": cells_ref,
            # Authority's estimated rate — reference only. Downstream must NOT
            # treat this as a supplier bid / basic rate; it comes from the
            # tender template itself. `null` when the workbook is a buyer BOQ.
            "estimated_rate": estimated_rate_str,
        }
        if isinstance(total_val, (int, float)) and not isinstance(total_val, bool):
            try:
                source_ref["estimated_total_amount"] = str(Decimal(str(total_val)))
            except (InvalidOperation, ValueError):
                source_ref["estimated_total_amount"] = str(total_val)

        items.append(ParsedBoqItem(
            line_no=priced_counter,
            item_code=str(code_val).strip() if code_val not in (None, "") else None,
            description=desc_val.strip(),
            specification=None,  # Excel BOQ templates don't ship a separate spec column
            quantity=quantity,
            unit=unit,
            source_ref=source_ref,
            warnings=row_warnings,
        ))

    if not items:
        warnings_doc.append("no_items_extracted")
    if skipped_parent:
        warnings_doc.append(f"skipped_parent_rows:{skipped_parent}")
    return ParseBoqResult(items=items, doc_warnings=warnings_doc)
