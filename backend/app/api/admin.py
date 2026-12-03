"""T31 MVP-3 Phase 3.6b — Platform Admin API router.

Hosts administrative read-only endpoints that are protected at the
router level by ``require_platform_super_admin``. The dependency is
applied once in ``main.py`` via ``dependencies=[...]`` — never inside a
handler, never attached to a shared business router.

Phase 3.6b scope: one endpoint — ``GET /admin/stats`` — that returns
four integer counts for the dashboard. No row-level data leaves the
server; the handler takes no request body, no query params and no path
params.
"""

from __future__ import annotations

from datetime import datetime
from math import ceil
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.user import User, UserStatus

router = APIRouter(prefix="/admin", tags=["admin"])

_BUYER = OrganizationKind.BUYER.value
_SUPPLIER = OrganizationKind.SUPPLIER.value


class AdminStatsResponse(BaseModel):
    organizations_total: int
    organizations_buyer: int
    organizations_supplier: int
    users_total: int


def _count_organizations(
    db: Session, *, kind_filter: list[str] | None = None,
) -> int:
    """Count ACTIVE organizations in the given kinds. The Platform
    tenant is never in the ``kind_filter`` the handler passes, so it is
    always excluded from every dashboard tile.
    """
    stmt = select(func.count()).select_from(Organization).where(
        Organization.status == OrganizationStatus.ACTIVE.value,
    )
    if kind_filter is not None:
        stmt = stmt.where(Organization.kind.in_(kind_filter))
    return int(db.scalar(stmt) or 0)


def _count_active_users(db: Session) -> int:
    """Count ACTIVE users only. Suspended and pending-verification rows
    are deliberately excluded per the Phase 3.6b counting rule.
    """
    stmt = select(func.count()).select_from(User).where(
        User.status == UserStatus.ACTIVE.value,
    )
    return int(db.scalar(stmt) or 0)


@router.get("/stats", response_model=AdminStatsResponse)
def admin_stats(db: Session = Depends(get_db)) -> AdminStatsResponse:
    """Dashboard aggregate counts for the Platform Admin workspace.

    Counting rules (approved, Phase 3.6b):
      - organizations_total:      kind IN (buyer, supplier) AND status = active
      - organizations_buyer:      kind = buyer              AND status = active
      - organizations_supplier:   kind = supplier           AND status = active
      - users_total:              status = active
    Platform tenant is always excluded. Suspended orgs and both
    suspended / pending-verification users are excluded.

    Authorization is enforced by the router-level
    ``require_platform_super_admin`` dependency in ``main.py`` — this
    handler takes no role / organization input from the client.
    """
    buyer = OrganizationKind.BUYER.value
    supplier = OrganizationKind.SUPPLIER.value
    return AdminStatsResponse(
        organizations_total=_count_organizations(
            db, kind_filter=[buyer, supplier],
        ),
        organizations_buyer=_count_organizations(db, kind_filter=[buyer]),
        organizations_supplier=_count_organizations(db, kind_filter=[supplier]),
        users_total=_count_active_users(db),
    )


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    kind: str
    status: str
    created_at: datetime


class OrganizationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[OrganizationSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


@router.get("/organizations", response_model=OrganizationListResponse)
def list_organizations(
    q: str | None = Query(None, max_length=200),
    kind: Literal["buyer", "supplier"] | None = Query(None),
    status: Literal["active", "suspended"] | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> OrganizationListResponse:
    """List Buyer and Supplier organizations for Platform Admin.

    The Platform tenant is unconditionally excluded (``kind`` is
    restricted to buyer / supplier in SQL, never read from the client).
    Ordering is newest-first with an ``id`` tiebreaker so pages stay
    stable even when two rows share a ``created_at``.

    Authorization is enforced by the router-level
    ``require_platform_super_admin`` dependency in ``main.py``.
    """
    kinds = [kind] if kind else [_BUYER, _SUPPLIER]
    base = select(Organization).where(Organization.kind.in_(kinds))
    if status is not None:
        base = base.where(Organization.status == status)
    if q is not None:
        term = q.strip()
        if term:
            base = base.where(Organization.name.ilike(f"%{term}%"))

    total = int(
        db.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    rows = db.scalars(
        base.order_by(
            Organization.created_at.desc(), Organization.id.desc()
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return OrganizationListResponse(
        items=[
            OrganizationSummary(
                id=r.id, name=r.name, kind=r.kind,
                status=r.status, created_at=r.created_at,
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(ceil(total / page_size) if total else 0),
    )


_ORG_NOT_FOUND = HTTPException(status_code=404, detail="organization_not_found")
_NAME_UNIQUE_INDEX = "uq_organization_name_per_kind"


class OrganizationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    kind: Literal["buyer", "supplier"]


@router.post(
    "/organizations",
    response_model=OrganizationSummary,
    status_code=status.HTTP_201_CREATED,
)
def create_organization(
    payload: OrganizationCreateRequest,
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Create a Buyer or Supplier organization. Platform kind is
    rejected by the request schema; status is always ``active``; the
    DB index ``uq_organization_name_per_kind`` enforces per-kind
    case-insensitive whitespace-trimmed uniqueness.
    """
    name = payload.name.strip()
    if not name or len(name) > 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="organization_name_required",
        )

    org = Organization(
        kind=payload.kind, name=name, status=OrganizationStatus.ACTIVE.value,
    )
    db.add(org)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Only our name-uniqueness index is mapped to 409; any other
        # IntegrityError (FK, CHECK, NOT NULL) is a real bug — re-raise.
        constraint = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None,
        )
        if constraint == _NAME_UNIQUE_INDEX:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="organization_name_taken",
            )
        raise
    db.refresh(org)
    return OrganizationSummary(
        id=org.id, name=org.name, kind=org.kind,
        status=org.status, created_at=org.created_at,
    )


@router.get(
    "/organizations/{organization_id}", response_model=OrganizationSummary,
)
def get_organization(
    organization_id: UUID,
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Return a single Buyer or Supplier organization by UUID.

    The lookup hard-excludes ``kind='platform'`` in SQL, so a Platform
    tenant UUID returns the SAME generic 404 as a nonexistent UUID —
    the handler never discloses whether the id matched a Platform row.
    """
    org = db.scalar(
        select(Organization).where(
            Organization.id == organization_id,
            Organization.kind.in_([_BUYER, _SUPPLIER]),
        )
    )
    if org is None:
        raise _ORG_NOT_FOUND
    return OrganizationSummary(
        id=org.id, name=org.name, kind=org.kind,
        status=org.status, created_at=org.created_at,
    )


def _get_tenant_org(db: Session, organization_id: UUID) -> Organization:
    """Fetch a Buyer or Supplier org by id; Platform rows (or missing
    ids) raise the generic 404. Shared by the lifecycle endpoints."""
    org = db.scalar(
        select(Organization).where(
            Organization.id == organization_id,
            Organization.kind.in_([_BUYER, _SUPPLIER]),
        )
    )
    if org is None:
        raise _ORG_NOT_FOUND
    return org


def _to_summary(org: Organization) -> OrganizationSummary:
    return OrganizationSummary(
        id=org.id, name=org.name, kind=org.kind,
        status=org.status, created_at=org.created_at,
    )


@router.patch(
    "/organizations/{organization_id}/suspend",
    response_model=OrganizationSummary,
)
def suspend_organization(
    organization_id: UUID, db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Set a Buyer/Supplier tenant to ``suspended``. Idempotent: an
    already-suspended tenant returns 200 with its current summary and
    no UPDATE is emitted."""
    org = _get_tenant_org(db, organization_id)
    target = OrganizationStatus.SUSPENDED.value
    if org.status != target:
        org.status = target
        db.commit()
        db.refresh(org)
    return _to_summary(org)


@router.patch(
    "/organizations/{organization_id}/activate",
    response_model=OrganizationSummary,
)
def activate_organization(
    organization_id: UUID, db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Set a Buyer/Supplier tenant to ``active``. Idempotent."""
    org = _get_tenant_org(db, organization_id)
    target = OrganizationStatus.ACTIVE.value
    if org.status != target:
        org.status = target
        db.commit()
        db.refresh(org)
    return _to_summary(org)


class OrganizationUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)


@router.patch(
    "/organizations/{organization_id}", response_model=OrganizationSummary,
)
def update_organization(
    organization_id: UUID,
    payload: OrganizationUpdateRequest,
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Rename a Buyer or Supplier organization. Kind, status, id and
    created_at are preserved. Platform rows return the same generic 404
    as a missing UUID. Duplicate-name handling matches
    ``create_organization``.
    """
    name = payload.name.strip()
    if not name or len(name) > 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="organization_name_required",
        )

    org = db.scalar(
        select(Organization).where(
            Organization.id == organization_id,
            Organization.kind.in_([_BUYER, _SUPPLIER]),
        )
    )
    if org is None:
        raise _ORG_NOT_FOUND

    org.name = name
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None,
        )
        if constraint == _NAME_UNIQUE_INDEX:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="organization_name_taken",
            )
        raise
    db.refresh(org)
    return OrganizationSummary(
        id=org.id, name=org.name, kind=org.kind,
        status=org.status, created_at=org.created_at,
    )


__all__ = [
    "router",
    "AdminStatsResponse",
    "OrganizationSummary",
    "OrganizationListResponse",
    "OrganizationCreateRequest",
    "OrganizationUpdateRequest",
]
