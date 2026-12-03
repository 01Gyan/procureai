"""Shared helpers for quotation parsers across XLS/XLSX/CSV/DOCX.

Quotation parsing is DELIBERATELY distinct from BOQ parsing — the alias set
and metadata scan here are specific to supplier quotations. Do NOT reuse
BOQ aliases: a BOQ "Estimated Rate" is the authority's reference figure
while a quotation "Unit Price" is the bidder's offer. Conflating them
would let demo code silently treat the authority's rate as a supplier bid.

Numeric parsing honours the project's non-invention rule: missing tax /
freight / discount values are reported as ``None`` with a warning, never
imputed to zero.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation


_QUOTE_HEADER_ALIASES: dict[str, set[str]] = {
    "line":         {"sl", "sl no", "sl. no", "s no", "s.no", "sr no", "sr. no",
                     "item no", "line no", "no"},
    "desc":         {"item description", "description", "particulars", "item",
                     "scope of work"},
    "qty":          {"quantity", "qty", "qnty"},
    "unit":         {"unit", "units", "uom"},
    "unit_price":   {"unit price", "rate", "price", "quoted price",
                     "quoted rate", "basic rate", "bid rate", "offer price"},
    "currency":     {"currency", "ccy", "curr"},
    "discount_pct": {"discount", "disc", "disc %", "discount %", "discount pct",
                     "discount percent"},
    "tax_pct":      {"tax", "tax %", "tax pct", "gst", "gst %", "vat", "vat %"},
    "freight":      {"freight", "freight charges"},
    "lead":         {"lead", "lead time", "lead weeks", "lead (weeks)",
                     "delivery", "delivery (weeks)"},
    "warranty":     {"warranty", "warr", "warranty months", "warranty (months)"},
    "line_total":   {"line total", "amount", "total", "value", "total amount"},
    "exclusions":   {"exclusions", "excl", "excludes", "exclusion"},
}


def _norm(s: str) -> str:
    text = " ".join((s or "").lower().replace("\n", " ").split())
    while text and text[-1] in ".:,;/ ":
        text = text[:-1]
    return text.strip()


def match_quote_header(text: str) -> str | None:
    """Prefix-match on normalised header; longest alias wins."""
    n = _norm(text)
    if not n:
        return None
    best: str | None = None
    best_len = 0
    for canonical, aliases in _QUOTE_HEADER_ALIASES.items():
        for a in aliases:
            if (n == a or n.startswith(a + " ")) and len(a) > best_len:
                best = canonical
                best_len = len(a)
    return best


def try_number(text) -> Decimal | None:
    """Parse '1,234.50' / '10' / '10.00' / 'INR 10,900.00'. Strips thousands
    commas + 'INR' / '₹' prefixes. Returns None on any failure."""
    if text is None:
        return None
    s = str(text).strip()
    # Strip common currency prefixes before any comma cleanup.
    for pre in ("INR", "inr", "Rs.", "Rs", "₹"):
        if s.startswith(pre):
            s = s[len(pre):].strip()
    s = s.replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except (InvalidOperation, ValueError):
        return None


_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%?")


def try_percent(text) -> Decimal | None:
    """Parse '18%', '18 %', '18', '0.18' (with trailing %? → treat as percent).
    Returns the integer percent value (e.g. '18%' → Decimal('18')).
    Returns None when the cell is empty / unparseable so missing tax /
    discount is NEVER silently coerced to 0."""
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _PCT_RE.match(s)
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except (InvalidOperation, ValueError):
        return None


_LEAD_RE = re.compile(r"\s*(\d+)\s*w", re.I)
_WARR_RE = re.compile(r"\s*(\d+)\s*m", re.I)


def try_lead_weeks(text) -> int | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _LEAD_RE.match(s)
    if m:
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            return None
    try:
        return int(Decimal(s))
    except (InvalidOperation, ValueError, TypeError):
        return None


def try_warr_months(text) -> int | None:
    if text is None:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _WARR_RE.match(s)
    if m:
        try:
            return int(m.group(1))
        except (TypeError, ValueError):
            return None
    try:
        return int(Decimal(s))
    except (InvalidOperation, ValueError, TypeError):
        return None


# ---- Document-level metadata scan --------------------------------------


_META_MARKERS = {
    "quotation_ref": {"quotation ref", "quote ref", "quotation no",
                      "quote no", "ref no", "reference no"},
    "supplier":      {"supplier", "vendor", "company", "firm", "bidder",
                      "supplier name", "vendor name"},
    "currency":      {"currency", "ccy"},
    "tax":           {"tax", "gst", "vat", "tax rate"},
}


def scan_metadata(rows: list[list[str]], limit: int = 30) -> dict[str, str]:
    """Scan the first ``limit`` rows for metadata markers. Returns a dict
    with any of {"quotation_ref","supplier","currency","tax_pct"} that
    were found. Missing keys are left out — callers emit explicit
    warnings rather than inventing defaults.

    Supports two shapes per row:
      1. ``["Supplier:", "Demo Electrical Supplies"]`` — marker in cell A,
         value in the next non-empty cell.
      2. ``["Supplier: Demo Electrical Supplies"]`` — marker and value in
         one cell, separated by a colon.
    """
    out: dict[str, str] = {}
    for row in rows[:limit]:
        for col_idx, cell in enumerate(row):
            if not cell:
                continue
            text = str(cell).strip()
            n = _norm(text)
            for key, aliases in _META_MARKERS.items():
                if key in out:
                    continue
                # Shape 1: whole cell matches alias (next cell has the value).
                if n in aliases:
                    for later in row[col_idx + 1:]:
                        if later:
                            val = str(later).strip()
                            if val:
                                out[_meta_key(key)] = val
                                break
                    continue
                # Shape 2: "Marker: Value" in the same cell.
                for a in aliases:
                    if n.startswith(a + " ") or n.startswith(a + ":"):
                        # Extract everything after the first colon.
                        if ":" in text:
                            _, _, rhs = text.partition(":")
                            val = rhs.strip()
                        else:
                            val = text[len(a):].lstrip(" :\t")
                        if val:
                            out[_meta_key(key)] = val
                        break
    # Normalise tax to a numeric-string if parseable.
    if "tax_pct" in out:
        parsed = try_percent(out["tax_pct"])
        if parsed is not None:
            out["tax_pct"] = str(parsed)
    return out


def _meta_key(key: str) -> str:
    return "tax_pct" if key == "tax" else key


def find_header_row(
    rows: list[list[str]], limit: int = 30,
) -> tuple[int | None, dict[str, int]]:
    """First row (within ``limit``) with ≥3 recognised quote headers."""
    for i, row in enumerate(rows[:limit]):
        mapping: dict[str, int] = {}
        for col_idx, value in enumerate(row):
            if not value:
                continue
            canonical = match_quote_header(str(value))
            if canonical and canonical not in mapping:
                mapping[canonical] = col_idx
        if len(mapping) >= 3:
            return i, mapping
    return None, {}
