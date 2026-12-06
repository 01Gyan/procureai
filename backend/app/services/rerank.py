"""T25 — explainable match re-ranking (pure).

score = Σ weight · factor, every factor in [0, 1]:

=======================  ======  ==========================================
factor                   weight  source
=======================  ======  ==========================================
similarity               0.30    TF-IDF cosine from the matcher
attribute_compatibility  0.35    T24 findings (COMPLIANT 1, UNCLEAR .5, else 0)
evidence_completeness    0.15    share of quoted values located in the PDF text
data_quality             0.10    quantity / unit mismatch, parser warnings
persisted_compliance     0.10    reviewer-effective compliance_check results
=======================  ======  ==========================================

A mandatory DEVIATION or MISSING (from T24 or a persisted non_compliant
mandatory check) multiplies the score by ``MANDATORY_PENALTY`` so such a
candidate can never outrank a clean one on text similarity alone.
Weights are hand-set and documented, not learned.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WEIGHTS: dict[str, float] = {
    "similarity": 0.30,
    "attribute_compatibility": 0.35,
    "evidence_completeness": 0.15,
    "data_quality": 0.10,
    "persisted_compliance": 0.10,
}
MANDATORY_PENALTY = 0.2
NEUTRAL = 0.5  # used when a factor has no data — flagged, never treated as good
_FINDING_SCORE = {"COMPLIANT": 1.0, "UNCLEAR": 0.5, "MISSING": 0.0, "DEVIATION": 0.0}
_PERSISTED_SCORE = {"compliant": 1.0, "unknown": 0.5, "non_compliant": 0.0}

assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


@dataclass(frozen=True)
class CandidateSignals:
    similarity: float
    finding_statuses: list[str]                    # T24 statuses for this candidate
    mandatory_statuses: list[str]                  # T24 statuses of mandatory attributes
    located: int                                   # quoted values located in source text
    locatable: int                                 # quoted values that were looked up
    quantity_mismatch: bool
    unit_mismatch: bool
    warnings: int
    persisted: list[tuple[str, bool]] = field(default_factory=list)  # (effective_result, mandatory)


@dataclass(frozen=True)
class RankScore:
    score: float
    factors: dict[str, float]
    flags: list[str]
    explanation: list[str]


def score_candidate(s: CandidateSignals) -> RankScore:
    flags: list[str] = []
    expl: list[str] = []
    f: dict[str, float] = {"similarity": max(0.0, min(1.0, s.similarity))}

    if s.finding_statuses:
        f["attribute_compatibility"] = sum(_FINDING_SCORE[x] for x in s.finding_statuses) / len(s.finding_statuses)
    else:
        f["attribute_compatibility"] = NEUTRAL
        flags.append("no_attribute_comparison")

    if s.locatable:
        f["evidence_completeness"] = s.located / s.locatable
    else:
        f["evidence_completeness"] = 0.0
        flags.append("no_located_evidence")

    dq = 1.0 - 0.4 * s.quantity_mismatch - 0.4 * s.unit_mismatch - 0.1 * min(2, s.warnings)
    f["data_quality"] = max(0.0, dq)
    if s.quantity_mismatch:
        flags.append("quantity_mismatch")
    if s.unit_mismatch:
        flags.append("unit_mismatch")

    if s.persisted:
        f["persisted_compliance"] = sum(_PERSISTED_SCORE.get(r, 0.5) for r, _ in s.persisted) / len(s.persisted)
    else:
        f["persisted_compliance"] = NEUTRAL
        flags.append("no_persisted_speccheck")

    score = sum(WEIGHTS[k] * v for k, v in f.items())
    mand_fail = [x for x in s.mandatory_statuses if x in ("DEVIATION", "MISSING")]
    mand_fail += [r for r, m in s.persisted if m and r == "non_compliant"]
    if mand_fail:
        score *= MANDATORY_PENALTY
        flags.append("mandatory_requirement_failed")
        expl.append(f"Mandatory requirement failed ({len(mand_fail)}) — score × {MANDATORY_PENALTY}")
    for k, v in sorted(f.items(), key=lambda kv: -WEIGHTS[kv[0]] * kv[1]):
        expl.append(f"{k} {v:.2f} × {WEIGHTS[k]:.2f} = {WEIGHTS[k] * v:.3f}")
    return RankScore(round(score, 4), {k: round(v, 4) for k, v in f.items()}, flags, expl)


__all__ = ["CandidateSignals", "MANDATORY_PENALTY", "NEUTRAL", "RankScore", "WEIGHTS", "score_candidate"]
