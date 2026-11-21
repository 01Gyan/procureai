"""PDF text extraction using PyMuPDF.

Opens a PDF and returns its per-page text. Deliberately narrow: no OCR, no
classification, no interpretation — downstream services handle that with the
raw extracted text as input.

Any failure is raised as ``ExtractionError`` with a short, machine-readable
reason code so the API layer can mark the document as 'failed' without
crashing the process.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

try:
    PYMUPDF_VERSION: str = pymupdf.version[0]
except Exception:  # pragma: no cover
    PYMUPDF_VERSION = "unknown"


# Only PDFs are supported here. CSV / XLSX parsing lives in its own service
# when that work lands.
SUPPORTED_EXTENSIONS: set[str] = {".pdf"}


class ExtractionError(Exception):
    """Raised when extraction cannot complete.

    The message is a short reason code (e.g. ``"open_failed:FileDataError"``)
    so the API layer can expose a safe, non-sensitive string to the caller
    and future ML can key on it.
    """


@dataclass(frozen=True)
class PageText:
    page_no: int   # 1-based, matches how humans cite documents
    text: str


@dataclass(frozen=True)
class ExtractionResult:
    page_count: int
    pages: list[PageText]
    chars: int

    def to_json(self) -> dict[str, Any]:
        return {
            "page_count": self.page_count,
            "pages": [{"page_no": p.page_no, "text": p.text} for p in self.pages],
            "chars": self.chars,
        }


def extract_pdf_text(path: Path) -> ExtractionResult:
    """Open the PDF at ``path`` and return per-page text.

    Raises ``ExtractionError`` with a reason code on any failure. Never raises
    PyMuPDF-specific exceptions to callers.
    """
    if not path.is_file():
        raise ExtractionError("file_not_found")

    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ExtractionError(f"unsupported_extension:{ext}")

    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # noqa: BLE001 — any PyMuPDF open failure is a soft fail
        raise ExtractionError(f"open_failed:{exc.__class__.__name__}") from exc

    try:
        page_count = doc.page_count
        if page_count == 0:
            raise ExtractionError("empty_pdf")

        pages: list[PageText] = []
        total_chars = 0
        for idx in range(page_count):
            try:
                raw = doc[idx].get_text()
            except Exception as exc:  # noqa: BLE001
                raise ExtractionError(
                    f"page_read_failed:{idx + 1}:{exc.__class__.__name__}"
                ) from exc
            text = (raw or "").strip()
            pages.append(PageText(page_no=idx + 1, text=text))
            total_chars += len(text)
    finally:
        doc.close()

    if total_chars == 0:
        # PDF opened and had pages, but no text layer. Likely a scanned
        # image — OCR is explicitly out of scope at this stage.
        raise ExtractionError("no_text_layer")

    return ExtractionResult(page_count=page_count, pages=pages, chars=total_chars)
