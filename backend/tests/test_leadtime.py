"""T20 lead-time — pure-function tests (no DB).

Covers the statistical core in ``app/services/leadtime.py``: percentile,
relative MAD, the 80% log-normal prediction interval, pool selection,
confidence scaling, quote-vs-history verdicts, and honest handling of
insufficient / absent history. The algorithm is NOT changed here.
"""

from __future__ import annotations

import pytest

from app.services.leadtime import (
    BASIS_CATEGORY,
    BASIS_NONE,
    BASIS_QUOTED,
    BASIS_SUPPLIER,
    BASIS_SUPPLIER_CATEGORY,
    estimate_lead_time,
    percentile,
    prediction_interval,
    relative_mad,
)


# ---- percentile ----------------------------------------------------------


def test_percentile_empty_raises():
    with pytest.raises(ValueError):
        percentile([], 0.5)


def test_percentile_single_value_is_that_value():
    assert percentile([5.0], 0.0) == 5.0
    assert percentile([5.0], 1.0) == 5.0


def test_percentile_endpoints_and_interpolation():
    s = [10.0, 20.0, 30.0, 40.0]
    assert percentile(s, 0.0) == 10.0
    assert percentile(s, 1.0) == 40.0
    assert percentile(s, 0.5) == pytest.approx(25.0)


# ---- relative MAD --------------------------------------------------------


def test_relative_mad_zero_for_identical_values():
    assert relative_mad([10, 10, 10]) == 0.0


def test_relative_mad_none_when_median_not_positive():
    assert relative_mad([0, 0, 0]) is None


def test_relative_mad_known_value():
    # median 20, abs-devs [10,0,10] -> MAD 10 -> 10/20 = 0.5
    assert relative_mad([10, 20, 30]) == 0.5


# ---- prediction interval -------------------------------------------------


def test_prediction_interval_orders_low_mid_high():
    lo, mid, hi = prediction_interval([10, 12, 14, 11, 13])
    assert lo <= mid <= hi
    assert mid == 12.0  # expected = empirical median


def test_prediction_interval_collapses_when_no_dispersion():
    lo, mid, hi = prediction_interval([70, 70, 70, 70])
    assert (lo, mid, hi) == pytest.approx((70.0, 70.0, 70.0))


# ---- pool selection ------------------------------------------------------


def test_prefers_supplier_category_pool():
    est = estimate_lead_time(
        supplier_category=[10, 12, 14, 11, 13],
        supplier_any=[100, 100, 100],
        category_any=[200, 200, 200],
        quoted_weeks=None,
    )
    assert est.basis == BASIS_SUPPLIER_CATEGORY
    assert est.sample_size == 5
    assert est.expected_days == 12


def test_falls_back_to_supplier_then_category():
    s = estimate_lead_time(supplier_category=[], supplier_any=[20, 22, 24], category_any=[30, 32, 34], quoted_weeks=None)
    assert s.basis == BASIS_SUPPLIER
    c = estimate_lead_time(supplier_category=[], supplier_any=[], category_any=[30, 32, 34], quoted_weeks=None)
    assert c.basis == BASIS_CATEGORY
    # Using other suppliers' deliveries must be flagged for review, never silent.
    assert any("not based on this supplier" in r for r in c.review_reasons)


# ---- confidence scaling --------------------------------------------------


def test_confidence_is_documented_heuristic_value():
    est = estimate_lead_time(
        supplier_category=[10, 11, 12, 13, 14], supplier_any=[], category_any=[], quoted_weeks=None,
    )
    # base 0.80 * (0.6 + 0.4*min(1, 5/10)) = 0.64; dispersion low -> no penalty.
    assert est.confidence == 0.64


def test_high_dispersion_lowers_confidence():
    tight = estimate_lead_time(supplier_category=[30, 31, 30, 29, 30, 31, 30, 29, 30, 31], supplier_any=[], category_any=[], quoted_weeks=None)
    wide = estimate_lead_time(supplier_category=[5, 60, 8, 90, 7, 70, 6, 80, 9, 100], supplier_any=[], category_any=[], quoted_weeks=None)
    assert wide.confidence < tight.confidence


# ---- quote vs history ----------------------------------------------------


def test_quote_vs_history_verdicts():
    base = dict(supplier_category=[70, 70, 70, 70], supplier_any=[], category_any=[])
    assert estimate_lead_time(**base, quoted_weeks=1).quote_vs_history == "optimistic"   # 7d < 70d
    assert estimate_lead_time(**base, quoted_weeks=10).quote_vs_history == "consistent"  # 70d in range
    assert estimate_lead_time(**base, quoted_weeks=100).quote_vs_history == "conservative"  # 700d > 70d


def test_optimistic_quote_triggers_review():
    est = estimate_lead_time(supplier_category=[70, 70, 70, 70], supplier_any=[], category_any=[], quoted_weeks=1)
    assert any("shorter than the historical low" in r for r in est.review_reasons)


# ---- insufficient / absent history ---------------------------------------


def test_insufficient_history_with_quote_is_labelled_assumption():
    est = estimate_lead_time(supplier_category=[10, 12], supplier_any=[10, 12], category_any=[], quoted_weeks=4)
    assert est.basis == BASIS_QUOTED
    assert est.expected_days == 28
    assert est.confidence == 0.3
    assert est.assumptions  # explicitly marked unverified
    assert est.review_reasons


def test_no_history_and_no_quote_cannot_estimate():
    est = estimate_lead_time(supplier_category=[], supplier_any=[], category_any=[], quoted_weeks=None)
    assert est.basis == BASIS_NONE
    assert est.expected_days is None          # never a fabricated 0
    assert est.confidence == 0.0
    assert any("cannot estimate" in r for r in est.review_reasons)
