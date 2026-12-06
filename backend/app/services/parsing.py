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


# Header-row keywords for BOQ column auto-detection. Matched case-insensitively
# against the full cell text with trailing punctuation stripped; the longest
# alias wins so "Item Description" beats the generic "Item". Kept narrow —
# cells that only partially look like a header (e.g. "Line Item Rate") must
# not trigger a match.
_BOQ_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "line": ("#", "sl no", "sl. no", "sl.no", "sl", "sr no", "sr. no",
             "s no", "s.no", "no", "serial no", "item no"),
    "code": ("item code", "code", "sku", "material code", "catalogue code"),
    "desc": ("description / specification", "description",
             "item description", "particulars", "item"),
    "qty":  ("quantity", "qty", "qnty", "required quantity"),
    "unit": ("unit of measure", "unit", "units", "uom"),
}


def _match_boq_header(text: str) -> str | None:
    """Return the canonical column for a header cell, or None."""
    t = text.strip().lower().rstrip(".:")
    best: tuple[str, int] | None = None
    for canon, aliases in _BOQ_HEADER_ALIASES.items():
        for a in aliases:
            if t == a and (best is None or len(a) > best[1]):
                best = (canon, len(a))
    return best[0] if best else None


_QUOTE_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "line":  ("#", "sl no", "sl. no", "sl.no", "sr no", "s no", "s.no",
              "no", "serial no", "item no", "boq line", "line no"),
    "desc":  ("item description", "description", "particulars", "item"),
    "qty":   ("qty", "quantity", "qnty", "required quantity"),
    "unit":  ("unit", "units", "uom", "unit of measure"),
    "price": ("unit price", "price", "rate", "unit rate"),
    "total": ("line total", "total", "amount", "line amount", "total amount"),
    "lead":  ("lead time", "lead", "delivery", "lead time (weeks)"),
    "warr":  ("warranty", "warr", "warranty months", "warranty (months)"),
    "notes": ("supplier response", "supplier response / notes",
              "notes", "remarks", "response"),
}


# Parenthetical ISO-4217-ish currency hint inside a price header, e.g. "Unit Price (BTN)".
_PRICE_HEADER_CURRENCY_RE = re.compile(r"\(([A-Z]{3})\)")


def _match_quote_header(text: str) -> str | None:
    """Return the canonical quotation column for a header cell, or None.

    Strips a parenthetical suffix first so ``Unit Price (BTN)`` and
    ``Line Total (BTN)`` still match ``unit price`` / ``line total``.
    Compared case-insensitively against the alias list; the longest alias
    wins so ``item description`` beats the generic ``item``.
    """
    t = re.sub(r"\([^)]*\)", "", text).strip().lower().rstrip(".:")
    t = re.sub(r"\s+", " ", t)
    best: tuple[str, int] | None = None
    for canon, aliases in _QUOTE_HEADER_ALIASES.items():
        for a in aliases:
            if t == a and (best is None or len(a) > best[1]):
                best = (canon, len(a))
    return best[0] if best else None


def _detect_quote_columns(
    spans: list["_Span"],
) -> tuple[dict[str, tuple[float, float]] | None, str | None]:
    """Derive quote column x-ranges from the PDF's own header row.

    Mirrors ``_detect_boq_columns`` but requires the full priced-row quintet
    ``{line, desc, qty, unit, price}`` so price extraction can run. The
    price-column header may embed a parenthetical currency hint
    (``Unit Price (BTN)``); that hint is returned alongside the columns and
    used as a currency fallback when the quotation header line omits
    ``Currency:``.

    Returns ``(None, None)`` when no suitable header row is found; callers
    fall back to the synthetic-template ``_QUOTE_COLUMNS`` layout.
    """
    page1 = [s for s in spans if s.page_no == 1]
    by_y: dict[int, list[_Span]] = {}
    for s in page1:
        by_y.setdefault(round(s.y0), []).append(s)

    for y in sorted(by_y):
        row = sorted(by_y[y], key=lambda s: s.x0)
        matched: dict[str, _Span] = {}
        for sp in row:
            canon = _match_quote_header(sp.text)
            if canon and canon not in matched:
                matched[canon] = sp
        if {"line", "desc", "qty", "unit", "price"} <= matched.keys():
            ordered = sorted(matched.items(), key=lambda kv: kv[1].x0)
            cols: dict[str, tuple[float, float]] = {}
            for i, (name, sp) in enumerate(ordered):
                lo = 0.0 if i == 0 else sp.x0
                hi = ordered[i + 1][1].x0 if i + 1 < len(ordered) else float("inf")
                cols[name] = (lo, hi)
            price_header = matched["price"].text
            m = _PRICE_HEADER_CURRENCY_RE.search(price_header)
            header_currency = m.group(1) if m else None
            return cols, header_currency
    return None, None


def _detect_boq_columns(
    spans: list["_Span"],
) -> dict[str, tuple[float, float]] | None:
    """Derive column x-ranges from the PDF's own header row.

    Looks on page 1 for a row of spans whose texts look like column headers
    (``#`` + ``DESCRIPTION`` + ``QTY`` + ``UNIT`` is the minimum, ``CODE``
    optional). Column bounds run from each header's x0 to the next header's
    x0 — the first column extends left to 0 so wrapped line numbers are not
    missed, the last extends right to +∞. ``line`` is required because row
    boundaries are anchored on line-number cells.

    Returns None when no header row is found; callers fall back to the
    synthetic-template layout that existing tests cover.
    """
    page1 = [s for s in spans if s.page_no == 1]
    by_y: dict[int, list[_Span]] = {}
    for s in page1:
        by_y.setdefault(round(s.y0), []).append(s)

    for y in sorted(by_y):
        row = sorted(by_y[y], key=lambda s: s.x0)
        matched: dict[str, _Span] = {}
        for sp in row:
            canon = _match_boq_header(sp.text)
            if canon and canon not in matched:
                matched[canon] = sp
        # Row-boundary discovery needs a ``line`` cell; ``qty``/``unit``/``desc``
        # are needed to produce priced rows at all.
        if {"line", "desc", "qty", "unit"} <= matched.keys():
            ordered = sorted(matched.items(), key=lambda kv: kv[1].x0)
            cols: dict[str, tuple[float, float]] = {}
            for i, (name, sp) in enumerate(ordered):
                lo = 0.0 if i == 0 else sp.x0
                hi = ordered[i + 1][1].x0 if i + 1 < len(ordered) else float("inf")
                cols[name] = (lo, hi)
            return cols
    return None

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
    # Raw date string (not parsed to a date type — formats vary by supplier).
    # Default keeps every other caller's constructor call non-breaking.
    quotation_date: str | None = None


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


# BoqItem.item_code is VARCHAR(100) in Postgres — anything longer is paragraph
# text or a wrapped URL that landed in the code x-band, not a real SKU.
_ITEM_CODE_MAX_LEN = 100
_URL_SUBSTRINGS = ("http://", "https://", "www.")
_SENTENCE_MARKERS = (". ", "? ", "! ")


def _validate_item_code(code: str) -> tuple[str | None, str | None]:
    """Return (validated_code, warning_tag).

    A valid code is a short, token-shaped identifier. Multi-word paragraph
    text, URLs and sentence fragments landing in the code x-band are rejected
    — the BOQ row is kept, item_code is set to None, and a warning tag records
    the reason. Legitimate codes containing spaces (e.g. ``MCB 63A``,
    ``Cable 2.5mm``) pass through unchanged.
    """
    s = (code or "").strip()
    if not s:
        return None, None
    if len(s) > _ITEM_CODE_MAX_LEN:
        return None, f"item_code_discarded_too_long:{len(s)}"
    low = s.lower()
    if any(m in low for m in _URL_SUBSTRINGS):
        return None, "item_code_looks_like_url"
    if any(m in s for m in _SENTENCE_MARKERS):
        return None, "item_code_looks_like_sentence"
    if "\n" in s:
        return None, "item_code_contains_newline"
    return s, None


def _parse_decimal(text: str) -> Decimal | None:
    cleaned = text.replace(",", "").replace("INR", "").replace("₹", "").strip()
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


# Leading standalone number at the start of a QTY cell. Accepts ints, decimals
# and comma-grouped thousands ("6", "6.5", "1,234", "1,234.56"); the number
# must be followed by whitespace or end of string so a token like "6mm" (part
# of a description that leaked) does NOT match.
_QTY_LEADING_RE = re.compile(r"^\s*([0-9][0-9,]*(?:\.[0-9]+)?)(?=\s|$)")


def _parse_boq_qty_cell(text: str) -> tuple[Decimal | None, str | None]:
    """Extract a quantity from a BOQ row's QTY-column text.

    The column is already isolated by x-coordinate (``_detect_boq_columns``);
    this function only parses the text found inside it.

    Priority:
      1. The whole cell parses as one Decimal — the normal case. Returns
         ``(value, None)``.
      2. The cell starts with a standalone number followed by amendment /
         narrative text (e.g. ``"6 Revised and final quantity stated as 6."``).
         The leading number is used and a ``quantity_cell_has_trailing_text``
         warning is attached so reviewers can see what was discarded. The
         trailing text itself is never substituted for the quantity.
      3. No usable leading number — returns ``(None, "non_numeric_quantity:...")``.

    Empty / whitespace-only input returns ``(None, "missing_quantity")``.
    """
    s = (text or "").strip()
    if not s:
        return None, "missing_quantity"
    strict = _parse_decimal(s)
    if strict is not None:
        return strict, None
    m = _QTY_LEADING_RE.match(s)
    if m:
        leading = _parse_decimal(m.group(1))
        if leading is not None:
            return leading, "quantity_cell_has_trailing_text"
    return None, f"non_numeric_quantity:{s}"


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


_QUOTE_REF_RE = re.compile(r"quotation\s*ref\s*[:\-]\s*(.+)", re.I)
_DATE_RE = re.compile(
    # 06-Dec-2026 / 06 Dec 2026 / 2026-12-06 / 06/12/2026 / 6 December 2026
    r"(?:\d{1,2}[\s\-/][A-Za-z]{3,9}[\s\-/]\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[\-/]\d{1,2}[\-/]\d{2,4})"
)


def _extract_quote_header_meta(spans: list[_Span]) -> dict[str, Any]:
    """Extract header metadata (ref/currency/tax/date/boq-ref).

    Comparisons are case-insensitive — supplier templates vary between
    "QUOTATION REF:" (synthetic all-caps) and "Quotation Ref:" (mixed case).
    A "Currency:" value is accepted either on a pipe-delimited header line or
    on a standalone line of its own.
    """
    meta: dict[str, Any] = {
        "quotation_ref": None, "currency": None, "tax_rate": None,
        "boq_ref": None, "quotation_date": None,
    }
    for s in spans:
        # Headers sit at the top of page 1 only.
        if s.page_no != 1 or s.y0 > 180:
            continue
        txt = s.text
        low = txt.lower()

        if meta["quotation_ref"] is None:
            m = _QUOTE_REF_RE.search(txt)
            if m:
                # Strip any trailing pipe-delimited metadata that landed on
                # the same span (defensive — most layouts keep it separate).
                meta["quotation_ref"] = m.group(1).split("|", 1)[0].strip() or None

        if "boq ref:" in low or "currency:" in low or "tax:" in low:
            for part in [p.strip() for p in txt.split("|")]:
                lp = part.lower()
                if lp.startswith("boq ref:"):
                    meta["boq_ref"] = part[len("boq ref:"):].strip() or None
                elif lp.startswith("currency:"):
                    meta["currency"] = part[len("currency:"):].strip() or None
                elif lp.startswith("tax:"):
                    m = _TAX_RE.search(part)
                    if m:
                        try:
                            meta["tax_rate"] = Decimal(m.group(1))
                        except InvalidOperation:
                            pass

        if meta["quotation_date"] is None and "date" in low:
            m = _DATE_RE.search(txt)
            if m:
                meta["quotation_date"] = m.group(0)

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

    # Prefer header-driven columns so real buyer PDFs with a different grid
    # (e.g. "BOQ Line | Item Description | Qty | Unit | Unit Price (BTN) |
    # Line Total (BTN) | Supplier Response / Notes") parse correctly. Fall
    # back to the synthetic layout so existing coverage stays green.
    detected_cols, header_currency = _detect_quote_columns(spans)
    cols = detected_cols or _QUOTE_COLUMNS
    if meta.get("currency") is None and header_currency:
        meta["currency"] = header_currency

    rows = _find_row_boundaries(spans, cols)
    items: list[ParsedQuoteItem] = []

    for (page_no, y_start, y_end, line_no) in rows:
        by_col = _collect_row(spans, page_no, y_start, y_end, cols)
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
        price_spans = by_col["price"]
        unit_price, currency_cell, discount_pct = _parse_price_cell(price_spans)
        if not price_spans:
            warnings.append("missing_price")
        elif unit_price is None:
            raw = " ".join(s.text for s in price_spans)
            warnings.append(f"non_numeric_price:{raw}")
        currency = currency_cell or meta.get("currency")

        # Lead time + warranty — both optional in header-driven layouts.
        lead_text = " ".join(s.text for s in by_col.get("lead", [])).strip()
        lead_time_weeks = _parse_lead_weeks(lead_text) if lead_text else None
        if lead_text and lead_time_weeks is None:
            warnings.append(f"non_numeric_lead:{lead_text}")

        warr_text = " ".join(s.text for s in by_col.get("warr", [])).strip()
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
            "raw_text": _row_raw_text(by_col, list(cols)),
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
        quotation_date=meta.get("quotation_date"),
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

    # Prefer column bounds derived from the PDF's own header row — hardcoded
    # x-bands only match the synthetic template. Real buyer BOQs vary and
    # the synthetic layout can push unrelated text (e.g. a Department name)
    # into the ``code`` x-band and leave ``qty`` empty. Fall back to the
    # synthetic layout so existing coverage stays green.
    cols = _detect_boq_columns(spans) or _BOQ_COLUMNS
    has_code_col = "code" in cols

    rows = _find_row_boundaries(spans, cols)
    items: list[ParsedBoqItem] = []

    for (page_no, y_start, y_end, line_no) in rows:
        by_col = _collect_row(spans, page_no, y_start, y_end, cols)
        warnings: list[str] = []

        item_code: str | None = None
        if has_code_col:
            item_code_raw = (
                " ".join(s.text for s in by_col.get("code", [])).strip() or None
            )
            if item_code_raw is not None:
                item_code, code_warn = _validate_item_code(item_code_raw)
                if code_warn:
                    warnings.append(code_warn)

        desc_spans = by_col["desc"]
        description = desc_spans[0].text if desc_spans else None
        specification = " ".join(s.text for s in desc_spans[1:]).strip() or None
        if description is None:
            warnings.append("missing_description")

        qty_text = " ".join(s.text for s in by_col["qty"]).strip()
        quantity, qty_warn = _parse_boq_qty_cell(qty_text)
        if qty_warn:
            warnings.append(qty_warn)

        unit_text = " ".join(s.text for s in by_col["unit"]).strip()
        unit = unit_text or None
        if not unit:
            warnings.append("missing_unit")
        elif unit.lower() not in _KNOWN_UNITS:
            warnings.append(f"non_standard_unit:{unit}")

        source_ref = {
            "page_no": page_no,
            "line_no": line_no,
            "raw_text": _row_raw_text(by_col, list(cols)),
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
