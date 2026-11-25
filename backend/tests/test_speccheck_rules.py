"""SpecCheck comparator — focused rule tests.

Three live-data issues, their edge cases, and regression guards for the
unchanged default (exact) and IP ladder. No DB — pure function tests.
"""

from __future__ import annotations

from app.services.speccheck_rules import compare_attribute


# ---- trip_type (BOQ-004, Northstar) ----------------------------------------


def test_trip_type_strict_exact_match_is_compliant():
    r, reason, rule = compare_attribute("trip_type", "electronic_LSIG", "electronic_LSIG")
    assert (r, rule) == ("compliant", "trip_type")
    assert reason == "ladder_strict_match"


def test_trip_type_strict_required_with_base_only_quote_is_unknown_not_noncompliant():
    """BOQ-004 Northstar: quote says only 'electronic'; required 'electronic_LSIG'
    — missing strict qualifier is UNKNOWN, never silently non_compliant."""
    r, reason, rule = compare_attribute("trip_type", "electronic_LSIG", "electronic")
    assert (r, rule) == ("unknown", "trip_type")
    assert reason == "ladder_base_only"


def test_trip_type_strict_required_with_alt_strict_spelling_is_compliant():
    r, _, _ = compare_attribute("trip_type", "electronic_LSIG", "LSIG")
    assert r == "compliant"


def test_trip_type_strict_required_with_unrelated_quote_is_non_compliant():
    r, reason, _ = compare_attribute("trip_type", "electronic_LSIG", "thermal_magnetic")
    assert r == "non_compliant"
    assert reason == "ladder_outside_both"


def test_trip_type_missing_quote_is_unknown_not_noncompliant():
    r, reason, _ = compare_attribute("trip_type", "electronic_LSIG", None)
    assert r == "unknown"
    assert reason == "missing_in_quote"


# ---- finish (BOQ-009, Northstar + Meridian) --------------------------------


def test_finish_hot_dip_gi_exact_is_compliant():
    """BOQ-009 Volteq regression guard: hot_dip_GI vs hot_dip_GI stays compliant."""
    r, reason, rule = compare_attribute("finish", "hot_dip_GI", "hot_dip_GI")
    assert (r, rule) == ("compliant", "finish")
    assert reason == "ladder_strict_match"


def test_finish_hot_dip_required_with_bare_gi_quote_is_unknown():
    """BOQ-009 Northstar and Meridian: quote says 'GI', not confirming hot-dip
    — must be UNKNOWN (process unverified), not 'non_compliant'."""
    r, reason, _ = compare_attribute("finish", "hot_dip_GI", "GI")
    assert r == "unknown"
    assert reason == "ladder_base_only"


def test_finish_accepts_synonymous_hot_dip_spellings():
    for quoted in (
        "hot_dip_galvanized", "hot_dip_galvanised",
        "hot-dip galvanised", "HOT-DIP GALVANIZED", "HDG",
    ):
        r, _, _ = compare_attribute("finish", "hot_dip_GI", quoted)
        assert r == "compliant", f"{quoted!r} should satisfy hot_dip_GI"


def test_finish_accepts_base_synonyms_as_base_only():
    for quoted in ("galvanized", "galvanised", "galv"):
        r, reason, _ = compare_attribute("finish", "hot_dip_GI", quoted)
        assert r == "unknown"
        assert reason == "ladder_base_only"


def test_finish_unrelated_quote_is_non_compliant():
    r, reason, _ = compare_attribute("finish", "hot_dip_GI", "painted")
    assert r == "non_compliant"
    assert reason == "ladder_outside_both"


# ---- No weakening of unrelated rules ---------------------------------------


def test_default_comparator_still_fires_for_voltage():
    """Exact-match default is untouched — voltage mismatches stay non_compliant."""
    r, reason, rule = compare_attribute("voltage", "415V", "240V")
    assert (r, rule) == ("non_compliant", None)
    assert reason == "value_mismatch"


def test_ip_rating_rule_still_passes_higher_rating_as_compliant():
    """IP ladder regression — a higher IP satisfies a lower requirement."""
    r, reason, rule = compare_attribute("ip_rating", "IP54", "IP66")
    assert (r, rule) == ("compliant", "ip_rating")
    assert reason == "ip_covers_required"


def test_ip_rating_rule_still_fails_lower_rating():
    r, reason, rule = compare_attribute("ip_rating", "IP66", "IP54")
    assert (r, rule) == ("non_compliant", "ip_rating")
    assert reason == "ip_below_required"
