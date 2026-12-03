"""Supplier quotation extraction from .xls and .xlsx workbooks.

DELIBERATELY SEPARATE from ``parsing_excel.py`` (BOQ). An XLSX supplier
quotation sheet and an XLSX BOQ template share no column schema — a BOQ's
"Estimated Rate" is reference data; a quotation's "Unit Price" is a bid.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

from app.services.parsing import ParsedQuoteItem, ParseQuoteResult, ParseError
from app.services.parsing_excel import _load_all_sheets  # row-loader reuse only
from app.services.parsing_quote_common import (
    find_header_row,
    scan_metadata,
    try_lead_weeks,
    try_number,
    try_percent,
    try_warr_months,
)


def parse_quote_excel(path: Path, original_filename: str = "") -> ParseQuoteResult:
    ext = path.suffix.lower()
    if ext not in (".xls", ".xlsx"):
        raise ParseError(f"unsupported_excel_extension:{ext}")

    try:
        sheets = _load_all_sheets(path, ext)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    if not sheets:
        return ParseQuoteResult(
            items=[], quotation_ref=None, supplier_name_raw=None,
            currency=None, tax_pct=None,
            doc_warnings=["no_sheets_in_workbook"],
        )

    chosen = _pick_quote_sheet(sheets)
    if chosen is None:
        return ParseQuoteResult(
            items=[], quotation_ref=None, supplier_name_raw=None,
            currency=None, tax_pct=None,
            doc_warnings=[
                "unsupported_quote_layout:no_quote_sheet_detected:"
                + ",".join(s.name for s in sheets)
            ],
        )

    # Build a stringified, uniform rows view: list[list[str]] for metadata + header scan.
    stringified: list[list[str]] = []
    for canon_row in chosen.rows:
        max_col = max(canon_row.cells.keys(), default=-1) + 1
        row: list[str] = [""] * max_col
        for col_idx, (value, _is_text) in canon_row.cells.items():
            row[col_idx] = "" if value is None else str(value)
        stringified.append(row)

    meta = scan_metadata(stringified)
    header_row_idx, headers = find_header_row(stringified)
    if header_row_idx is None or not headers:
        return ParseQuoteResult(
            items=[], quotation_ref=meta.get("quotation_ref"),
            supplier_name_raw=meta.get("supplier"),
            currency=meta.get("currency"),
            tax_pct=_parse_pct(meta.get("tax_pct")),
            doc_warnings=[f"unsupported_quote_layout:no_header_row_in_sheet:{chosen.name}"],
        )

    required = ("desc", "qty", "unit", "unit_price")
    missing = [h for h in required if h not in headers]
    if missing:
        return ParseQuoteResult(
            items=[], quotation_ref=meta.get("quotation_ref"),
            supplier_name_raw=meta.get("supplier"),
            currency=meta.get("currency"),
            tax_pct=_parse_pct(meta.get("tax_pct")),
            doc_warnings=[
                f"unsupported_quote_layout:missing_header_columns:{','.join(missing)}"
            ],
        )

    header_letters = {k: get_column_letter(v + 1) for k, v in headers.items()}
    header_names = {k: stringified[header_row_idx][v] for k, v in headers.items()}
    items, doc_warnings = _emit_items(
        canonical_rows=chosen.rows,
        header_row_idx=header_row_idx,
        headers=headers,
        header_letters=header_letters,
        header_names=header_names,
        sheet_name=chosen.name,
        filename=original_filename,
        doc_currency=meta.get("currency"),
        doc_tax=_parse_pct(meta.get("tax_pct")),
    )

    final_warnings: list[str] = list(doc_warnings)
    if "quotation_ref" not in meta:
        final_warnings.append("missing_quotation_ref")
    if "supplier" not in meta:
        final_warnings.append("missing_supplier_name")
    if "tax_pct" not in meta and not any(
        "tax_pct" in it.source_ref.get("columns", {}) for it in items
    ):
        # Honest honouring of "never treat missing tax as zero": no doc tax,
        # no per-row tax column, so we don't know the tax rate at all.
        final_warnings.append("missing_tax_rate")

    return ParseQuoteResult(
        items=items,
        quotation_ref=meta.get("quotation_ref"),
        supplier_name_raw=meta.get("supplier"),
        currency=meta.get("currency") or _dominant_currency(items),
        tax_pct=_parse_pct(meta.get("tax_pct")) or _dominant_tax(items),
        doc_warnings=final_warnings,
    )


# --- Internals -------------------------------------------------------------


def _pick_quote_sheet(sheets):
    for s in sheets:
        n = s.name.lower()
        if any(k in n for k in ("quote", "quotation", "offer", "bid", "price")):
            return s
    # Fallback: first sheet with a recognisable quote header row.
    for s in sheets:
        stringified = []
        for cr in s.rows:
            max_col = max(cr.cells.keys(), default=-1) + 1
            row = [""] * max_col
            for col_idx, (value, _is_text) in cr.cells.items():
                row[col_idx] = "" if value is None else str(value)
            stringified.append(row)
        if find_header_row(stringified, limit=30)[0] is not None:
            return s
    return None


def _parse_pct(v) -> Decimal | None:
    if v is None:
        return None
    return try_percent(str(v))


def _dominant_currency(items: list[ParsedQuoteItem]) -> str | None:
    for it in items:
        if it.currency:
            return it.currency
    return None


def _dominant_tax(items: list[ParsedQuoteItem]) -> Decimal | None:
    for it in items:
        if it.tax_pct is not None:
            return it.tax_pct
    return None


def _emit_items(
    *, canonical_rows, header_row_idx, headers, header_letters, header_names,
    sheet_name, filename, doc_currency, doc_tax,
) -> tuple[list[ParsedQuoteItem], list[str]]:
    items: list[ParsedQuoteItem] = []
    line_counter = 0
    data_rows = canonical_rows[header_row_idx + 1:]
    doc_warnings: list[str] = []

    for canon_row in data_rows:
        if not canon_row.cells:
            continue

        def cell(key: str):
            idx = headers.get(key)
            if idx is None:
                return (None, False)
            return canon_row.cells.get(idx, (None, False))

        desc_val, desc_is_text = cell("desc")
        qty_val = cell("qty")[0]
        unit_val = cell("unit")[0]
        price_val = cell("unit_price")[0]

        # Skip rows without a description — often blank spacers or totals.
        if not desc_is_text or not isinstance(desc_val, str) or not desc_val.strip():
            continue

        # A row without any numeric price is not a priced quote line.
        unit_price = try_number(price_val)
        if unit_price is None:
            continue

        line_counter += 1
        warnings: list[str] = []

        quantity = try_number(qty_val)
        if quantity is None and qty_val in (None, ""):
            warnings.append("missing_quantity")
        elif quantity is None:
            warnings.append(f"non_numeric_quantity:{qty_val}")

        unit = str(unit_val).strip() if unit_val not in (None, "") else None
        if not unit:
            warnings.append("missing_unit")

        currency_val = cell("currency")[0]
        currency = str(currency_val).strip() if currency_val not in (None, "") else doc_currency

        discount_pct = try_percent(cell("discount_pct")[0])
        tax_pct = try_percent(cell("tax_pct")[0]) if "tax_pct" in headers else doc_tax
        if "tax_pct" in headers and tax_pct is None and cell("tax_pct")[0] not in (None, ""):
            warnings.append("non_numeric_tax_pct")
        freight = try_number(cell("freight")[0]) if "freight" in headers else None
        if "freight" in headers and freight is None and cell("freight")[0] not in (None, ""):
            warnings.append("non_numeric_freight")
        lead_time_weeks = try_lead_weeks(cell("lead")[0])
        warranty_months = try_warr_months(cell("warranty")[0])
        line_total = try_number(cell("line_total")[0])
        if line_total is None and quantity is not None:
            line_total = (quantity * unit_price).quantize(Decimal("0.0001"))
        exclusions_val = cell("exclusions")[0]
        exclusions = str(exclusions_val).strip() if exclusions_val not in (None, "") else None

        cells_ref: dict[str, str] = {}
        for k, letter in header_letters.items():
            cells_ref[k] = f"{letter}{canon_row.excel_row}"
        source_ref: dict[str, Any] = {
            "filename": filename,
            "sheet": sheet_name,
            "excel_row": canon_row.excel_row,
            "cells": cells_ref,
            "columns": header_names,
        }

        items.append(ParsedQuoteItem(
            line_no=line_counter,
            quotation_ref=None,  # populated at the document level only
            description=desc_val.strip(),
            specification=None,
            quantity=quantity,
            unit=unit,
            unit_price=unit_price,
            currency=currency,
            line_total=line_total,
            discount_pct=discount_pct,
            tax_pct=tax_pct,
            freight=freight,
            lead_time_weeks=lead_time_weeks,
            warranty_months=warranty_months,
            exclusions=exclusions,
            source_ref=source_ref,
            warnings=warnings,
        ))
    if not items:
        doc_warnings.append("no_items_extracted")
    return items, doc_warnings
