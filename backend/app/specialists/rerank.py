"""T25 — Matching re-ranker specialist (agent ``match_reranker``).

Re-orders existing (non-rejected) match candidates per BOQ line. Read-only:
it never confirms, rejects or re-scores ``item_match`` rows; a reviewer
still confirms the match. Hands off to ``semantic_speccheck`` once.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.models.compliance_check import ComplianceCheck
from app.schemas.envelope import EnvelopeStatus
from app.services.rerank import WEIGHTS, CandidateSignals, score_candidate
from app.specialists import _data
from app.specialists.contract import (
    VERIFICATION_LOCATED,
    VERIFICATION_REFERENCE_ONLY,
    SpecialistContext,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "match_reranker"
VERSION = "1.0"
DISCLAIMER = (
    "Re-ranking combines text similarity with attribute compatibility, located "
    "evidence, data quality and reviewed SpecCheck results using fixed, "
    "documented weights. It suggests an order; it never confirms a match."
)


class RankedCandidate(BaseModel):
    item_match_id: UUID
    quote_item_id: UUID
    supplier_id: UUID | None
    supplier_name: str | None
    match_status: str
    similarity: float
    original_rank: int
    rank: int
    score: float
    factors: dict[str, float]
    flags: list[str]
    explanation: list[str]


class RankedLine(BaseModel):
    boq_item_id: UUID
    line_no: int
    description: str | None
    order_changed: bool
    candidates: list[RankedCandidate]


class RerankPayload(SpecialistPayloadBase):
    weights: dict[str, float]
    lines: list[RankedLine]


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    sem_env = ctx.call("semantic_speccheck", {})
    sem: dict[tuple[str, str], dict[str, Any]] = {
        (ln["boq_item_id"], ln["quote_item_id"]): ln
        for ln in ((sem_env.get("payload") or {}).get("lines") or [])
    }
    persisted: dict[UUID, list[tuple[str, bool]]] = defaultdict(list)
    for c in ctx.db.scalars(select(ComplianceCheck).where(ComplianceCheck.project_id == project.id)).all():
        persisted[c.item_match_id].append((c.effective_result, bool(c.mandatory)))

    lines: list[RankedLine] = []
    ev = []
    review: list[str] = []
    changed = 0
    matches = _data.matches_by_boq(ctx.db, project.id)
    for boq in _data.boq_items(ctx.db, project.id):
        cands = matches.get(boq.id, [])
        if not cands:
            continue
        by_sim = sorted(cands, key=lambda mq: -float(mq.match.similarity_score))
        orig = {mq.match.id: i + 1 for i, mq in enumerate(by_sim)}
        scored = []
        for mq in cands:
            ln = sem.get((str(boq.id), str(mq.quote.id))) or {}
            fnd = ln.get("findings") or []
            looked = [x for x in fnd if x.get("evidence_verification") is not None]
            sig = CandidateSignals(
                similarity=float(mq.match.similarity_score),
                finding_statuses=[x["status"] for x in fnd],
                mandatory_statuses=[x["status"] for x in fnd if x.get("mandatory")],
                located=sum(1 for x in looked if x["evidence_verification"] == VERIFICATION_LOCATED),
                locatable=len(looked),
                quantity_mismatch=bool(mq.match.quantity_mismatch),
                unit_mismatch=bool(mq.match.unit_mismatch),
                warnings=len(mq.quote.warnings or []),
                persisted=persisted.get(mq.match.id, []),
            )
            scored.append((mq, score_candidate(sig)))
        scored.sort(key=lambda t: (-t[1].score, orig[t[0].match.id]))
        out = [
            RankedCandidate(
                item_match_id=mq.match.id, quote_item_id=mq.quote.id, supplier_id=mq.quote.supplier_id,
                supplier_name=mq.supplier.name if mq.supplier else None, match_status=mq.match.status,
                similarity=float(mq.match.similarity_score), original_rank=orig[mq.match.id], rank=i + 1,
                score=rs.score, factors=rs.factors, flags=rs.flags, explanation=rs.explanation,
            )
            for i, (mq, rs) in enumerate(scored)
        ]
        order_changed = any(c.rank != c.original_rank for c in out)
        changed += order_changed
        top = out[0]
        if order_changed:
            review.append(f"L{boq.line_no}: re-ranked top candidate is {top.supplier_name or 'unknown supplier'} "
                          f"(was rank {top.original_rank} by similarity)")
        if "mandatory_requirement_failed" in top.flags:
            review.append(f"L{boq.line_no}: every candidate fails a mandatory requirement")
        ev.append(evidence("item_match", label=f"L{boq.line_no} top candidate", item_match_id=top.item_match_id,
                           quote_item_id=top.quote_item_id, boq_item_id=boq.id,
                           verification=VERIFICATION_REFERENCE_ONLY))
        lines.append(RankedLine(boq_item_id=boq.id, line_no=boq.line_no, description=boq.description,
                                order_changed=order_changed, candidates=out))

    payload = RerankPayload(
        organization_id=ctx.organization_id, weights=WEIGHTS, lines=lines,
        limitations=[
            "Weights are hand-set and documented, not learned from outcomes",
            "Only re-orders existing candidates; it does not search for new ones (see alternatives.find)",
        ],
        human_review_reasons=review,
    )
    if not lines:
        payload.human_review_reasons.append("No match candidates to re-rank — run matching first")
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL, confidence=clamp_confidence(0))
    sem_failed = sem_env.get("status") == "failed"
    if sem_failed:
        payload.human_review_reasons.append("Semantic SpecCheck handoff failed; attribute factor is neutral")
    tops = [ln.candidates[0].score for ln in lines]
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.PARTIAL if sem_failed else EnvelopeStatus.OK,
        confidence=clamp_confidence(sum(tops) / len(tops)),
        confidence_note="Mean top-candidate score; a ranking score, not a probability",
        evidence=ev,
        warnings=[f"{changed} line(s) re-ordered versus similarity-only ranking"] if changed else [],
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="matching.rerank", version=VERSION, task="T25",
    description=(
        "Re-rank existing BOQ↔quote match candidates by similarity, T24 attribute "
        "compatibility, located evidence, data quality and reviewed SpecCheck "
        "results, with per-factor explanations. Never confirms a match."
    ),
    method="Weighted linear score with a mandatory-failure penalty (weights documented in services/rerank.py)",
    model_kind="hybrid", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=False, disclaimer=DISCLAIMER, fn=run,
))
