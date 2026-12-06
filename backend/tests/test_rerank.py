"""T25 match re-ranker — pure-function tests (no DB).

Covers the weighted scoring, the mandatory-failure penalty, deterministic
output, and honest missing-data handling in ``app/services/rerank.py``.
Approved weights/formula are NOT changed here.
"""

from __future__ import annotations

from app.services.rerank import (
    MANDATORY_PENALTY,
    NEUTRAL,
    WEIGHTS,
    CandidateSignals,
    score_candidate,
)


def _clean(**over) -> CandidateSignals:
    base = dict(
        similarity=1.0, finding_statuses=["COMPLIANT"], mandatory_statuses=[],
        located=5, locatable=5, quantity_mismatch=False, unit_mismatch=False,
        warnings=0, persisted=[("compliant", True)],
    )
    base.update(over)
    return CandidateSignals(**base)  # type: ignore[arg-type]


def test_weights_sum_to_one():
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_fully_clean_candidate_scores_one():
    assert score_candidate(_clean()).score == 1.0


def test_mandatory_failure_applies_penalty_and_flag():
    rs = score_candidate(_clean(mandatory_statuses=["DEVIATION"], finding_statuses=["DEVIATION"]))
    assert "mandatory_requirement_failed" in rs.flags
    # score is multiplied by the documented penalty, so it is well below a clean 1.0.
    assert rs.score <= MANDATORY_PENALTY


def test_persisted_mandatory_noncompliance_also_penalises():
    rs = score_candidate(_clean(persisted=[("non_compliant", True)]))
    assert "mandatory_requirement_failed" in rs.flags


def test_mandatory_failure_cannot_outrank_clean_on_similarity_alone():
    weaker_but_clean = score_candidate(_clean(similarity=0.5))
    strong_but_failed = score_candidate(_clean(
        similarity=1.0, finding_statuses=["DEVIATION"], mandatory_statuses=["DEVIATION"], persisted=[],
    ))
    assert strong_but_failed.score < weaker_but_clean.score


def test_deterministic_same_input_same_score():
    a = score_candidate(_clean(similarity=0.73, warnings=1))
    b = score_candidate(_clean(similarity=0.73, warnings=1))
    assert a.score == b.score and a.factors == b.factors


def test_missing_attribute_data_is_neutral_and_flagged_not_good():
    rs = score_candidate(_clean(finding_statuses=[]))
    assert rs.factors["attribute_compatibility"] == NEUTRAL
    assert rs.factors["attribute_compatibility"] != 1.0
    assert "no_attribute_comparison" in rs.flags


def test_no_located_evidence_scores_zero_with_flag_not_silent():
    rs = score_candidate(_clean(located=0, locatable=0))
    assert rs.factors["evidence_completeness"] == 0.0
    assert "no_located_evidence" in rs.flags


def test_mismatches_reduce_data_quality_and_flag():
    rs = score_candidate(_clean(quantity_mismatch=True, unit_mismatch=True))
    assert rs.factors["data_quality"] < 1.0
    assert "quantity_mismatch" in rs.flags and "unit_mismatch" in rs.flags
