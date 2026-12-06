"""T22 — Supplier pre-qualification specialist (agent ``supplier_prequalification``).

Buyer-side only. The supplier organization must have been invited to at
least one of the caller's projects (a ``project_supplier_access`` row);
otherwise the result is an opaque ``supplier_not_found`` — a buyer cannot
probe arbitrary supplier organizations. Credentials are self-declared and
any ``source_url`` is reported as external and unverified (never fetched).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.models.organization import Organization
from app.models.supplier_credential import CredentialCategory, SupplierCredential
from app.models.supplier_engagement import ProjectSupplierAccess
from app.schemas.envelope import EnvelopeStatus, UnknownField
from app.services.prequalification import (
    DEFAULT_REQUIRED,
    INSUFFICIENT,
    PASS,
    CredentialFacts,
    assess_category,
    overall,
)
from app.specialists.contract import (
    VERIFICATION_EXTERNAL,
    VERIFICATION_REFERENCE_ONLY,
    SpecialistContext,
    SpecialistInputError,
    SpecialistNotFound,
    SpecialistPayloadBase,
    SpecialistResult,
    clamp_confidence,
    evidence,
)
from app.specialists.registry import SpecialistSpec, register

NAME = "supplier_prequalification"
VERSION = "1.0"
DISCLAIMER = (
    "Pre-qualification reads only credentials the supplier declared in "
    "ProcureAI. PASS means a current, complete claim — not an independent "
    "verification. External links are never fetched. A human verifies "
    "before any award."
)
_VALID_CATEGORIES = {c.value for c in CredentialCategory}


class CategoryOut(BaseModel):
    category: str
    status: str
    credential_id: UUID | None
    reasons: list[str]


class PrequalPayload(SpecialistPayloadBase):
    supplier_organization_id: UUID
    supplier_name: str
    overall: str
    required_categories: list[str]
    categories: list[CategoryOut]
    other_credentials: int


def run(ctx: SpecialistContext, params: dict[str, Any]) -> SpecialistResult:
    try:
        sup_org_id = UUID(str(params["supplier_organization_id"]))
    except (KeyError, ValueError) as exc:
        raise SpecialistInputError("supplier_organization_id (UUID) is required") from exc
    required = params.get("required_categories") or list(DEFAULT_REQUIRED)
    if not isinstance(required, list) or not set(required) <= _VALID_CATEGORIES:
        raise SpecialistInputError(f"required_categories must be a subset of {sorted(_VALID_CATEGORIES)}")

    access = ctx.db.scalar(
        select(ProjectSupplierAccess.id).where(
            ProjectSupplierAccess.buyer_organization_id == ctx.organization_id,
            ProjectSupplierAccess.supplier_organization_id == sup_org_id,
        ).limit(1)
    )
    org = ctx.db.get(Organization, sup_org_id) if access else None
    if org is None:
        raise SpecialistNotFound(str(sup_org_id))

    creds = list(ctx.db.scalars(
        select(SupplierCredential).where(SupplierCredential.supplier_organization_id == sup_org_id)
    ).all())
    by_cat: dict[str, list[SupplierCredential]] = defaultdict(list)
    for c in creds:
        by_cat[c.category].append(c)

    results = [
        assess_category(cat, [
            CredentialFacts(c.id, c.title, c.issuer, c.reference_no, c.valid_until, c.source_url)
            for c in by_cat.get(cat, [])
        ], ctx.as_of)
        for cat in required
    ]
    ev = []
    for c in creds:
        ev.append(evidence("supplier_credential", label=f"{c.category}: {c.title}", credential_id=c.id,
                           verification=VERIFICATION_REFERENCE_ONLY))
        if c.source_url:
            ev.append(evidence("supplier_credential_link", label=f"{c.title} (link not fetched)",
                               credential_id=c.id, source_url=c.source_url, verification=VERIFICATION_EXTERNAL))
    unknowns = [UnknownField(field_name=f"credential:{r.category}", reason="not provided")
                for r in results if r.status == INSUFFICIENT]
    verdict = overall(results)
    review = [f"{r.category}: {r.status} — {'; '.join(r.reasons)}" for r in results if r.status != PASS]
    review.append("Credentials are self-declared — verify with the issuer before award")

    payload = PrequalPayload(
        organization_id=ctx.organization_id, supplier_organization_id=sup_org_id, supplier_name=org.name,
        overall=verdict, required_categories=required,
        categories=[CategoryOut(category=r.category, status=r.status, credential_id=r.credential_id,
                                reasons=r.reasons) for r in results],
        other_credentials=sum(len(v) for k, v in by_cat.items() if k not in required),
        limitations=[
            "No public registry or vendor-discovery lookup (offline deployment)",
            "Financial health is not scored; only declared financial records are listed",
        ],
        human_review_reasons=review,
    )
    passed = sum(r.status == PASS for r in results)
    return SpecialistResult(
        payload=payload,
        status=EnvelopeStatus.PARTIAL if unknowns else EnvelopeStatus.OK,
        confidence=clamp_confidence(passed / len(results) if results else 0),
        confidence_note="Share of required categories with a current, complete claim",
        evidence=ev, unknowns=unknowns,
    )


register(SpecialistSpec(
    name=NAME, mcp_tool="supplier.prequalify", version=VERSION, task="T22",
    description=(
        "Pre-qualify an invited supplier organization per credential category "
        "(PASS / FLAG / FAIL / INSUFFICIENT_EVIDENCE) from its self-declared "
        "licences, certifications and insurance, with expiry checks."
    ),
    method="Ordered expiry / completeness rules per category (services/prequalification.py)",
    model_kind="deterministic", local=True, approx_cost_usd="0.00",
    requires_project=False, writes=False, disclaimer=DISCLAIMER, fn=run,
))
