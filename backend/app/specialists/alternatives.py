"""T22 — Alternative Finder specialist (agent ``alternative_finder``).

Searches ONLY quote lines the caller's own organization already holds
(every project of that buyer org). It never searches the public web or
another tenant's data, and never invents products: every alternative is a
real quote line with a source reference. Suitability reuses T24 rules.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.project import Project
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier
from app.schemas.envelope import EnvelopeStatus
from app.services.matching import _item_text
from app.services.semantic_speccheck import COMPLIANT, DEVIATION, MISSING, classify
from app.specialists import _data
from app.specialists.contract import (
    VERIFICATION_REFERENCE_ONLY,
    SpecialistContext,
    SpecialistInputError,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "alternative_finder"
VERSION = "1.0"
DISCLAIMER = (
    "Alternatives come only from quotations already held by your organization. "
    "There is no public vendor or product discovery in this offline build. "
    "Suitability is a rule-based screen; an engineer approves any substitution."
)
MIN_SIMILARITY = 0.15
MAX_RESULTS = 10
SUITABLE, CONDITIONAL, UNSUITABLE = "SUITABLE", "CONDITIONAL", "UNSUITABLE"


def suitability(statuses: list[str], mandatory_statuses: list[str]) -> str:
    if any(s in (DEVIATION, MISSING) for s in mandatory_statuses):
        return UNSUITABLE
    if statuses and all(s == COMPLIANT for s in statuses):
        return SUITABLE
    return CONDITIONAL


class Alternative(BaseModel):
    quote_item_id: UUID
    project_id: UUID
    project_name: str
    same_project: bool
    supplier_id: UUID | None
    supplier_name: str | None
    description: str | None
    similarity: float
    suitability: str
    attribute_results: dict[str, str]
    reasons: list[str]
    unit_price: float | None
    currency: str | None
    lead_time_weeks: int | None


class AlternativesPayload(SpecialistPayloadBase):
    boq_item_id: UUID
    line_no: int
    description: str | None
    searched_quote_lines: int
    alternatives: list[Alternative]


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    try:
        boq_id = UUID(str(params["boq_item_id"]))
    except (KeyError, ValueError) as exc:
        raise SpecialistInputError("boq_item_id (UUID) is required") from exc
    boq = ctx.db.get(BoqItem, boq_id)
    if boq is None or boq.project_id != project.id:
        raise SpecialistInputError("boq_item_id is not a line of this project")
    query = _item_text(boq)
    if not query:
        raise SpecialistInputError("BOQ line has no description or specification to search with")

    already = {mq.quote.id for mq in _data.matches_by_boq(ctx.db, project.id).get(boq.id, [])}
    rows = ctx.db.execute(
        select(QuoteItem, Project.name, Supplier.name)
        .join(Project, Project.id == QuoteItem.project_id)
        .outerjoin(Supplier, Supplier.id == QuoteItem.supplier_id)
        .where(Project.organization_id == ctx.organization_id)  # tenant boundary
    ).all()
    pool = [(q, pn, sn) for q, pn, sn in rows if q.id not in already and _item_text(q)]

    req, mandatory = _data.boq_attributes(boq)
    req.pop("category", None)
    alts: list[Alternative] = []
    ev = []
    if pool:
        vec = TfidfVectorizer(lowercase=True, stop_words="english",
                              token_pattern=r"(?u)\b[A-Za-z0-9][A-Za-z0-9]+\b", ngram_range=(1, 2))
        try:
            m = vec.fit_transform([query] + [_item_text(q) for q, _, _ in pool])
            sims = cosine_similarity(m[0], m[1:]).ravel()
        except ValueError:  # empty vocabulary after stop-word removal
            sims = []
        ranked = sorted(((float(s), i) for i, s in enumerate(sims) if s >= MIN_SIMILARITY), reverse=True)
        for sim, i in ranked[:MAX_RESULTS]:
            q, pname, sname = pool[i]
            qa = _data.quote_attributes(q)
            results = {a: classify(a, v, qa.get(a), mandatory=a in mandatory) for a, v in sorted(req.items())}
            verdict = suitability([f.status for f in results.values()],
                                  [f.status for a, f in results.items() if a in mandatory])
            reasons = [f"{a}: {f.status} — {f.explanation}" for a, f in results.items() if f.status != COMPLIANT]
            if not req:
                reasons.append("BOQ line has no structured requirements — suitability cannot be confirmed")
            alts.append(Alternative(
                quote_item_id=q.id, project_id=q.project_id, project_name=pname,
                same_project=q.project_id == project.id, supplier_id=q.supplier_id, supplier_name=sname,
                description=q.description, similarity=round(sim, 4), suitability=verdict,
                attribute_results={a: f.status for a, f in results.items()}, reasons=reasons,
                unit_price=float(q.unit_price) if q.unit_price is not None else None,
                currency=q.currency, lead_time_weeks=q.lead_time_weeks,
            ))
            ev.append(evidence("quote_item", label=f"{sname or 'supplier'} — {pname}", quote_item_id=q.id,
                               document_id=q.source_document_id, verification=VERIFICATION_REFERENCE_ONLY))
    order = {SUITABLE: 0, CONDITIONAL: 1, UNSUITABLE: 2}
    alts.sort(key=lambda a: (order[a.suitability], -a.similarity))

    review = [] if any(a.suitability == SUITABLE for a in alts) else [
        "No fully suitable alternative found among your organization's quotations"]
    if any(a.suitability != UNSUITABLE for a in alts):
        review.append("Any substitution needs engineering approval")
    payload = AlternativesPayload(
        organization_id=ctx.organization_id, boq_item_id=boq.id, line_no=boq.line_no,
        description=boq.description, searched_quote_lines=len(pool), alternatives=alts,
        limitations=[
            "Searches only quotations stored in your organization's projects",
            "No public vendor / manufacturer catalogue in the offline build",
            "Similarity is lexical (TF-IDF); differently-worded equivalents may be missed",
        ],
        human_review_reasons=review,
    )
    best = max((a.similarity for a in alts if a.suitability != UNSUITABLE), default=0.0)
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.OK if alts else EnvelopeStatus.PARTIAL,
        confidence=clamp_confidence(best),
        confidence_note="Best lexical similarity among non-unsuitable alternatives",
        evidence=ev,
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="alternatives.find", version=VERSION, task="T22",
    description=(
        "Find alternative quote lines for a BOQ line among quotations your "
        "organization already holds, screened SUITABLE / CONDITIONAL / UNSUITABLE "
        "with T24 attribute rules. No public product discovery."
    ),
    method="TF-IDF cosine retrieval (same settings as matching) + T24 attribute screen",
    model_kind="hybrid", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=False, disclaimer=DISCLAIMER, fn=run,
))
