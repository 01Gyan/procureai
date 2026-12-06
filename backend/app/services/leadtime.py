"""T20 — explainable lead-time estimation from delivery history (pure).

Method (statistical, deterministic, no ML model):

1. Pick the most specific history pool with at least ``MIN_SAMPLES``
   completed deliveries: same supplier + same category → same supplier →
   same category (other suppliers). Each sample is
   ``delivered_on − ordered_on`` in calendar days.
2. Range: an 80% *prediction* interval for the next delivery, computed in
   log-days as mean ± t(0.90, n−1)·s·√(1 + 1/n) (lead times are
   right-skewed). Expected = empirical median. The earlier empirical
   p10/p90 (or min/max) range described past deliveries, not the next one,
   and covered only 68% of held-out deliveries in T21 (n of 3–20).
3. Confidence is a documented heuristic, NOT a calibrated probability:
   a base per pool (0.80 / 0.70 / 0.50) scaled by sample size and
   penalised for dispersion (MAD / median). T21 measures interval
   coverage on labelled data; the number here is not claimed as accuracy.
4. With no usable history the supplier-quoted lead time is reported as an
   *assumption* (confidence 0.30, human review) — never as history.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import exp, log, sqrt
from statistics import fmean, median, stdev

MIN_SAMPLES = 3
# one-sided 0.90 Student-t quantiles by degrees of freedom (n − 1); ≥ 31 → normal
_T90 = {2: 1.886, 3: 1.638, 4: 1.533, 5: 1.476, 6: 1.440, 7: 1.415, 8: 1.397, 9: 1.383, 10: 1.372,
        11: 1.363, 12: 1.356, 13: 1.350, 14: 1.345, 15: 1.341, 16: 1.337, 17: 1.333, 18: 1.330,
        19: 1.328, 20: 1.325, 25: 1.316, 30: 1.310}

BASIS_SUPPLIER_CATEGORY = "supplier_category_history"
BASIS_SUPPLIER = "supplier_history"
BASIS_CATEGORY = "category_history"
BASIS_QUOTED = "quoted_only"
BASIS_NONE = "insufficient"

_BASE_CONFIDENCE = {
    BASIS_SUPPLIER_CATEGORY: 0.80,
    BASIS_SUPPLIER: 0.70,
    BASIS_CATEGORY: 0.50,
}


@dataclass(frozen=True)
class LeadTimeEstimate:
    basis: str
    sample_size: int
    min_days: int | None
    expected_days: int | None
    max_days: int | None
    confidence: float
    dispersion: float | None
    quoted_days: int | None
    quote_vs_history: str | None
    factors: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)


def percentile(sorted_values: list[float], q: float) -> float:
    """Linear-interpolated percentile (q in [0, 1]) of an ascending list."""
    if not sorted_values:
        raise ValueError("percentile of empty list")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = pos - lo
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac)


def relative_mad(values: list[int]) -> float | None:
    med = median(values)
    if med <= 0:
        return None
    mad = median(abs(v - med) for v in values)
    return round(mad / med, 4)


def _t90(df: int) -> float:
    if df >= 31:
        return 1.2816
    return _T90.get(df) or _T90[max(k for k in _T90 if k <= df)]


def prediction_interval(sorted_samples: list[int]) -> tuple[float, float, float]:
    """(low, median, high): 80% log-normal prediction interval for one more delivery."""
    logs = [log(max(v, 1)) for v in sorted_samples]
    n = len(logs)
    half = _t90(n - 1) * stdev(logs) * sqrt(1 + 1 / n)
    centre = fmean(logs)
    mid = float(median(sorted_samples))
    return min(exp(centre - half), mid), mid, max(exp(centre + half), mid)


def estimate_lead_time(
    *,
    supplier_category: list[int],
    supplier_any: list[int],
    category_any: list[int],
    quoted_weeks: int | None,
) -> LeadTimeEstimate:
    quoted_days = quoted_weeks * 7 if quoted_weeks is not None and quoted_weeks >= 0 else None

    for basis, pool in (
        (BASIS_SUPPLIER_CATEGORY, supplier_category),
        (BASIS_SUPPLIER, supplier_any),
        (BASIS_CATEGORY, category_any),
    ):
        samples = sorted(v for v in pool if v >= 0)
        if len(samples) < MIN_SAMPLES:
            continue
        n = len(samples)
        lo, mid, hi = prediction_interval(samples)
        range_note = (f"80% prediction interval for the next delivery from {n} completed deliveries "
                      "(log-normal, Student-t); expected = median")
        disp = relative_mad(samples)
        conf = _BASE_CONFIDENCE[basis] * (0.6 + 0.4 * min(1.0, n / 10))
        if disp is not None and disp > 0.5:
            conf -= 0.15
        elif disp is not None and disp > 0.25:
            conf -= 0.05
        conf = round(max(0.0, min(1.0, conf)), 3)

        factors = [range_note]
        review: list[str] = []
        if basis == BASIS_SUPPLIER:
            factors.append("No same-category history for this supplier; used all of its deliveries")
        if basis == BASIS_CATEGORY:
            factors.append("No history for this supplier; used other suppliers' deliveries in the same category")
            review.append("Estimate is not based on this supplier's own deliveries")
        if disp is not None:
            factors.append(f"Relative dispersion (MAD/median) = {disp}")

        verdict = None
        if quoted_days is not None:
            if quoted_days < lo:
                verdict = "optimistic"
                review.append(
                    f"Quoted lead time ({quoted_days} d) is shorter than the historical low ({round(lo)} d)"
                )
            elif quoted_days > hi:
                verdict = "conservative"
                factors.append(f"Quoted lead time ({quoted_days} d) is longer than the historical high")
            else:
                verdict = "consistent"
                factors.append("Quoted lead time is within the historical range")
        if conf < 0.6:
            review.append("Low confidence: limited or widely dispersed history")
        return LeadTimeEstimate(
            basis=basis, sample_size=n,
            min_days=round(lo), expected_days=round(mid), max_days=round(hi),
            confidence=conf, dispersion=disp, quoted_days=quoted_days,
            quote_vs_history=verdict, factors=factors, review_reasons=review,
        )

    if quoted_days is not None:
        return LeadTimeEstimate(
            basis=BASIS_QUOTED, sample_size=0,
            min_days=None, expected_days=quoted_days, max_days=None,
            confidence=0.3, dispersion=None, quoted_days=quoted_days, quote_vs_history=None,
            factors=["Supplier-quoted lead time only"],
            assumptions=["Quoted lead time is supplier-declared and has not been verified against deliveries"],
            review_reasons=["No delivery history; estimate is the unverified quoted lead time"],
        )
    return LeadTimeEstimate(
        basis=BASIS_NONE, sample_size=0,
        min_days=None, expected_days=None, max_days=None,
        confidence=0.0, dispersion=None, quoted_days=None, quote_vs_history=None,
        factors=[],
        review_reasons=["No delivery history and no quoted lead time — cannot estimate"],
    )


__all__ = [
    "BASIS_CATEGORY",
    "BASIS_NONE",
    "BASIS_QUOTED",
    "BASIS_SUPPLIER",
    "BASIS_SUPPLIER_CATEGORY",
    "LeadTimeEstimate",
    "MIN_SAMPLES",
    "estimate_lead_time",
    "percentile",
    "prediction_interval",
    "relative_mad",
]
