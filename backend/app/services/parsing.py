"""Structured BOQ and quotation line extraction from PDFs.

Opens an uploaded PDF with PyMuPDF, uses positional analysis (``get_text("dict")``)
to recover text spans with (x, y) coordinates, groups them into table rows by
y-proximity, and assigns spans to columns by x-coordinate.

Scope note: column x-ranges are tuned to our synthetic dataset's layout. Real
procurement PDFs vary enormously; a layout-adaptive version will be needed
before any production use.

Deliberately conservative: when a cell is missing or non-numeric, the value
is reported as ``None`` and a short, machine-readable warning code is attached
to the row. Values are never invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pymupdf


class ParseError(Exception):
    """Raised when parsing cannot complete — carries a short reason code."""


# --- Column layouts tuned to our synthetic dataset -----------------------------
# x0 ranges follow the x-positions used by the PDF generators under
# datasets/synthetic/electrical-v1/. Change in lock-step with the generators.

_QUOTE_COLUMNS: dict[str, tuple[float, float]] = {
    "line":  (20, 65),
    "desc":  (65, 300),   # also carries spec text + "Excl.: ..." lines
    "qty":   (300, 340),
    "unit":  (340, 375),
    "price": (375, 445),  # "INR X,XXX.XX" plus optional "-N% disc"
    "lead":  (445, 480),
    "warr":  (480, 515),
}

_BOQ_COLUMNS: dict[str, tuple[float, float]] = {
    "line": (20, 65),
    "code": (65, 125),
    "desc": (125, 435),   # description + spec textbox below
    "qty":  (435, 475),
    "unit": (475, 515),
}

# Units we recognise as standard for electrical procurement. Anything else
# triggers a `non_standard_unit:<unit>` warning for human review. This is not
# an exhaustive catalogue — extend deliberately when a real sample demands it.
_KNOWN_UNITS = {
    "nos", "no", "number", "pcs", "piece",
    "metre", "metres", "m", "mtr", "mtrs",
    "kg", "kilogram", "ton", "tonne",
    "set", "sets", "lot", "pair", "pairs", "box",
    "hour", "hr", "day", "wk", "week", "month",
}

# Corporate-suffix tokens stripped during supplier-name normalization so names
# that differ only by boilerplate still match ("Volteq Switchgear Pvt. Ltd."
# ↔ "Volteq Switchgear Limited"). Deliberately small; extend only when a real
# corpus demands it.
_CORP_SUFFIX_TOKENS = {
    "pvt", "ltd", "llc", "inc", "corp", "corporation",
    "limited", "private", "co", "company",
    "gmbh", "ag", "sa", "plc", "bv", "nv",
    "synthetic",  # strips the "(SYNTHETIC)" tag used by our synthetic dataset
}


def normalize_supplier_name(name: str | None) -> str:
    """Produce a stable form of ``name`` for exact-match supplier lookup.

    Pipeline (deterministic, safe, non-destructive):
      1. Drop parenthetical content, e.g. "(SYNTHETIC)".
      2. Lowercase and tokenise into alphanumeric words.
      3. Drop corporate-suffix tokens (ltd, pvt, llc, ...).
      4. Rejoin with single spaces.

    Returns an empty string for an empty / punctuation-only input — callers
    should treat that as "no supplier name available".
    """
    if not name:
        return ""
    stripped = re.sub(r"\([^)]*\)", " ", name)
    tokens = re.findall(r"[a-z0-9]+", stripped.lower())
    meaningful = [t for t in tokens if t not in _CORP_SUFFIX_TOKENS]
    return " ".join(meaningful)


# --- Internal structures -------------------------------------------------------


@dataclass
class _Span:
    page_no: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class ParsedBoqItem:
    line_no: int
    item_code: str | None
    description: str | None
    specification: str | None
    quantity: Decimal | None
    unit: str | None
    source_ref: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParsedQuoteItem:
    line_no: int
    quotation_ref: str | None
    description: str | None
    specification: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    currency: str | None
    line_total: Decimal | None
    discount_pct: Decimal | None
    tax_pct: Decimal | None
    freight: Decimal | None
    lead_time_weeks: int | None
    warranty_months: int | None
    exclusions: str | None
    source_ref: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParseBoqResult:
    items: list[ParsedBoqItem]
    doc_warnings: list[str]


@dataclass
class ParseQuoteResult:
    items: list[ParsedQuoteItem]
    quotation_ref: str | None
    # Raw supplier name as it appears on the quotation letterhead. Supplier
    # resolution (to a UUID) happens in the API layer so this service stays
    # free of DB dependencies.
    supplier_name_raw: str | None
    currency: str | None
    tax_pct: Decimal | None
    doc_warnings: list[str]


# --- Core span collection + row discovery --------------------------------------


def _collect_spans(pdf_doc: pymupdf.Document) -> list[_Span]:
    spans: list[_Span] = []
    for page_idx in range(pdf_doc.page_count):
        page = pdf_doc[page_idx]
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:  # 0 = text block
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = (span.get("text") or "").strip()
                    if not text:
                        continue
                    x0, y0, x1, y1 = span["bbox"]
                    spans.append(_Span(
                        page_no=page_idx + 1,
                        x0=x0, y0=y0, x1=x1, y1=y1,
                        text=text,
                    ))
    return spans


def _column_for_x(x0: float, cols: dict[str, tuple[float, float]]) -> str | None:
    for col, (lo, hi) in cols.items():
        if lo <= x0 < hi:
            return col
    return None


def _find_row_boundaries(
    spans: list[_Span], cols: dict[str, tuple[float, float]],
) -> list[tuple[int, float, float, int]]:
    """Return (page_no, y_start, y_end, line_no) tuples by locating line-number cells."""
    line_number_spans = [
        s for s in spans
        if _column_for_x(s.x0, cols) == "line"
        and s.text.isdigit()
        and 1 <= int(s.text) <= 999
    ]
    line_number_spans.sort(key=lambda s: (s.page_no, s.y0))

    # Dedupe: same (page, line_no) can be re-rendered occasionally.
    seen: set[tuple[int, int]] = set()
    unique: list[_Span] = []
    for s in line_number_spans:
        key = (s.page_no, int(s.text))
        if key not in seen:
            seen.add(key)
            unique.append(s)

    rows: list[tuple[int, float, float, int]] = []
    for i, s in enumerate(unique):
        y_start = s.y0 - 2
        next_s = unique[i + 1] if i + 1 < len(unique) else None
        if next_s and next_s.page_no == s.page_no:
            y_end = next_s.y0 - 2
        else:
            y_end = float("inf")
        rows.append((s.page_no, y_start, y_end, int(s.text)))
    return rows


def _collect_row(
    spans: list[_Span], page_no: int, y_start: float, y_end: float,
    cols: dict[str, tuple[float, float]],
) -> dict[str, list[_Span]]:
    by_col: dict[str, list[_Span]] = {col: [] for col in cols}
    for s in spans:
        if s.page_no != page_no:
            continue
        if not (y_start <= s.y0 < y_end):
            continue
        col = _column_for_x(s.x0, cols)
        if col:
            by_col[col].append(s)
    for col in by_col:
        by_col[col].sort(key=lambda s: (s.y0, s.x0))
    return by_col


# --- Field converters ---------------------------------------------------------


def _parse_decimal(text: str) -> Decimal | None:
    cleaned = text.replace(",", "").replace("INR", "").replace("₹", "").strip()
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


_LEAD_RE = re.compile(r"\s*(\d+)\s*w", re.I)
_WARR_RE = re.compile(r"\s*(\d+)\s*m", re.I)


def _parse_lead_weeks(text: str) -> int | None:
    m = _LEAD_RE.match(text.strip())
    return int(m.group(1)) if m else None


def _parse_warr_months(text: str) -> int | None:
    m = _WARR_RE.match(text.strip())
    return int(m.group(1)) if m else None


_CURRENCY_RE = re.compile(r"\s*([A-Z]{3})\s+")
_DISCOUNT_RE = re.compile(r"-(\d+(?:\.\d+)?)%\s*disc", re.I)
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _parse_price_cell(spans: list[_Span]) -> tuple[Decimal | None, str | None, Decimal | None]:
    """Return (unit_price, currency, discount_pct) parsed from a price cell."""
    text = " ".join(s.text for s in spans).strip()
    if not text:
        return None, None, None

    currency: str | None = None
    discount: Decimal | None = None

    cur_match = _CURRENCY_RE.match(text)
    if cur_match:
        currency = cur_match.group(1)
        text = text[cur_match.end():]

    disc_match = _DISCOUNT_RE.search(text)
    if disc_match:
        try:
            discount = Decimal(disc_match.group(1))
        except InvalidOperation:
            discount = None
        text = text[:disc_match.start()] + text[disc_match.end():]

    num_match = _NUMBER_RE.search(text)
    unit_price = _parse_decimal(num_match.group(0)) if num_match else None

    return unit_price, currency, discount


# --- Header metadata ----------------------------------------------------------


_TAX_RE = re.compile(r"(\d+(?:\.\d+)?)%")


def _is_banner_text(text: str) -> bool:
    """Match any variant of the synthetic banner so it isn't mistaken for content."""
    return "PROCUREAI 2.0 DEVELOPMENT" in text.upper()


def _extract_supplier_name(spans: list[_Span]) -> str | None:
    """Return the supplier letterhead name from page 1.

    Content-anchored: locate the "QUOTATION REF" line and take the topmost
    non-banner span above it. This avoids relying on font-ascent assumptions
    for the y-filter, which proved brittle across font sizes.
    """
    page1 = [s for s in spans if s.page_no == 1]
    if not page1:
        return None

    # Anchor: where does the QUOTATION REF line sit?
    ref_y: float | None = None
    for s in page1:
        if "QUOTATION REF" in s.text.upper():
            ref_y = s.y0
            break
    # Fallback: if no anchor, use a generous y cap (still useful on malformed docs).
    y_cap = (ref_y - 2) if ref_y is not None else 90.0

    candidates = [
        s for s in page1
        if s.y0 < y_cap and not _is_banner_text(s.text)
    ]
    if not candidates:
        return None

    candidates.sort(key=lambda s: (s.y0, s.x0))
    top_y = candidates[0].y0
    top_row = [s for s in candidates if abs(s.y0 - top_y) < 3.0]
    top_row.sort(key=lambda s: s.x0)
    name = " ".join(s.text for s in top_row).strip()
    return name or None


def _extract_quote_header_meta(spans: list[_Span]) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "quotation_ref": None, "currency": None, "tax_rate": None, "boq_ref": None,
    }
    for s in spans:
        # Headers sit at the top of page 1 only.
        if s.page_no != 1 or s.y0 > 180:
            continue
        txt = s.text
        if "QUOTATION REF:" in txt:
            meta["quotation_ref"] = txt.split("QUOTATION REF:", 1)[1].strip() or None
        if "BOQ ref:" in txt or "Currency:" in txt or "Tax:" in txt:
            for part in [p.strip() for p in txt.split("|")]:
                if part.startswith("BOQ ref:"):
                    meta["boq_ref"] = part[len("BOQ ref:"):].strip() or None
                elif part.startswith("Currency:"):
                    meta["currency"] = part[len("Currency:"):].strip() or None
                elif part.startswith("Tax:"):
                    m = _TAX_RE.search(part)
                    if m:
                        try:
                            meta["tax_rate"] = Decimal(m.group(1))
                        except InvalidOperation:
                            pass
    return meta


# --- Public entry points ------------------------------------------------------


def _row_raw_text(by_col: dict[str, list[_Span]], cols: list[str]) -> str:
    bits: list[str] = []
    for col in cols:
        for s in by_col.get(col, []):
            bits.append(s.text)
    return " | ".join(bits)


def parse_quotation(pdf_path: Path) -> ParseQuoteResult:
    try:
        pdf_doc = pymupdf.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    try:
        spans = _collect_spans(pdf_doc)
    finally:
        pdf_doc.close()

    meta = _extract_quote_header_meta(spans)
    supplier_name_raw = _extract_supplier_name(spans)
    rows = _find_row_boundaries(spans, _QUOTE_COLUMNS)
    items: list[ParsedQuoteItem] = []

    for (page_no, y_start, y_end, line_no) in rows:
        by_col = _collect_row(spans, page_no, y_start, y_end, _QUOTE_COLUMNS)
        warnings: list[str] = []

        # Description / specification / exclusion
        desc_spans = by_col["desc"]
        description: str | None = desc_spans[0].text if desc_spans else None
        spec_parts: list[str] = []
        exclusions: str | None = None
        for s in desc_spans[1:]:
            if s.text.lower().startswith("excl."):
                _, _, tail = s.text.partition(":")
                exclusions = tail.strip() or s.text[5:].strip() or None
            else:
                spec_parts.append(s.text)
        specification = " ".join(spec_parts).strip() or None
        if description is None:
            warnings.append("missing_description")

        # Quantity
        qty_text = " ".join(s.text for s in by_col["qty"]).strip()
        quantity = _parse_decimal(qty_text) if qty_text else None
        if not qty_text:
            warnings.append("missing_quantity")
        elif quantity is None:
            warnings.append(f"non_numeric_quantity:{qty_text}")

        # Unit
        unit_text = " ".join(s.text for s in by_col["unit"]).strip()
        unit = unit_text or None
        if not unit:
            warnings.append("missing_unit")
        elif unit.lower() not in _KNOWN_UNITS:
            warnings.append(f"non_standard_unit:{unit}")

        # Price + currency + discount
        unit_price, currency_cell, discount_pct = _parse_price_cell(by_col["price"])
        if not by_col["price"]:
            warnings.append("missing_price")
        elif unit_price is None:
            raw = " ".join(s.text for s in by_col["price"])
            warnings.append(f"non_numeric_price:{raw}")
        currency = currency_cell or meta.get("currency")

        # Lead time + warranty
        lead_text = " ".join(s.text for s in by_col["lead"]).strip()
        lead_time_weeks = _parse_lead_weeks(lead_text) if lead_text else None
        if lead_text and lead_time_weeks is None:
            warnings.append(f"non_numeric_lead:{lead_text}")

        warr_text = " ".join(s.text for s in by_col["warr"]).strip()
        warranty_months = _parse_warr_months(warr_text) if warr_text else None
        if warr_text and warranty_months is None:
            warnings.append(f"non_numeric_warranty:{warr_text}")

        # Derived line total (pre-discount, pre-tax). Decimal arithmetic only.
        line_total: Decimal | None = None
        if quantity is not None and unit_price is not None:
            line_total = (quantity * unit_price).quantize(Decimal("0.0001"))

        source_ref = {
            "page_no": page_no,
            "line_no": line_no,
            "raw_text": _row_raw_text(by_col, list(_QUOTE_COLUMNS)),
        }

        items.append(ParsedQuoteItem(
            line_no=line_no,
            quotation_ref=meta.get("quotation_ref"),
            description=description,
            specification=specification,
            quantity=quantity,
            unit=unit,
            unit_price=unit_price,
            currency=currency,
            line_total=line_total,
            discount_pct=discount_pct,
            tax_pct=meta.get("tax_rate"),
            freight=None,  # per-line freight not surfaced in our synthetic layout
            lead_time_weeks=lead_time_weeks,
            warranty_months=warranty_months,
            exclusions=exclusions,
            source_ref=source_ref,
            warnings=warnings,
        ))

    doc_warnings: list[str] = []
    if meta.get("quotation_ref") is None:
        doc_warnings.append("missing_quotation_ref")
    if meta.get("currency") is None:
        doc_warnings.append("missing_currency")
    if not items:
        doc_warnings.append("no_items_extracted")

    return ParseQuoteResult(
        items=items,
        quotation_ref=meta.get("quotation_ref"),
        supplier_name_raw=supplier_name_raw,
        currency=meta.get("currency"),
        tax_pct=meta.get("tax_rate"),
        doc_warnings=doc_warnings,
    )


def parse_boq(pdf_path: Path) -> ParseBoqResult:
    try:
        pdf_doc = pymupdf.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"open_failed:{exc.__class__.__name__}") from exc

    try:
        spans = _collect_spans(pdf_doc)
    finally:
        pdf_doc.close()

    rows = _find_row_boundaries(spans, _BOQ_COLUMNS)
    items: list[ParsedBoqItem] = []

    for (page_no, y_start, y_end, line_no) in rows:
        by_col = _collect_row(spans, page_no, y_start, y_end, _BOQ_COLUMNS)
        warnings: list[str] = []

        item_code = (" ".join(s.text for s in by_col["code"]).strip() or None)

        desc_spans = by_col["desc"]
        description = desc_spans[0].text if desc_spans else None
        specification = " ".join(s.text for s in desc_spans[1:]).strip() or None
        if description is None:
            warnings.append("missing_description")

        qty_text = " ".join(s.text for s in by_col["qty"]).strip()
        quantity = _parse_decimal(qty_text) if qty_text else None
        if not qty_text:
            warnings.append("missing_quantity")
        elif quantity is None:
            warnings.append(f"non_numeric_quantity:{qty_text}")

        unit_text = " ".join(s.text for s in by_col["unit"]).strip()
        unit = unit_text or None
        if not unit:
            warnings.append("missing_unit")
        elif unit.lower() not in _KNOWN_UNITS:
            warnings.append(f"non_standard_unit:{unit}")

        source_ref = {
            "page_no": page_no,
            "line_no": line_no,
            "raw_text": _row_raw_text(by_col, list(_BOQ_COLUMNS)),
        }

        items.append(ParsedBoqItem(
            line_no=line_no,
            item_code=item_code,
            description=description,
            specification=specification,
            quantity=quantity,
            unit=unit,
            source_ref=source_ref,
            warnings=warnings,
        ))

    doc_warnings: list[str] = []
    if not items:
        doc_warnings.append("no_items_extracted")

    return ParseBoqResult(items=items, doc_warnings=doc_warnings)
