"""Tenant-aware (V2) read endpoints — T31 MVP-3 Phase 3.6e Steps 06C + 06D.

Every endpoint declares its own ``require_v2_tenant_scope(roles=_BUYER_READS)``
dependency (buyer-role allow-list) and filters data by the authenticated
``tenant.organization_id``. Cross-tenant resource access returns an opaque
HTTP 404 — never 403 — so a caller cannot probe for a project's existence
in another tenant's scope.

Response shapes, calculations and business logic are byte-identical to the
V1 siblings they replace; only the authorization layer and the tenant filter
changed. Where the underlying logic is non-trivial (anomaly ``_peer_stats``,
quote-item supplier stamping, document path-traversal guard) the V2 handler
re-uses the existing V1 handler function as a plain callable instead of
copying its body.

06C routes: ``GET /projects``, ``GET /projects/{id}/documents``,
``GET /suppliers``.

06D routes: ``GET /projects/{id}/boq-items``, ``/quote-items``, ``/bidlevel``,
``/matches``, ``/compliance-checks``, ``/reviews``, ``/anomaly-flags``,
``/riskgraph``, ``/decisions/scores``, ``/documents/{document_id}/content``.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api import anomaly as _anomaly_mod
from app.api import matches as _matches_mod
from app.api import projects as _projects_mod
from app.api import reviews as _reviews_mod
from app.api import speccheck as _speccheck_mod
from app.db.session import get_db
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.anomaly_flag import AnomalyFlag, AnomalyStatus
from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.organization import Organization, OrganizationKind
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.project import Project
from app.models.supplier import Supplier
from app.models.supplier_engagement import AccessStatus, ProjectSupplierAccess
from app.models.user import User
from app.schemas.account import AccountOrganizationOut, AccountProfileOut
from app.schemas.anomaly import AnomalyFlagListResult
from app.schemas.bidlevel import BidLevelResponse
from app.schemas.boq_validation import BoqValidationResponse, FindingOut, ItemValidationOut
from app.schemas.document import DocumentSummary
from app.schemas.items import BoqItemRead, QuoteItemRead
from app.schemas.matching import MatchListResult
from app.schemas.project import ProjectRead
from app.schemas.report import (
    ProcurementReportResponse,
    ReportFinalSummary,
    ReportMeta,
    ReportOverview,
    ReportRanking,
    ReportUnresolved,
    SectionAvailability,
)
from app.schemas.review import ReviewListResponse, RiskGraphResponse, ScoresResponse
from app.schemas.speccheck import ComplianceCheckListResult
from app.schemas.supplier import SupplierRead
from app.security.tenant_auth import TenantContext, require_v2_tenant_scope
from app.services import boq_validation as _boqval
from app.storage import DocumentStore, get_document_store

# All buyer roles may read their own tenant's data. buyer_approver is an
# approval role and still needs to see projects/documents/suppliers to
# approve against them.
_BUYER_READS = [
    MembershipRole.BUYER_OWNER_ADMIN,
    MembershipRole.PROCUREMENT_OFFICER,
    MembershipRole.BUYER_APPROVER,
]

router = APIRouter()


def _require_project_in_tenant(
    db: Session, project_id: uuid.UUID, tenant: TenantContext,
) -> Project:
    """Return the project IFF it belongs to the caller's tenant.

    Opaque 404 on either missing-or-cross-tenant: never leak whether the
    project exists in another tenant's scope.
    """
    project = db.get(Project, project_id)
    if project is None or project.organization_id != tenant.organization_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found.",
        )
    return project


# ---- Account: buyer profile + own organization ---------------------------


def _buyer_org(db: Session, tenant: TenantContext) -> Organization:
    """The caller's own organization, IFF it is a buyer tenant. Opaque 404
    otherwise — a non-buyer tenant never sees buyer account data, and no
    cross-tenant lookup is possible (id comes from the signed session)."""
    org = db.get(Organization, tenant.organization_id)
    if org is None or org.kind != OrganizationKind.BUYER.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return org


def _organization_out(db: Session, org: Organization, role: str | None) -> AccountOrganizationOut:
    members = db.scalar(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == org.id)
    ) or 0
    return AccountOrganizationOut(
        display_id=org.display_id,
        name=org.name, kind=org.kind, status=org.status, created_at=org.created_at,
        member_count=members, can_edit=role == MembershipRole.BUYER_OWNER_ADMIN.value,
    )


@router.get("/account/profile", response_model=AccountProfileOut, tags=["account"])
def account_profile(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> AccountProfileOut:
    """The authenticated buyer's own account + organization. Tenant-scoped
    by the signed session; exposes no UUID, password hash, token or session
    field."""
    org = _buyer_org(db, tenant)
    user = db.get(User, tenant.user_id) if tenant.user_id else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not_found")
    return AccountProfileOut(
        display_id=user.display_id,
        email=user.email, role=tenant.role or "", status=user.status,
        organization=_organization_out(db, org, tenant.role),
    )


# ---- 06C: list projects / project docs / suppliers -----------------------


@router.get("/projects", response_model=list[ProjectRead], tags=["projects"])
def list_projects_v2(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> list[Project]:
    rows = db.scalars(
        select(Project)
        .where(Project.organization_id == tenant.organization_id)
        .order_by(Project.created_at.desc())
    ).all()
    return list(rows)


@router.get(
    "/projects/{project_id}/documents",
    response_model=list[DocumentSummary],
    tags=["projects"],
)
def list_project_documents_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> list[Document]:
    _require_project_in_tenant(db, project_id, tenant)
    rows = db.scalars(
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.created_at.desc())
    ).all()
    return list(rows)


@router.get("/dashboard/summary", tags=["projects"])
def dashboard_summary(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Buyer KPIs, counted in SQL for the session's organisation only."""
    org = tenant.organization_id
    own_projects = select(Project.id).where(Project.organization_id == org)
    return {
        "documents": db.scalar(select(func.count()).select_from(Document)
                               .where(Document.organization_id == org)) or 0,
        "open_flags": db.scalar(select(func.count()).select_from(AnomalyFlag)
                                .where(AnomalyFlag.project_id.in_(own_projects),
                                       AnomalyFlag.status == AnomalyStatus.OPEN.value)) or 0,
    }


_ENGAGED_ACCESS_STATUSES = (
    AccessStatus.ACCEPTED.value,
    AccessStatus.SUBMITTED.value,
)


def _materialize_buyer_suppliers_from_engaged_invitations(
    db: Session, buyer_org_id: uuid.UUID,
) -> None:
    """Ensure every supplier organization the buyer has engaged on a project
    exists as a row in the buyer's vendor master (the ``supplier`` table).

    The buyer's quotation-supplier dropdown reads this table scoped to the
    buyer's ``organization_id``. A supplier that was only invited via
    Supplier Collaboration never automatically appears here, so after they
    submit a quotation the dropdown stays empty and the buyer cannot link
    the quotation to the real submitting supplier.

    This helper reconciles only ``ProjectSupplierAccess`` rows whose status
    is ACCEPTED or SUBMITTED on projects owned by this buyer — never a
    DECLINED/INVITED/WITHDRAWN row, never another buyer's engagement, never
    a supplier the buyer did not invite. It is idempotent: a Supplier row
    already present under the buyer's organisation is reused.

    Global ``uq_supplier_name`` can block materialising a row whose name
    collides with an existing Supplier owned by a different buyer. In that
    case the row is skipped — the buyer can register the supplier manually
    under a disambiguated name. Nothing else is rewritten, deleted, or
    linked across tenants.
    """
    engaged = db.execute(
        select(ProjectSupplierAccess, Organization.name)
        .join(Project, Project.id == ProjectSupplierAccess.project_id)
        .join(Organization, Organization.id == ProjectSupplierAccess.supplier_organization_id)
        .where(
            Project.organization_id == buyer_org_id,
            ProjectSupplierAccess.status.in_(_ENGAGED_ACCESS_STATUSES),
        )
    ).all()

    changed = False
    for access, supplier_org_name in engaged:
        # Already pointed at a Supplier row — nothing to do.
        if access.supplier_id is not None:
            continue
        name = (supplier_org_name or "").strip()
        if not name:
            continue

        # Case 1: this buyer already has a vendor-master row with that name
        # (added manually before the invitation). Adopt it.
        existing = db.scalar(
            select(Supplier).where(
                Supplier.organization_id == buyer_org_id,
                Supplier.name == name,
            )
        )
        if existing is not None:
            access.supplier_id = existing.id
            changed = True
            continue

        # Case 2: a Supplier row with that name exists globally but is owned
        # by a different buyer (or is a legacy NULL-owner row). Skip — the
        # global uq_supplier_name forbids a duplicate, and cross-tenant
        # adoption would leak another buyer's vendor master.
        global_clash = db.scalar(select(Supplier).where(Supplier.name == name))
        if global_clash is not None:
            continue

        # Case 3: create a fresh vendor-master row for this buyer. Guard the
        # INSERT with a SAVEPOINT so a concurrent create by another
        # session losing the race does not poison this transaction.
        try:
            with db.begin_nested():
                s = Supplier(name=name, organization_id=buyer_org_id)
                db.add(s)
                db.flush()
            access.supplier_id = s.id
            changed = True
        except IntegrityError:
            # Someone created a Supplier with this name between our SELECT
            # and INSERT — fall through and leave the access unlinked;
            # the next view will re-try.
            continue

    if changed:
        db.commit()


@router.get("/suppliers", response_model=list[SupplierRead], tags=["suppliers"])
def list_suppliers_v2(
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> list[Supplier]:
    # Keep the vendor master in step with the engagement graph before we
    # read it: a supplier invited through Supplier Collaboration that the
    # buyer has not yet picked from this list would otherwise be missing.
    _materialize_buyer_suppliers_from_engaged_invitations(db, tenant.organization_id)
    rows = db.scalars(
        select(Supplier)
        .where(Supplier.organization_id == tenant.organization_id)
        .order_by(Supplier.name)
    ).all()
    return list(rows)


# ---- 06D: remaining ProjectDetail reads ----------------------------------


@router.get(
    "/projects/{project_id}/boq-items",
    response_model=list[BoqItemRead],
    tags=["projects"],
)
def list_project_boq_items_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
):
    _require_project_in_tenant(db, project_id, tenant)
    return _projects_mod.list_project_boq_items(project_id, db)


def _finding_out(f: _boqval.Finding) -> FindingOut:
    return FindingOut(code=f.code, severity=f.severity, message=f.message, field=f.field, detail=f.detail)


@router.get(
    "/projects/{project_id}/boq-validation",
    response_model=BoqValidationResponse,
    tags=["projects"],
)
def validate_project_boq_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> BoqValidationResponse:
    """B04 automated validation of the project's parsed BOQ lines — computed on
    read from the persisted rows (no write, no new table). Surfaces the parser's
    row warnings plus cross-line duplicate/conflict and mandatory/spec-
    completeness checks, with a rule-based auto-accept vs route-to-review split."""
    project = _require_project_in_tenant(db, project_id, tenant)
    rows = db.scalars(
        select(BoqItem).where(BoqItem.project_id == project.id).order_by(BoqItem.line_no)
    ).all()
    lines = [
        _boqval.BoqLineFacts(
            boq_item_id=str(r.id), line_no=r.line_no, item_code=r.item_code,
            description=r.description, quantity=r.quantity, unit=r.unit,
            source_ref=r.source_ref, warnings=r.warnings or [], attributes=r.attributes,
        )
        for r in rows
    ]
    report = _boqval.validate_boq(str(project_id), lines)
    return BoqValidationResponse(
        project_id=report.project_id,
        total_items=report.total_items,
        auto_accepted=report.auto_accepted,
        needs_review=report.needs_review,
        items=[
            ItemValidationOut(
                boq_item_id=it.boq_item_id, line_no=it.line_no, item_code=it.item_code,
                description=it.description, status=it.status, confidence=it.confidence,
                auto_accept=it.auto_accept, has_source_evidence=it.has_source_evidence,
                source_page=it.source_page, source_line=it.source_line,
                findings=[_finding_out(f) for f in it.findings],
            )
            for it in report.items
        ],
        project_findings=[_finding_out(f) for f in report.project_findings],
        disclaimer=report.disclaimer,
    )


@router.get(
    "/projects/{project_id}/quote-items",
    response_model=list[QuoteItemRead],
    tags=["projects"],
)
def list_project_quote_items_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
):
    _require_project_in_tenant(db, project_id, tenant)
    return _projects_mod.list_project_quote_items(project_id, db)


@router.get(
    "/projects/{project_id}/bidlevel",
    response_model=BidLevelResponse,
    tags=["projects"],
)
def get_project_bidlevel_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> BidLevelResponse:
    _require_project_in_tenant(db, project_id, tenant)
    return _projects_mod.get_project_bidlevel(project_id, db)


@router.get(
    "/projects/{project_id}/matches",
    response_model=MatchListResult,
    tags=["matches"],
)
def list_project_matches_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> MatchListResult:
    _require_project_in_tenant(db, project_id, tenant)
    return _matches_mod.list_project_matches(project_id, db)


@router.get(
    "/projects/{project_id}/compliance-checks",
    response_model=ComplianceCheckListResult,
    tags=["speccheck"],
)
def list_project_checks_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> ComplianceCheckListResult:
    _require_project_in_tenant(db, project_id, tenant)
    return _speccheck_mod.list_project_checks(project_id, db)


# ---- Evaluation summary status --------------------------------------------
# Reports the latest successful (or failed) SpecCheck / Price Anomaly run per
# project so the Evaluation Summary card doesn't fall back to row counts —
# a zero-finding successful run is still COMPLETED. Keyed on AgentRun rows
# written by run_project_speccheck_v2 / run_project_anomaly_scan_v2.


@router.get(
    "/projects/{project_id}/evaluation-status",
    tags=["review"],
)
def get_project_evaluation_status(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> dict[str, dict[str, object] | None]:
    """Latest run status per evaluation check for the project.

    Returns ``{"<agent>": {"status": ..., "finished_at": ..., "error_code": ...}}``
    for each check that has at least one AgentRun row, else ``null``. Status
    is one of ``AgentRunStatus`` values. Callers must not infer completion
    from downstream row counts; the AgentRun row is authoritative.
    """
    _require_project_in_tenant(db, project_id, tenant)
    out: dict[str, dict[str, object] | None] = {"speccheck": None, "price_anomaly": None}
    for agent in ("speccheck", "price_anomaly"):
        row = db.scalars(
            select(AgentRun)
            .where(AgentRun.project_id == project_id)
            .where(AgentRun.organization_id == tenant.organization_id)
            .where(AgentRun.agent == agent)
            # In-progress rows (should not happen for sync runs but defensive)
            # are intentionally included below so the UI shows the attempt.
            .order_by(AgentRun.queued_at.desc())
            .limit(1)
        ).first()
        if row is not None:
            out[agent] = {
                "status": row.status,
                "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                "error_code": row.error_code,
            }
    return out


@router.get(
    "/projects/{project_id}/anomaly-flags",
    response_model=AnomalyFlagListResult,
    tags=["anomaly"],
)
def list_project_flags_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> AnomalyFlagListResult:
    _require_project_in_tenant(db, project_id, tenant)
    return _anomaly_mod.list_project_flags(project_id, db)


@router.get(
    "/projects/{project_id}/riskgraph",
    response_model=RiskGraphResponse,
    tags=["review"],
)
def get_riskgraph_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> RiskGraphResponse:
    _require_project_in_tenant(db, project_id, tenant)
    return _reviews_mod.get_riskgraph(project_id, db)


@router.get(
    "/projects/{project_id}/decisions/scores",
    response_model=ScoresResponse,
    tags=["review"],
)
def get_scores_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> ScoresResponse:
    _require_project_in_tenant(db, project_id, tenant)
    return _reviews_mod.get_scores(project_id, db)


@router.get(
    "/projects/{project_id}/reviews",
    response_model=ReviewListResponse,
    tags=["review"],
)
def list_reviews_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> ReviewListResponse:
    _require_project_in_tenant(db, project_id, tenant)
    return _reviews_mod.list_reviews(project_id, db)


@router.get(
    "/projects/{project_id}/documents/{document_id}/content",
    tags=["documents"],
    responses={
        200: {"content": {"application/pdf": {}}, "description": "PDF bytes streamed inline."},
        404: {"description": "Document not found in this project."},
        410: {"description": "Stored file missing — V1 ephemeral storage reset."},
        415: {"description": "Document is not a PDF — inline preview unsupported."},
    },
)
def get_document_content_v2(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> FileResponse:
    _require_project_in_tenant(db, project_id, tenant)
    return _projects_mod.get_document_content(project_id, document_id, db, store)


@router.get(
    "/projects/{project_id}/documents/{document_id}/download",
    tags=["documents"],
    responses={
        200: {"description": "Original document bytes as an attachment (any file type)."},
        404: {"description": "Document not found in this project."},
        410: {"description": "Stored file missing — V1 ephemeral storage reset."},
    },
)
def get_document_download_v2(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
    store: DocumentStore = Depends(get_document_store),
) -> FileResponse:
    """Download any project document (CSV / XLSX / DOCX / PDF), tenant-scoped.
    Non-PDF files that ``/content`` rejects with 415 are downloadable here."""
    _require_project_in_tenant(db, project_id, tenant)
    return _projects_mod.get_document_download(project_id, document_id, db, store)


# ---- §13: Procurement Report ---------------------------------------------
#
# The report COMPOSES the authoritative payloads above — it recomputes nothing
# and defines no scoring of its own. Reconciliation is by construction: the
# embedded scores/bidlevel/compliance/matches/anomalies/risk/reviews are the
# exact objects the individual endpoints return. Ranking below is a pure
# ordering over DecisionTrace's own ``weighted_score``; schedule/delivery stay
# explicitly unavailable because their data lives in migration 0013 tables.

# Section 7 (delivery & schedule) depends on the deferred 0013 tables
# (project_milestone, delivery_commitment, delivery_record). We never call the
# 0013-backed endpoints here — that would 503 the whole report — and never
# substitute assumed values; we state the dependency instead.
_SCHEDULE_UNAVAILABLE = SectionAvailability(
    available=False,
    reason="pending_migration_20261207_0013",
    detail=(
        "Delivery commitments, milestones and lead-time history are stored in "
        "migration 20261207_0013 tables, which are not applied in this "
        "deployment. No schedule assessment is shown rather than an assumed one."
    ),
)


@router.get(
    "/projects/{project_id}/report",
    response_model=ProcurementReportResponse,
    tags=["review"],
)
def get_project_report_v2(
    project_id: uuid.UUID,
    tenant: TenantContext = Depends(require_v2_tenant_scope(roles=_BUYER_READS)),
    db: Session = Depends(get_db),
) -> ProcurementReportResponse:
    project = _require_project_in_tenant(db, project_id, tenant)

    # Reuse the existing handlers verbatim — same calculations, same rules.
    scores = _reviews_mod.get_scores(project_id, db)
    risk = _reviews_mod.get_riskgraph(project_id, db)
    reviews = _reviews_mod.list_reviews(project_id, db)
    bidlevel = _projects_mod.get_project_bidlevel(project_id, db)
    matches = _matches_mod.list_project_matches(project_id, db)
    compliance = _speccheck_mod.list_project_checks(project_id, db)
    anomalies = _anomaly_mod.list_project_flags(project_id, db)
    boq = _projects_mod.list_project_boq_items(project_id, db)

    # §3 participating suppliers: exactly the set DecisionTrace evaluated,
    # fetched tenant-scoped so a cross-tenant supplier row can never appear.
    participating_ids = [s.supplier_id for s in scores.suppliers]
    suppliers = (
        list(db.scalars(
            select(Supplier)
            .where(Supplier.organization_id == tenant.organization_id)
            .where(Supplier.id.in_(participating_ids))
            .order_by(Supplier.name)
        ).all())
        if participating_ids else []
    )
    document_count = db.scalar(
        select(func.count()).select_from(Document)
        .where(Document.project_id == project_id)
    ) or 0

    # §9 ranking — order DecisionTrace's own scores; never invent one.
    rankable = sorted(
        (s for s in scores.suppliers if s.scoreable and s.weighted_score is not None),
        key=lambda s: (-s.weighted_score, s.supplier_name.lower()),
    )
    rank_by_id = {s.supplier_id: i + 1 for i, s in enumerate(rankable)}
    ranking: list[ReportRanking] = []
    for s in scores.suppliers:
        rank = rank_by_id.get(s.supplier_id)
        reason = None
        if rank is None:
            reason = (
                f"supplier_{s.eligibility.status}"
                if s.eligibility.status != "eligible"
                else "weighted_score_uncomputable"
            )
        ranking.append(ReportRanking(
            supplier_id=s.supplier_id,
            supplier_name=s.supplier_name,
            eligibility_status=s.eligibility.status,
            scoreable=s.scoreable,
            weighted_score=s.weighted_score,
            rank=rank,
            not_ranked_reason=reason,
        ))

    # §12 unresolved — honest counts, never zero-as-pass.
    reviewed_ids = {r.supplier_id for r in reviews.reviews}
    open_flags = sum(1 for f in anomalies.flags if f.status == "open")
    unresolved = ReportUnresolved(
        non_compliant_checks=sum(1 for c in compliance.checks if c.effective_result == "non_compliant"),
        unknown_checks=sum(1 for c in compliance.checks if c.effective_result == "unknown"),
        open_anomaly_flags=open_flags,
        suppliers_pending_eligibility=sum(1 for s in scores.suppliers if s.eligibility.status == "pending"),
        suppliers_with_uncomputable_score=sum(
            1 for s in scores.suppliers if s.scoreable and s.weighted_score is None
        ),
        suppliers_without_human_review=sum(
            1 for s in scores.suppliers
            if s.eligibility.status == "eligible" and s.supplier_id not in reviewed_ids
        ),
    )

    eligible = [s for s in scores.suppliers if s.eligibility.status == "eligible"]
    top = rankable[0] if rankable else None
    final = ReportFinalSummary(
        cost_basis=scores.cost_basis,
        suppliers_total=len(scores.suppliers),
        suppliers_eligible=len(eligible),
        suppliers_scoreable=sum(1 for s in scores.suppliers if s.scoreable),
        suppliers_ranked=len(rankable),
        top_ranked_supplier_id=top.supplier_id if top else None,
        top_ranked_supplier_name=top.supplier_name if top else None,
        human_approvals_recorded=sum(1 for r in reviews.reviews if r.decision == "approved"),
    )

    overview = ReportOverview(
        status=project.status,
        boq_item_count=len(boq),
        supplier_count=len(scores.suppliers),
        document_count=document_count,
        match_count=len(matches.matches),
        compliance_check_count=len(compliance.checks),
        open_anomaly_count=open_flags,
        review_count=len(reviews.reviews),
    )

    # Deterministic fingerprint of the embedded evaluation payloads so that
    # unchanged data yields an identical report (minus the clock).
    fingerprint_src = json.dumps(
        {
            "scores": scores.model_dump(mode="json"),
            "bidlevel": bidlevel.model_dump(mode="json"),
            "compliance": compliance.model_dump(mode="json"),
            "matches": matches.model_dump(mode="json"),
            "anomalies": anomalies.model_dump(mode="json"),
            "risk": risk.model_dump(mode="json"),
            "reviews": reviews.model_dump(mode="json"),
        },
        sort_keys=True,
        default=str,
    )
    source_version = hashlib.sha256(fingerprint_src.encode()).hexdigest()[:16]

    return ProcurementReportResponse(
        meta=ReportMeta(
            project_id=project.id,
            project_name=project.name,
            generated_at=datetime.now(timezone.utc),
            source_version=source_version,
        ),
        overview=overview,
        requirements=[BoqItemRead.model_validate(b) for b in boq],
        suppliers=[SupplierRead.model_validate(s) for s in suppliers],
        matches=matches,
        bidlevel=bidlevel,
        compliance=compliance,
        schedule=_SCHEDULE_UNAVAILABLE,
        risk=risk,
        anomalies=anomalies,
        scores=scores,
        ranking=ranking,
        reviews=reviews,
        unresolved=unresolved,
        final_summary=final,
    )
