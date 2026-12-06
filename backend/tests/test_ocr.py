"""T29 OCR fallback — detection + quality scoring (no DB, no Tesseract).

Tests the pure helpers in ``app/services/ocr.py``: honest availability
reporting, the page-quality heuristic, and the ``OcrResult`` aggregates.
``ocr_pdf`` is not run (it needs a scanned PDF and a Tesseract install).
"""

from __future__ import annotations

from app.services.ocr import (
    LOW_QUALITY_THRESHOLD,
    OcrResult,
    ocr_status,
    page_quality,
)


# ---- availability --------------------------------------------------------


def test_ocr_status_is_honest_tuple():
    available, reason = ocr_status()
    assert isinstance(available, bool) and reason
    # Never reported available without a concrete 'available' reason.
    assert (reason == "available") == available


# ---- page quality --------------------------------------------------------


def test_empty_or_tiny_text_scores_zero():
    assert page_quality("") == (0.0, ["too_little_text"])
    assert page_quality("short") == (0.0, ["too_little_text"])


def test_clean_prose_scores_high_with_no_issues():
    score, issues = page_quality("The quick brown fox jumps over the lazy dog today")
    assert score >= 0.9 and issues == []


def test_symbol_garbage_is_flagged_low():
    score, issues = page_quality("@#$%^&*()_+<>?:{}|~`!@#$%^&*()_+<>?xx")
    assert score < LOW_QUALITY_THRESHOLD
    assert "many_symbols" in issues and "few_wordlike_tokens" in issues


# ---- OcrResult aggregates ------------------------------------------------


def _result() -> OcrResult:
    return OcrResult(
        page_count=3, pages=[], chars=150,
        page_quality=[
            {"page_no": 1, "chars": 100, "score": 0.9, "issues": []},
            {"page_no": 2, "chars": 50, "score": 0.4, "issues": ["few_wordlike_tokens"]},
            {"page_no": 3, "chars": 0, "score": 0.0, "issues": ["too_little_text"]},
        ],
    )


def test_mean_quality_ignores_empty_pages():
    assert _result().mean_quality == 0.65  # mean of 0.9 and 0.4, page 3 (0 chars) excluded


def test_low_quality_pages_lists_scored_pages_below_threshold():
    assert _result().low_quality_pages == [2]  # page 3 has no chars, not counted


def test_to_json_marks_review_required_when_low_quality_present():
    out = _result().to_json(engine="pymupdf+tesseract")
    assert out["ocr"]["used"] is True
    assert out["ocr"]["engine"] == "pymupdf+tesseract"
    assert out["ocr"]["low_quality_pages"] == [2]
    assert out["ocr"]["review_required"] is True


def test_mean_quality_zero_when_no_scored_pages():
    empty = OcrResult(page_count=1, pages=[], chars=0, page_quality=[{"page_no": 1, "chars": 0, "score": 0.0, "issues": ["too_little_text"]}])
    assert empty.mean_quality == 0.0
