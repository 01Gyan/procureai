"""T29 — OCR fallback for scanned PDFs.

Engine: Tesseract through PyMuPDF's built-in binding (``Page.get_textpage_ocr``).
PyMuPDF ships the engine; it needs Tesseract's language data (``tessdata``)
from a local Tesseract install or ``TESSDATA_PREFIX``. No cloud OCR is used.
When tessdata is absent, OCR is reported as UNAVAILABLE and the document
keeps the existing ``no_text_layer`` failure — nothing is guessed.

OCR text is lower-trust than a born-digital text layer: every page gets a
quality score and low-quality pages require human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import pymupdf

OCR_LANGUAGE = "eng"
OCR_DPI = 300
MAX_OCR_PAGES = 50          # bound request time; longer files go to the async worker
LOW_QUALITY_THRESHOLD = 0.6

_TOKEN = re.compile(r"\S+")
_WORDLIKE = re.compile(r"^[A-Za-z][A-Za-z.\-']*$|^\d+(?:[.,]\d+)*[A-Za-z%²°]*$")


@lru_cache(maxsize=1)
def ocr_status() -> tuple[bool, str]:
    """(available, reason). Cached: ``get_tessdata`` spawns a subprocess."""
    try:
        tessdata = pymupdf.get_tessdata()
    except Exception:  # noqa: BLE001 — RuntimeError when Tesseract is not installed
        return False, "tesseract_not_installed"
    if not tessdata or not (Path(tessdata) / f"{OCR_LANGUAGE}.traineddata").is_file():
        return False, f"tessdata_missing_{OCR_LANGUAGE}"
    return True, "available"


def page_quality(text: str) -> tuple[float, list[str]]:
    """Heuristic 0..1 score from token shape; not a calibrated accuracy."""
    tokens = _TOKEN.findall(text)
    issues: list[str] = []
    if len(text.strip()) < 20:
        return 0.0, ["too_little_text"]
    alnum = sum(ch.isalnum() for ch in text) / max(1, sum(not ch.isspace() for ch in text))
    wordlike = sum(bool(_WORDLIKE.match(t.strip(",;:()[]"))) for t in tokens) / max(1, len(tokens))
    if alnum < 0.7:
        issues.append("many_symbols")
    if wordlike < 0.6:
        issues.append("few_wordlike_tokens")
    return round(0.5 * alnum + 0.5 * wordlike, 3), issues


@dataclass
class OcrResult:
    page_count: int
    pages: list[dict[str, Any]]
    chars: int
    page_quality: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False

    @property
    def mean_quality(self) -> float:
        scored = [p["score"] for p in self.page_quality if p["chars"]]
        return round(sum(scored) / len(scored), 3) if scored else 0.0

    @property
    def low_quality_pages(self) -> list[int]:
        return [p["page_no"] for p in self.page_quality if p["chars"] and p["score"] < LOW_QUALITY_THRESHOLD]

    def to_json(self, *, engine: str) -> dict[str, Any]:
        return {
            "page_count": self.page_count,
            "pages": self.pages,
            "chars": self.chars,
            "ocr": {
                "used": True, "engine": engine, "language": OCR_LANGUAGE, "dpi": OCR_DPI,
                "mean_quality": self.mean_quality, "page_quality": self.page_quality,
                "low_quality_pages": self.low_quality_pages, "truncated": self.truncated,
                "review_required": bool(self.low_quality_pages) or self.truncated,
            },
        }


def ocr_pdf(path: Path, *, max_pages: int = MAX_OCR_PAGES) -> OcrResult:
    """OCR every page (up to ``max_pages``). Caller must check ``ocr_status`` first."""
    doc = pymupdf.open(path)
    try:
        n = doc.page_count
        pages: list[dict[str, Any]] = []
        quality: list[dict[str, Any]] = []
        total = 0
        for idx in range(min(n, max_pages)):
            page = doc[idx]
            tp = page.get_textpage_ocr(language=OCR_LANGUAGE, dpi=OCR_DPI, full=True)
            text = (page.get_text(textpage=tp) or "").strip()
            score, issues = page_quality(text)
            pages.append({"page_no": idx + 1, "text": text})
            quality.append({"page_no": idx + 1, "chars": len(text), "score": score, "issues": issues})
            total += len(text)
        return OcrResult(n, pages, total, quality, truncated=n > max_pages)
    finally:
        doc.close()


def engine_tag() -> str:
    return f"pymupdf-{pymupdf.version[0]}+tesseract"


__all__ = [
    "LOW_QUALITY_THRESHOLD",
    "MAX_OCR_PAGES",
    "OcrResult",
    "engine_tag",
    "ocr_pdf",
    "ocr_status",
    "page_quality",
]
