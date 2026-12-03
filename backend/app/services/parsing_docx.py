"""DOCX BOQ extraction.

Uses ``python-docx`` (1.1+) to read ``.docx``. The legacy OLE2 ``.doc`` format
is NOT supported — python-docx cannot read it — and is rejected with a clear
Save-As-DOCX reason so operators know what to do.

Each ``Table`` in document order is scanned independently: tables whose
header row matches ≥3 recognised labels contribute their priced rows;
tables without a recognisable header are ignored silently (they are
typically tender metadata, signature blocks, or unrelated content).
Tables are never concatenated across unrelated structures.

Reuses ``_match_header_label`` from ``parsing_excel`` and ``_try_number``
from ``parsing_csv`` so one alias table + one numeric parser covers all
three formats.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document as DocxDocument

from app.services.parsing import ParseBoqResult, ParsedBoqItem, ParseError
from app.services.parsing_csv import _try_number
from app.services.parsing_excel import _match_header_label


def extract_docx_metadata(path: Path) -> dict[str, Any]:
    """Minimal metadata extraction for the /documents/{id}/extract endpoint:
    table count + paragraph count. No heavy parsing happens here."""
    ext = path.suffix.lower()
    if ext == ".doc":
        raise ParseError("legacy_doc_not_supported:save_as_docx")
    if ext != ".docx":
        raise ParseError(f"unsupported_docx_extension:{ext}")
    try:
        d = DocxDocument(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc
    return {
        "format": "docx",
        "table_count": len(d.tables),
        "paragraph_count": len(d.paragraphs),
    }


def parse_boq_docx(path: Path, original_filename: str = "") -> ParseBoqResult:
    """Parse a BOQ DOCX. Iterates every top-level table in document order;
    each table with a recognisable header contributes priced rows. Tables
    without recognised headers are ignored. Paragraph-only documents and
    bad layouts emit explicit ``unsupported_boq_layout`` doc warnings."""
    ext = path.suffix.lower()
    if ext == ".doc":
        raise ParseError("legacy_doc_not_supported:save_as_docx")
    if ext != ".docx":
        raise ParseError(f"unsupported_docx_extension:{ext}")

    try:
        doc = DocxDocument(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    if not doc.tables:
        return ParseBoqResult(
            items=[],
            doc_warnings=["unsupported_boq_layout:no_tables_in_docx"],
        )

    items: list[ParsedBoqItem] = []
    doc_warnings: list[str] = []
    recognised_tables = 0
    total_parent_skipped = 0
    line_counter = 0

    for table_idx, table in enumerate(doc.tables):
        rows = _table_rows_dedup_merged(table)
        if not rows:
            continue
        header_row_idx, headers = _find_header_row(rows)
        if header_row_idx is None:
            continue
        required = ("sl", "desc", "qty", "unit", "estimated_rate")
        if any(h not in headers for h in required):
            # Known-looking table but missing required columns — flag honestly
            # rather than silently drop; multiple tables may still be valid.
            doc_warnings.append(
                "unsupported_boq_layout:table_"
                f"{table_idx}_missing_header_columns:"
                + ",".join(h for h in required if h not in headers)
            )
            continue

        header_names = {k: rows[header_row_idx][v] for k, v in headers.items()}
        recognised_tables += 1
        table_warnings = _extract_priced_rows_from_table(
            table_idx=table_idx,
            headers=headers,
            header_names=header_names,
            rows=rows,
            header_row_idx=header_row_idx,
            original_filename=original_filename,
            line_counter_start=line_counter,
            out_items=items,
        )
        line_counter = len(items)
        total_parent_skipped += table_warnings["parent"]

    if recognised_tables == 0 and not doc_warnings:
        doc_warnings.append("unsupported_boq_layout:no_table_with_headers")
    if not items and recognised_tables == 0:
        return ParseBoqResult(items=[], doc_warnings=doc_warnings)
    if not items:
        doc_warnings.append("no_items_extracted")
    if total_parent_skipped:
        doc_warnings.append(f"skipped_parent_rows:{total_parent_skipped}")
    return ParseBoqResult(items=items, doc_warnings=doc_warnings)


# --- Internals -------------------------------------------------------------


def _table_rows_dedup_merged(table) -> list[list[str]]:
    """Return a list of rows where each row is a list of cell text values.
    python-docx repeats merged-cell text across every spanned cell — dedupe
    per-row by tracking cell ``_tc`` identity so a merged cell shows up as
    its anchor column only. Blank cells contribute ``""``."""
    out: list[list[str]] = []
    for row in table.rows:
        seen_tc: set[int] = set()
        row_text: list[str] = []
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tc:
                row_text.append("")  # merged duplicate — blank it
                continue
            seen_tc.add(tc_id)
            row_text.append((cell.text or "").strip())
        out.append(row_text)
    return out


def _find_header_row(
    rows: list[list[str]], limit: int = 30,
) -> tuple[int | None, dict[str, int]]:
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


def _extract_priced_rows_from_table(
    *,
    table_idx: int,
    headers: dict[str, int],
    header_names: dict[str, str],
    rows: list[list[str]],
    header_row_idx: int,
    original_filename: str,
    line_counter_start: int,
    out_items: list[ParsedBoqItem],
) -> dict[str, int]:
    parent_skipped = 0
    data_rows = rows[header_row_idx + 1:]

    for row_offset, row in enumerate(data_rows, start=1):
        docx_row = header_row_idx + row_offset  # 0-based within this table
        if not any(cell for cell in row):
            continue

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
        has_desc = bool(
            desc_text and not desc_text.replace(".", "").replace("-", "").isdigit()
        )

        if sl_num is None or sl_num <= 0:
            continue
        if est_num is None or est_num <= 0:
            if has_desc:
                parent_skipped += 1
            continue
        if not has_desc:
            continue

        qty_num = _try_number(cell_at("qty"))
        unit_text = cell_at("unit") or None
        code_text = cell_at("code") if "code" in headers else ""
        total_num = _try_number(cell_at("total_amount")) if "total_amount" in headers else None

        warnings: list[str] = []
        if qty_num is None:
            warnings.append(
                "missing_quantity" if not cell_at("qty")
                else f"non_numeric_quantity:{cell_at('qty')}"
            )
        if not unit_text:
            warnings.append("missing_unit")

        def cref(col_key: str) -> str:
            return f"table_{table_idx} R{docx_row} C{headers[col_key]}"

        cells_ref: dict[str, str] = {
            "description":    cref("desc"),
            "quantity":       cref("qty"),
            "unit":           cref("unit"),
            "estimated_rate": cref("estimated_rate"),
        }
        if "code" in headers:
            cells_ref["item_code"] = cref("code")
        if "total_amount" in headers:
            cells_ref["total_amount"] = cref("total_amount")

        source_ref: dict[str, Any] = {
            "filename":   original_filename,
            "sheet":      f"table_{table_idx}",
            "docx_table": table_idx,
            "docx_row":   docx_row,
            "sl_no":      int(sl_num) if sl_num == int(sl_num) else float(sl_num),
            "cells":      cells_ref,
            "columns":    header_names,
            "estimated_rate": str(est_num),
        }
        if total_num is not None:
            source_ref["estimated_total_amount"] = str(total_num)

        out_items.append(ParsedBoqItem(
            line_no=len(out_items) + 1,  # sequential 1..N across every table
            item_code=(code_text.strip() or None) if code_text else None,
            description=desc_text.strip(),
            specification=None,
            quantity=qty_num,
            unit=unit_text.strip() if unit_text else None,
            source_ref=source_ref,
            warnings=warnings,
        ))

    return {"parent": parent_skipped}
