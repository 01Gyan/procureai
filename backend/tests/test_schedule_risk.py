"""T23 schedule-risk rules — pure-function tests (no DB).

Covers the explicit severity rules and the ``worst`` ordering in
``app/services/schedule_risk.py``. No learned weights are introduced.
"""

from __future__ import annotations

from datetime import date

from app.services.schedule_risk import (
    LOW_SLACK_DAYS,
    SEV_HIGH,
    SEV_LOW,
    SEV_MEDIUM,
    SEV_OK,
    SEV_UNKNOWN,
    assess_item,
    worst,
)

AS_OF = date(2026, 1, 1)


# ---- worst ---------------------------------------------------------------


def test_worst_empty_is_ok():
    assert worst([]) == SEV_OK


def test_worst_unknown_ranks_above_low():
    assert worst([SEV_LOW, SEV_UNKNOWN]) == SEV_UNKNOWN


def test_worst_high_beats_medium():
    assert worst([SEV_MEDIUM, SEV_HIGH]) == SEV_HIGH


# ---- assess_item ---------------------------------------------------------


def test_on_time_with_comfortable_slack_is_ok():
    r = assess_item(
        due=date(2026, 6, 1), as_of=AS_OF,
        earliest=date(2026, 2, 1), expected=date(2026, 3, 1), latest=date(2026, 4, 1),
        committed=None,
    )
    assert r.severity == SEV_OK and r.causes == []


def test_passed_milestone_is_high():
    r = assess_item(due=date(2025, 12, 1), as_of=AS_OF, earliest=None, expected=date(2026, 2, 1), latest=None, committed=None)
    assert r.severity == SEV_HIGH and "milestone_date_passed" in r.causes


def test_expected_after_due_is_high():
    r = assess_item(due=date(2026, 2, 1), as_of=AS_OF, earliest=None, expected=date(2026, 3, 1), latest=date(2026, 3, 5), committed=None)
    assert r.severity == SEV_HIGH and "expected_after_due" in r.causes


def test_pessimistic_arrival_after_due_is_medium():
    r = assess_item(due=date(2026, 2, 1), as_of=AS_OF, earliest=None, expected=date(2026, 1, 20), latest=date(2026, 2, 10), committed=None)
    assert r.severity == SEV_MEDIUM and "p90_after_due" in r.causes


def test_no_estimate_and_no_commitment_is_unknown_not_ok():
    r = assess_item(due=date(2026, 6, 1), as_of=AS_OF, earliest=None, expected=None, latest=None, committed=None)
    assert r.severity == SEV_UNKNOWN
    assert r.basis_date is None and "no_lead_time_estimate" in r.causes


def test_tight_slack_is_low():
    r = assess_item(
        due=date(2026, 1, 20), as_of=AS_OF,
        earliest=date(2026, 1, 10), expected=date(2026, 1, 15), latest=date(2026, 1, 16),
        committed=None,
    )
    assert r.severity == SEV_LOW and r.slack_days < LOW_SLACK_DAYS and "low_slack" in r.causes


def test_commitment_after_due_is_high_with_mitigations():
    r = assess_item(due=date(2026, 2, 1), as_of=AS_OF, earliest=None, expected=date(2026, 1, 10), latest=date(2026, 1, 15), committed=date(2026, 3, 1))
    assert r.severity == SEV_HIGH and "commitment_after_due" in r.causes
    assert r.mitigations  # every cause carries an explainable action
