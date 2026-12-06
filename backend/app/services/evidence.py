"""T26 — evidence location and verification.

Pure functions over ``Document.extracted`` (the page-indexed text the
extraction step persisted). They answer one question honestly: can the
cited text actually be found in the cited source?

* ``located``        — the text was found; page + excerpt are returned.
* ``not_located``    — the source is readable but the text is not in it.
* ``unreadable``     — no usable text (extraction failed / scanned / missing).
* ``reference_only`` — the source is structured (Excel / CSV / DOCX metadata
  or a DB row) with no page-text index; the reference stands, but the text
  was NOT re-verified.

Nothing here fabricates a page number or excerpt.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.specialists.contract import (
    VERIFICATION_LOCATED,
    VERIFICATION_NOT_LOCATED,
    VERIFICATION_REFERENCE_ONLY,
    VERIFICATION_UNREADABLE,
)

EXCERPT_RADIUS = 80
_WS = re.compile(r"\s+")


@dataclass(frozen=True)
class LocateResult:
    verification: str
    page_no: int | None = None
    excerpt: str | None = None
    note: str | None = None

    def as_source_ref(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verification": self.verification}
        if self.page_no is not None:
            out["page_no"] = self.page_no
        if self.excerpt is not None:
            out["excerpt"] = self.excerpt
        return out


def normalize_text(value: str) -> str:
    """Case-fold, NFKC-normalise (² → 2, ﬁ → fi) and collapse whitespace."""
    s = unicodedata.normalize("NFKC", value or "")
    return _WS.sub(" ", s).strip().casefold()


def _pages(extracted: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    if not extracted or extracted.get("error"):
        return None
    pages = extracted.get("pages")
    if not isinstance(pages, list):
        return None
    return [p for p in pages if isinstance(p, dict) and isinstance(p.get("text"), str)]


def has_text_index(extracted: dict[str, Any] | None) -> bool:
    pages = _pages(extracted)
    return bool(pages) and any(p["text"].strip() for p in pages)


def locate_text(
    extracted: dict[str, Any] | None,
    needle: str | None,
    *,
    page_no: int | None = None,
) -> LocateResult:
    """Find ``needle`` in the extracted pages (preferred page first)."""
    if not extracted or extracted.get("error"):
        reason = extracted.get("error") if extracted else "not_extracted"
        return LocateResult(VERIFICATION_UNREADABLE, note=f"source has no usable text ({reason})")
    pages = _pages(extracted)
    if pages is None:
        return LocateResult(
            VERIFICATION_REFERENCE_ONLY,
            note="structured document without a page-text index; text not re-verified",
        )
    if not any(p["text"].strip() for p in pages):
        return LocateResult(VERIFICATION_UNREADABLE, note="pages contain no text")
    target = normalize_text(needle or "")
    if not target:
        return LocateResult(VERIFICATION_NOT_LOCATED, note="empty search text")

    ordered = sorted(pages, key=lambda p: 0 if p.get("page_no") == page_no else 1)
    for page in ordered:
        hay = normalize_text(page["text"])
        idx = hay.find(target)
        if idx >= 0:
            start = max(0, idx - EXCERPT_RADIUS)
            end = min(len(hay), idx + len(target) + EXCERPT_RADIUS)
            excerpt = ("…" if start > 0 else "") + hay[start:end] + ("…" if end < len(hay) else "")
            return LocateResult(VERIFICATION_LOCATED, page_no=page.get("page_no"), excerpt=excerpt)
    return LocateResult(VERIFICATION_NOT_LOCATED, note="text not found in any extracted page")


def verify_source_ref(
    extracted: dict[str, Any] | None, source_ref: dict[str, Any] | None,
) -> LocateResult:
    """Re-verify a parser ``source_ref`` ({page_no, line_no, raw_text}) against the text."""
    if not source_ref:
        return LocateResult(VERIFICATION_NOT_LOCATED, note="no source reference recorded")
    raw = source_ref.get("raw_text")
    page = source_ref.get("page_no")
    if isinstance(raw, str) and raw.strip():
        result = locate_text(extracted, raw, page_no=page if isinstance(page, int) else None)
        if result.verification == VERIFICATION_UNREADABLE and page is not None:
            return LocateResult(VERIFICATION_REFERENCE_ONLY, page_no=page, note=result.note)
        return result
    return LocateResult(
        VERIFICATION_REFERENCE_ONLY,
        page_no=page if isinstance(page, int) else None,
        note="reference has no raw text to re-verify",
    )


__all__ = ["LocateResult", "has_text_index", "locate_text", "normalize_text", "verify_source_ref"]
