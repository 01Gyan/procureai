"""T24 — Semantic SpecCheck specialist (agent ``semantic_speccheck``).

Read-only: it never overwrites the persisted ``compliance_check`` rows the
3-state rule engine owns. Each finding cites the supplier document line
when the quoted value can be located in its extracted text (T26).
"""

from __future__ import annotations

from collections import Counter
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from app.schemas.envelope import EnvelopeStatus, UnknownField
from app.services.evidence import locate_text
from app.services.semantic_speccheck import MISSING, UNCLEAR, classify
from app.specialists import _data
from app.specialists.contract import (
    SpecialistContext,
    SpecialistInputError,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "semantic_speccheck"
VERSION = "1.0"
DISCLAIMER = (
    "Semantic SpecCheck applies unit conversion, operators stated in the "
    "requirement and a short documented synonym table. It never invents a "
    "tolerance; a missing value is MISSING, never compliant. Findings are "
    "advisory until a reviewer confirms them."
)
NON_SPEC_ATTRIBUTES = frozenset({"category"})  # classification, not a requirement


class Finding(BaseModel):
    attribute: str
    required: Any
    quoted: Any
    mandatory: bool
    status: str
    reason: str
    rule: str | None
    explanation: str
    confidence: float
    review_required: bool
    evidence_verification: str | None


class LineResult(BaseModel):
    boq_item_id: UUID
    line_no: int
    description: str | None
    quote_item_id: UUID
    supplier_id: UUID | None
    supplier_name: str | None
    match_status: str
    overall: str
    counts: dict[str, int]
    findings: list[Finding]


class SemanticSpecCheckPayload(SpecialistPayloadBase):
    lines: list[LineResult]
    counts: dict[str, int]


def overall_status(statuses: list[str], mandatory_statuses: list[str]) -> str:
    """Worst-first: a mandatory DEVIATION/MISSING dominates, then UNCLEAR."""
    if not statuses:
        return UNCLEAR
    for s in ("DEVIATION", "MISSING"):
        if s in mandatory_statuses:
            return s
    for s in ("DEVIATION", "MISSING", "UNCLEAR"):
        if s in statuses:
            return s
    return "COMPLIANT"


def _uuid_param(params: dict[str, Any], key: str) -> UUID | None:
    v = params.get(key)
    if v is None:
        return None
    try:
        return UUID(str(v))
    except ValueError as exc:
        raise SpecialistInputError(f"{key} must be a UUID") from exc


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    project = ctx.project
    assert project is not None
    only_boq = _uuid_param(params, "boq_item_id")
    only_quote = _uuid_param(params, "quote_item_id")
    docs = _data.documents_by_id(ctx.db, project.id)
    matches = _data.matches_by_boq(ctx.db, project.id)

    lines: list[LineResult] = []
    ev = []
    unknowns: list[UnknownField] = []
    review: list[str] = []
    totals: Counter[str] = Counter()
    confs: list[float] = []

    for boq in _data.boq_items(ctx.db, project.id):
        if only_boq is not None and boq.id != only_boq:
            continue
        req, mandatory = _data.boq_attributes(boq)
        req = {k: v for k, v in req.items() if k not in NON_SPEC_ATTRIBUTES}
        if not req:
            unknowns.append(UnknownField(field_name=f"requirements:{boq.id}", reason="BOQ line has no attributes"))
            continue
        for mq in matches.get(boq.id, []):
            if only_quote is not None and mq.quote.id != only_quote:
                continue
            quoted = _data.quote_attributes(mq.quote)
            doc = docs.get(mq.quote.source_document_id) if mq.quote.source_document_id else None
            page = (mq.quote.source_ref or {}).get("page_no")
            findings: list[Finding] = []
            for attr, required in sorted(req.items()):
                is_mand = attr in mandatory
                f = classify(attr, required, quoted.get(attr), mandatory=is_mand)
                ver = None
                if f.status != MISSING and doc is not None:
                    loc = locate_text(doc.extracted, str(quoted.get(attr)), page_no=page)
                    ver = loc.verification
                    ev.append(evidence(
                        "quote_item", label=f"L{boq.line_no} {attr} ({mq.supplier.name if mq.supplier else 'supplier'})",
                        quote_item_id=mq.quote.id, boq_item_id=boq.id, document_id=doc.id,
                        line_no=(mq.quote.source_ref or {}).get("line_no"), **loc.as_source_ref(),
                    ))
                findings.append(Finding(
                    attribute=attr, required=required, quoted=quoted.get(attr), mandatory=is_mand,
                    status=f.status, reason=f.reason, rule=f.rule, explanation=f.explanation,
                    confidence=f.confidence, review_required=f.review_required, evidence_verification=ver,
                ))
                confs.append(f.confidence)
                totals[f.status] += 1
                if f.review_required:
                    review.append(f"L{boq.line_no} {attr}: {f.status} ({f.reason})")
            counts = Counter(x.status for x in findings)
            lines.append(LineResult(
                boq_item_id=boq.id, line_no=boq.line_no, description=boq.description,
                quote_item_id=mq.quote.id, supplier_id=mq.quote.supplier_id,
                supplier_name=mq.supplier.name if mq.supplier else None,
                match_status=mq.match.status,
                overall=overall_status([x.status for x in findings], [x.status for x in findings if x.mandatory]),
                counts=dict(counts), findings=findings,
            ))

    payload = SemanticSpecCheckPayload(
        organization_id=ctx.organization_id, lines=lines, counts=dict(totals),
        limitations=[
            "Attribute names must match between BOQ and quote; no attribute-name mapping is inferred",
            "Free-text specifications outside structured attributes are not parsed",
            "Persisted compliance_check rows are not modified — reviewers still confirm there",
        ],
        human_review_reasons=review,
    )
    if not lines:
        payload.human_review_reasons.append("No matched quote lines with comparable requirements")
        return SpecialistResult(payload=payload, status=EnvelopeStatus.PARTIAL,
                                confidence=clamp_confidence(0), unknowns=unknowns)
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.PARTIAL if unknowns or totals.get(UNCLEAR) else EnvelopeStatus.OK,
        confidence=clamp_confidence(sum(confs) / len(confs)),
        confidence_note="Mean of per-attribute rule confidences (heuristic, not calibrated)",
        evidence=ev,
        unknowns=unknowns,
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="speccheck.semantic.evaluate", version=VERSION, task="T24",
    description=(
        "Compare each BOQ requirement with matched supplier quote attributes using "
        "unit normalisation, requirement-stated operators/tolerances and documented "
        "synonyms; returns COMPLIANT / DEVIATION / MISSING / UNCLEAR per attribute."
    ),
    method="Deterministic parsing + rule table; delegates IP rating / trip type / finish to SpecCheck rules",
    model_kind="deterministic", local=True, approx_cost_usd="0.00",
    requires_project=True, writes=False, disclaimer=DISCLAIMER, fn=run,
))
