"""T26 evidence location — pure-function tests (no DB).

Covers ``app/services/evidence.py``: honest location of cited text in the
persisted page index, and the distinct verdicts for readable-but-absent,
unreadable and structured (reference-only) sources. Nothing may fabricate a
page number or excerpt.
"""

from __future__ import annotations

from app.services.evidence import (
    has_text_index,
    locate_text,
    verify_source_ref,
)
from app.specialists.contract import (
    VERIFICATION_LOCATED,
    VERIFICATION_NOT_LOCATED,
    VERIFICATION_REFERENCE_ONLY,
    VERIFICATION_UNREADABLE,
)

EXTRACTED = {"pages": [
    {"page_no": 1, "text": "Cover sheet — tender for 400V switchgear"},
    {"page_no": 2, "text": "Item 4: XLPE insulated cable, 4 mm² copper conductor, 1.1 kV grade"},
]}


# ---- locate_text ---------------------------------------------------------


def test_located_returns_page_and_excerpt():
    r = locate_text(EXTRACTED, "4 mm² copper conductor")
    assert r.verification == VERIFICATION_LOCATED
    assert r.page_no == 2 and "copper conductor" in r.excerpt


def test_preferred_page_is_searched_first():
    both = {"pages": [{"page_no": 1, "text": "shared term"}, {"page_no": 2, "text": "shared term"}]}
    assert locate_text(both, "shared term", page_no=2).page_no == 2


def test_readable_but_absent_is_not_located_no_fabrication():
    r = locate_text(EXTRACTED, "aluminium armoured 11kV")
    assert r.verification == VERIFICATION_NOT_LOCATED
    assert r.page_no is None and r.excerpt is None


def test_extraction_error_is_unreadable():
    assert locate_text({"error": "no_text_layer"}, "anything").verification == VERIFICATION_UNREADABLE


def test_structured_source_without_pages_is_reference_only():
    assert locate_text({"rows": 3}, "anything").verification == VERIFICATION_REFERENCE_ONLY


def test_empty_needle_is_not_located():
    assert locate_text(EXTRACTED, "   ").verification == VERIFICATION_NOT_LOCATED


# ---- has_text_index ------------------------------------------------------


def test_has_text_index_true_only_with_real_text():
    assert has_text_index(EXTRACTED) is True
    assert has_text_index({"pages": [{"page_no": 1, "text": "   "}]}) is False
    assert has_text_index({"error": "x"}) is False


# ---- verify_source_ref ---------------------------------------------------


def test_verify_source_ref_relocates_raw_text():
    ref = {"page_no": 2, "raw_text": "XLPE insulated cable"}
    r = verify_source_ref(EXTRACTED, ref)
    assert r.verification == VERIFICATION_LOCATED and r.page_no == 2


def test_verify_source_ref_without_raw_text_is_reference_only():
    r = verify_source_ref(EXTRACTED, {"page_no": 5})
    assert r.verification == VERIFICATION_REFERENCE_ONLY and r.page_no == 5


def test_verify_source_ref_missing_is_not_located():
    assert verify_source_ref(EXTRACTED, None).verification == VERIFICATION_NOT_LOCATED
