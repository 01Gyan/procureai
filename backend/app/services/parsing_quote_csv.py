"""Supplier quotation extraction from .csv (stdlib only)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

from app.services.parsing import ParsedQuoteItem, ParseQuoteResult, ParseError
from app.services.parsing_csv import _read_rows  # reuse comma-delimited + utf-8-sig reader
from app.services.parsing_quote_common import (
    find_header_row,
    scan_metadata,
    try_lead_weeks,
    try_number,
    try_percent,
    try_warr_months,
)


def parse_quote_csv(path: Path, original_filename: str = "") -> ParseQuoteResult:
    if path.suffix.lower() != ".csv":
        raise ParseError(f"unsupported_csv_extension:{path.suffix}")

    try:
        rows = _read_rows(path)
    except ParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    if not rows:
        return ParseQuoteResult(
            items=[], quotation_ref=None, supplier_name_raw=None,
            currency=None, tax_pct=None, doc_warnings=["empty_csv"],
        )

    meta = scan_metadata(rows)
    header_row_idx, headers = find_header_row(rows)
    if header_row_idx is None or not headers:
        return ParseQuoteResult(
            items=[], quotation_ref=meta.get("quotation_ref"),
            supplier_name_raw=meta.get("supplier"),
            currency=meta.get("currency"),
            tax_pct=_parse_pct(meta.get("tax_pct")),
            doc_warnings=["unsupported_quote_layout:no_header_row"],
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
    header_names = {k: rows[header_row_idx][v] for k, v in headers.items()}
    items: list[ParsedQuoteItem] = []
    doc_warnings: list[str] = []
    line_counter = 0
    doc_currency = meta.get("currency")
    doc_tax = _parse_pct(meta.get("tax_pct"))

    for offset, row in enumerate(rows[header_row_idx + 1:], start=1):
        csv_row = header_row_idx + 1 + offset  # 1-based
        if not any(cell for cell in row):
            continue

        def cell(key: str) -> str:
            idx = headers.get(key)
            if idx is None or idx >= len(row):
                return ""
            return row[idx]

        desc_text = cell("desc")
        has_desc = bool(
            desc_text
            and not desc_text.replace(".", "").replace("-", "").isdigit()
        )
        unit_price = try_number(cell("unit_price"))
        if not has_desc or unit_price is None:
            continue

        line_counter += 1
        warnings: list[str] = []
        quantity = try_number(cell("qty"))
        if quantity is None and not cell("qty"):
            warnings.append("missing_quantity")
        elif quantity is None:
            warnings.append(f"non_numeric_quantity:{cell('qty')}")
        unit_text = cell("unit") or None
        if not unit_text:
            warnings.append("missing_unit")

        currency = (cell("currency") or doc_currency) or None
        if isinstance(currency, str):
            currency = currency.strip() or None

        discount_pct = try_percent(cell("discount_pct")) if "discount_pct" in headers else None
        tax_pct = try_percent(cell("tax_pct")) if "tax_pct" in headers else doc_tax
        if "tax_pct" in headers and tax_pct is None and cell("tax_pct"):
            warnings.append("non_numeric_tax_pct")
        freight = try_number(cell("freight")) if "freight" in headers else None
        if "freight" in headers and freight is None and cell("freight"):
            warnings.append("non_numeric_freight")
        lead = try_lead_weeks(cell("lead"))
        warr = try_warr_months(cell("warranty"))
        line_total = try_number(cell("line_total"))
        if line_total is None and quantity is not None:
            line_total = (quantity * unit_price).quantize(Decimal("0.0001"))
        exclusions_text = cell("exclusions") or None

        cells_ref = {k: f"{letter}{csv_row}" for k, letter in header_letters.items()}

        items.append(ParsedQuoteItem(
            line_no=line_counter,
            quotation_ref=None,
            description=desc_text.strip(),
            specification=None,
            quantity=quantity,
            unit=unit_text.strip() if unit_text else None,
            unit_price=unit_price,
            currency=currency,
            line_total=line_total,
            discount_pct=discount_pct,
            tax_pct=tax_pct,
            freight=freight,
            lead_time_weeks=lead,
            warranty_months=warr,
            exclusions=exclusions_text,
            source_ref={
                "filename": original_filename or path.name,
                "sheet": "csv",
                "csv_row": csv_row,
                "cells": cells_ref,
                "columns": header_names,
            },
            warnings=warnings,
        ))
    if not items:
        doc_warnings.append("no_items_extracted")
    if "quotation_ref" not in meta:
        doc_warnings.append("missing_quotation_ref")
    if "supplier" not in meta:
        doc_warnings.append("missing_supplier_name")
    if "tax_pct" not in meta and "tax_pct" not in headers:
        doc_warnings.append("missing_tax_rate")

    return ParseQuoteResult(
        items=items,
        quotation_ref=meta.get("quotation_ref"),
        supplier_name_raw=meta.get("supplier"),
        currency=meta.get("currency") or (items[0].currency if items else None),
        tax_pct=_parse_pct(meta.get("tax_pct")) or (items[0].tax_pct if items else None),
        doc_warnings=doc_warnings,
    )


def _parse_pct(v) -> Decimal | None:
    if v is None:
        return None
    return try_percent(str(v))
