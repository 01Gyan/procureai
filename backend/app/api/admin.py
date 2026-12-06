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

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import distinct, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import SessionUser
from app.db.session import get_db
from app.security.admin_auth import require_platform_super_admin
from app.security.passwords import hash_password
from app.security.rate_limit import FixedWindowRateLimiter
from app.security.tenant_auth import TenantContext
from app.services.audit import emit_audit
from app.models.organization import (
    Organization,
    OrganizationKind,
    OrganizationStatus,
)
from app.models.organization_membership import (
    MembershipRole,
    OrganizationMembership,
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
    display_id: str | None = None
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
                id=r.id, display_id=r.display_id, name=r.name, kind=r.kind,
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


def _admin_tenant(actor: SessionUser, target_org_id: UUID,
                  target_org_kind: str) -> TenantContext:
    """Build a TenantContext for audit attribution on admin actions.

    The admin actor keeps their user_id and role (``platform_super_admin``);
    organization_id points at the TARGET org the action affects, not the
    actor's platform org — so an admin-triggered audit row lives in the
    audited tenant's history.
    """
    assert actor.user_id is not None  # dep guarantees this
    return TenantContext(
        user_id=actor.user_id,
        organization_id=target_org_id,
        organization_kind=target_org_kind,
        role=actor.role or MembershipRole.PLATFORM_SUPER_ADMIN.value,
    )


def _rid(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _platform_tenant(actor: SessionUser) -> TenantContext:
    """Audit attribution for identity-scope admin actions that have no
    target buyer/supplier tenant (create/update user, password reset,
    user suspend/activate — Phase 3.6f-09 Option A).

    The platform org id is taken from the signed session's
    ``current_org_id``, which ``require_platform_super_admin`` has
    already validated to be the ACTIVE platform-kind organization.
    No hardcoded UUID, no lookup by kind — trust the dep's live DB
    check that already ran.
    """
    assert actor.current_org_id is not None  # dep guarantees this
    return _admin_tenant(
        actor, actor.current_org_id, OrganizationKind.PLATFORM.value,
    )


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
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Create a Buyer or Supplier organization. Platform kind is
    rejected by the request schema; status is always ``active``; the
    DB index ``uq_organization_name_per_kind`` enforces per-kind
    case-insensitive whitespace-trimmed uniqueness.

    Audit (3.6f-07): one ``organization.created`` event is added to the
    same session before commit; emit failure rolls back the org INSERT.
    The audit row's ``organization_id`` self-references the new org
    (RESTRICT FK is satisfied once the flushed org row is committed).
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
        db.flush()  # assign org.id and surface uniqueness before emit
        emit_audit(
            db, tenant=_admin_tenant(actor, org.id, org.kind),
            action="organization.created",
            entity_type="organization", entity_id=org.id,
            metadata={"name": org.name, "kind": org.kind,
                      "status": org.status},
            request_id=_rid(request),
        )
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
    organization_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Set a Buyer/Supplier tenant to ``suspended``. Idempotent: an
    already-suspended tenant returns 200 with its current summary and
    no UPDATE (and no audit) is emitted.

    Audit (3.6f-07): on a real status change, one
    ``organization.suspended`` event is added to the same session
    before commit.
    """
    org = _get_tenant_org(db, organization_id)
    target = OrganizationStatus.SUSPENDED.value
    if org.status != target:
        before = org.status
        org.status = target
        emit_audit(
            db, tenant=_admin_tenant(actor, org.id, org.kind),
            action="organization.suspended",
            entity_type="organization", entity_id=org.id,
            metadata={"name": org.name, "before": before, "after": target},
            request_id=_rid(request),
        )
        db.commit()
        db.refresh(org)
    return _to_summary(org)


@router.patch(
    "/organizations/{organization_id}/activate",
    response_model=OrganizationSummary,
)
def activate_organization(
    organization_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Set a Buyer/Supplier tenant to ``active``. Idempotent.

    Audit (3.6f-07): on a real status change, one
    ``organization.activated`` event is added to the same session
    before commit.
    """
    org = _get_tenant_org(db, organization_id)
    target = OrganizationStatus.ACTIVE.value
    if org.status != target:
        before = org.status
        org.status = target
        emit_audit(
            db, tenant=_admin_tenant(actor, org.id, org.kind),
            action="organization.activated",
            entity_type="organization", entity_id=org.id,
            metadata={"name": org.name, "before": before, "after": target},
            request_id=_rid(request),
        )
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
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Rename a Buyer or Supplier organization. Kind, status, id and
    created_at are preserved. Platform rows return the same generic 404
    as a missing UUID. Duplicate-name handling matches
    ``create_organization``.

    Audit (3.6f-07): one ``organization.renamed`` event with before/after
    names is added to the same session before commit. A no-op rename
    (same string after normalisation) still commits (preserving existing
    behavior) and emits an audit row with ``before == after``.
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

    before = org.name
    org.name = name
    try:
        emit_audit(
            db, tenant=_admin_tenant(actor, org.id, org.kind),
            action="organization.renamed",
            entity_type="organization", entity_id=org.id,
            metadata={"before": before, "after": name, "kind": org.kind},
            request_id=_rid(request),
        )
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


# ============================================================================
# Phase 3.6d Step 1 — GET /admin/users
# Read-only. Platform Super Admin can list every user across every tenant.
# ============================================================================

_USER_STATUSES = ("active", "suspended", "pending_verification")
_ROLES = tuple(r.value for r in MembershipRole)


class MembershipSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    organization_name: str
    organization_kind: str
    role: str


class UserSummary(BaseModel):
    # extra="forbid" so a stray field (e.g. password_hash) is rejected at
    # serialization — safe response fields only.
    model_config = ConfigDict(extra="forbid")

    id: UUID
    display_id: str | None = None
    email: str
    status: str
    created_at: datetime
    memberships: list[MembershipSummary]


class UserListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UserSummary]
    total: int
    page: int
    page_size: int
    total_pages: int


@router.get("/users", response_model=UserListResponse)
def list_users(
    q: str | None = Query(None, max_length=200),
    organization_id: UUID | None = Query(None),
    status: Literal[
        "active", "suspended", "pending_verification"
    ] | None = Query(None),
    role: Literal[
        "platform_super_admin",
        "support_coordination_admin",
        "buyer_owner_admin",
        "procurement_officer",
        "buyer_approver",
        "supplier_owner_admin",
        "supplier_quotation_user",
    ] | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _actor: SessionUser = Depends(require_platform_super_admin),  # Super Admin only (see get_user)
    db: Session = Depends(get_db),
) -> UserListResponse:
    """List users for Platform Admin. Every tenant is visible — Platform
    Admin role is authorized at router level.

    Filters: ``q`` is a case-insensitive substring on ``email`` (User has
    no name column). ``organization_id`` / ``role`` filter by membership
    (INNER JOIN when either is set, so users without a matching
    membership are excluded). ``status`` filters on ``app_user.status``.

    Ordering is newest-first with an id tiebreaker. ``password_hash`` is
    never selected or returned.
    """
    base = select(User.id).select_from(User)
    if q:
        term = q.strip()
        if term:
            base = base.where(User.email.ilike(f"%{term}%"))
    if status is not None:
        base = base.where(User.status == status)
    if organization_id is not None or role is not None:
        base = base.join(
            OrganizationMembership,
            OrganizationMembership.user_id == User.id,
        )
        if organization_id is not None:
            base = base.where(
                OrganizationMembership.organization_id == organization_id
            )
        if role is not None:
            base = base.where(OrganizationMembership.role == role)
        base = base.distinct()

    total = int(
        db.scalar(select(func.count()).select_from(base.subquery())) or 0
    )
    page_user_ids = list(db.scalars(
        select(User.id)
        .where(User.id.in_(base.subquery().select()))
        .order_by(User.created_at.desc(), User.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all())
    if not page_user_ids:
        return UserListResponse(
            items=[], total=total, page=page, page_size=page_size,
            total_pages=(ceil(total / page_size) if total else 0),
        )

    users = db.scalars(
        select(User)
        .where(User.id.in_(page_user_ids))
        .order_by(User.created_at.desc(), User.id.desc())
    ).all()
    membership_rows = db.execute(
        select(
            OrganizationMembership.user_id,
            OrganizationMembership.role,
            Organization.id,
            Organization.name,
            Organization.kind,
        )
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(OrganizationMembership.user_id.in_(page_user_ids))
    ).all()
    by_user: dict[UUID, list[MembershipSummary]] = {uid: [] for uid in page_user_ids}
    for user_id, mrole, org_id, org_name, org_kind in membership_rows:
        by_user[user_id].append(MembershipSummary(
            organization_id=org_id,
            organization_name=org_name,
            organization_kind=org_kind,
            role=mrole,
        ))

    items = [
        UserSummary(
            id=u.id,
            display_id=u.display_id,
            email=u.email,
            status=u.status,
            created_at=u.created_at,
            memberships=by_user.get(u.id, []),
        )
        for u in users
    ]
    return UserListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(ceil(total / page_size) if total else 0),
    )


_USER_NOT_FOUND = HTTPException(status_code=404, detail="user_not_found")
_EMAIL_UNIQUE_INDEX = "uq_app_user_email_lower"

# Per-process throttle for password resets. Matches the /auth/login/org
# limiter's 5-per-15-min window. Keyed by (admin_user_id, target_user_id)
# so one admin cannot repeatedly attempt resets against a single victim
# account, and one target cannot be hammered by several admins either.
# Per-process scope matches the existing limiter caveat in app.api.auth
# — swap for a shared store (Redis) once horizontally scaled.
_PASSWORD_RESET_LIMITER = FixedWindowRateLimiter(
    max_attempts=5, window_seconds=900,
)


class InitialMembershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    role: Literal[
        "platform_super_admin",
        "support_coordination_admin",
        "buyer_owner_admin",
        "procurement_officer",
        "buyer_approver",
        "supplier_owner_admin",
        "supplier_quotation_user",
    ]


class UserCreateRequest(BaseModel):
    # extra="forbid" so a client-supplied 'status' or 'password_hash' is
    # rejected at the schema layer. The handler owns status (always
    # 'active') and never accepts a pre-hashed password from the client.
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=5, max_length=400)
    initial_membership: InitialMembershipRequest | None = None


@router.post(
    "/users", response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    payload: UserCreateRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Create a user account, optionally with one initial membership,
    in a single atomic transaction.

    Email is normalised to lower-case. Password is Argon2id-hashed
    before INSERT; plaintext never reaches the DB. Status is always
    ``active``. If ``initial_membership`` is supplied the organization
    must exist and its kind must match the role (same matrix Step 6
    enforces); either failure prevents the user INSERT from being
    committed, so no orphan user is left behind.

    Audit (3.6f-09, Option A): one ``user.created`` event is added to
    the Platform tenant's history (user is a global identity, not
    bound to a buyer/supplier tenant). When ``initial_membership`` is
    supplied, a complementary ``membership.added`` event is also added
    to the TARGET org's history, mirroring what a separate POST
    /admin/users/{id}/memberships call would produce. Both emits run
    before commit so the three rows (user, membership, two audits)
    land atomically.
    """
    email_norm = payload.email.strip().lower()
    password = payload.password
    if not password.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="password_required",
        )

    # Pre-validate the optional membership BEFORE any INSERT so a bad
    # org / role pair never produces an orphan user.
    org = None
    if payload.initial_membership is not None:
        org = db.get(Organization, payload.initial_membership.organization_id)
        if org is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="organization_not_found",
            )
        if org.kind != _ROLE_KIND[payload.initial_membership.role]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="role_organization_kind_mismatch",
            )
        _refuse_new_super_admin(payload.initial_membership.role)

    user = User(
        email=email_norm,
        password_hash=hash_password(password),
        status=UserStatus.ACTIVE.value,
    )
    try:
        db.add(user)
        # flush() assigns user.id without committing so the audit event
        # and optional membership row can both reference it inside the
        # same transaction. A unique-email collision surfaces here
        # (before commit) and the except below rolls back everything.
        db.flush()
        emit_audit(
            db, tenant=_platform_tenant(actor),
            action="user.created", entity_type="user", entity_id=user.id,
            metadata={"status": user.status},
            request_id=_rid(request),
        )
        if payload.initial_membership is not None and org is not None:
            db.add(OrganizationMembership(
                user_id=user.id,
                organization_id=org.id,
                role=payload.initial_membership.role,
            ))
            emit_audit(
                db, tenant=_admin_tenant(actor, org.id, org.kind),
                action="membership.added",
                entity_type="user", entity_id=user.id,
                metadata={"role": payload.initial_membership.role,
                          "kind": org.kind},
                request_id=_rid(request),
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None,
        )
        if constraint == _EMAIL_UNIQUE_INDEX:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="email_taken",
            )
        raise
    db.refresh(user)
    return _user_summary(db, user)


def _memberships_for(db: Session, user_id: UUID) -> list[MembershipSummary]:
    rows = db.execute(
        select(
            OrganizationMembership.role,
            Organization.id,
            Organization.name,
            Organization.kind,
        )
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(OrganizationMembership.user_id == user_id)
        .order_by(Organization.name)
    ).all()
    return [
        MembershipSummary(
            organization_id=org_id,
            organization_name=org_name,
            organization_kind=org_kind,
            role=mrole,
        )
        for mrole, org_id, org_name, org_kind in rows
    ]


class UserUpdateRequest(BaseModel):
    # extra="forbid" so status, password, memberships, role or any other
    # field in the payload is rejected at the schema layer — the handler
    # updates email and nothing else.
    model_config = ConfigDict(extra="forbid")

    email: EmailStr


@router.patch("/users/{user_id}", response_model=UserSummary)
def update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Update a user's email. Password, status, memberships, roles and
    organization data are never touched. Email is normalised the same
    way as create / login (``strip().lower()``). An unchanged email is a
    no-op — the handler returns the current summary without emitting an
    UPDATE. Concurrent uniqueness conflicts collapse to the same
    ``409 email_taken`` as the plain duplicate case.

    Audit (3.6f-09): on a real email change, one ``user.updated`` event
    is added to the Platform tenant's history. Email values are NOT
    recorded (user PII minimisation); the event marks that the email
    changed, not what it became.
    """
    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND

    new_email = payload.email.strip().lower()
    if new_email == user.email:
        return UserSummary(
            id=user.id, email=user.email, status=user.status,
            created_at=user.created_at,
            memberships=_memberships_for(db, user.id),
        )

    user.email = new_email
    try:
        emit_audit(
            db, tenant=_platform_tenant(actor),
            action="user.updated", entity_type="user", entity_id=user.id,
            metadata={}, request_id=_rid(request),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None,
        )
        if constraint == _EMAIL_UNIQUE_INDEX:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="email_taken",
            )
        raise
    db.refresh(user)
    return UserSummary(
        id=user.id, email=user.email, status=user.status,
        created_at=user.created_at,
        memberships=_memberships_for(db, user.id),
    )


_PSA = MembershipRole.PLATFORM_SUPER_ADMIN.value
_PLATFORM = OrganizationKind.PLATFORM.value


def _user_summary(db: Session, user: User) -> UserSummary:
    return UserSummary(
        id=user.id, display_id=user.display_id, email=user.email, status=user.status,
        created_at=user.created_at,
        memberships=_memberships_for(db, user.id),
    )


def _is_active_platform_super_admin(db: Session, user_id: UUID) -> bool:
    """True iff ``user_id`` holds an active platform-super-admin membership
    on the one active platform org. Does not check user.status —
    callers inspect that themselves."""
    return db.scalar(
        select(OrganizationMembership.user_id)
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role == _PSA,
            Organization.kind == _PLATFORM,
            Organization.status == OrganizationStatus.ACTIVE.value,
        )
        .limit(1)
    ) is not None


def _count_other_active_platform_super_admins(
    db: Session, exclude_user_id: UUID,
) -> int:
    """Count distinct ACTIVE users who are platform-super-admin of an
    ACTIVE platform org, excluding ``exclude_user_id``."""
    return int(db.scalar(
        select(func.count(distinct(User.id)))
        .select_from(OrganizationMembership)
        .join(
            Organization,
            Organization.id == OrganizationMembership.organization_id,
        )
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.role == _PSA,
            Organization.kind == _PLATFORM,
            Organization.status == OrganizationStatus.ACTIVE.value,
            User.status == UserStatus.ACTIVE.value,
            User.id != exclude_user_id,
        )
    ) or 0)


# Role → expected organization kind. Derived from how the 7 MembershipRole
# values are used across the codebase; enforced on every membership write.
_ROLE_KIND: dict[str, str] = {
    MembershipRole.PLATFORM_SUPER_ADMIN.value: _PLATFORM,
    MembershipRole.SUPPORT_COORDINATION_ADMIN.value: _PLATFORM,
    MembershipRole.BUYER_OWNER_ADMIN.value: _BUYER,
    MembershipRole.PROCUREMENT_OFFICER.value: _BUYER,
    MembershipRole.BUYER_APPROVER.value: _BUYER,
    MembershipRole.SUPPLIER_OWNER_ADMIN.value: _SUPPLIER,
    MembershipRole.SUPPLIER_QUOTATION_USER.value: _SUPPLIER,
}


# Exactly one Super Admin exists (seeded by scripts/seed_platform_admin.py).
# No API path may grant the role again — not to a new user, not to an
# existing one. Admins are created with ``support_coordination_admin``.
_SUPER_ADMIN_SINGLETON = HTTPException(
    status_code=status.HTTP_409_CONFLICT,
    detail="super_admin_singleton",
)


def _refuse_new_super_admin(role: str) -> None:
    if role == MembershipRole.PLATFORM_SUPER_ADMIN.value:
        raise _SUPER_ADMIN_SINGLETON


class MembershipCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: UUID
    role: Literal[
        "platform_super_admin",
        "support_coordination_admin",
        "buyer_owner_admin",
        "procurement_officer",
        "buyer_approver",
        "supplier_owner_admin",
        "supplier_quotation_user",
    ]


@router.post(
    "/users/{user_id}/memberships",
    response_model=UserSummary,
    status_code=status.HTTP_201_CREATED,
)
def add_membership(
    user_id: UUID,
    payload: MembershipCreateRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Attach a membership to a user. Enforces the role↔kind matrix so
    e.g. assigning ``buyer_owner_admin`` to a supplier org is rejected
    with 400. A duplicate ``(user_id, organization_id)`` is 409
    membership_exists (composite PK). User email / password / status is
    never touched.

    Audit (3.6f-07): one ``membership.added`` event is added to the
    target org's audit history. Entity is the user (entity_type="user",
    entity_id=user_id); the composite (user, org) pair is identified
    jointly by ``organization_id`` + ``entity_id``.
    """
    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND
    org = db.get(Organization, payload.organization_id)
    if org is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="organization_not_found",
        )
    expected_kind = _ROLE_KIND[payload.role]
    if org.kind != expected_kind:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="role_organization_kind_mismatch",
        )
    _refuse_new_super_admin(payload.role)

    db.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id, role=payload.role,
    ))
    try:
        db.flush()
        emit_audit(
            db, tenant=_admin_tenant(actor, org.id, org.kind),
            action="membership.added",
            entity_type="user", entity_id=user.id,
            metadata={"role": payload.role, "kind": org.kind},
            request_id=_rid(request),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        # Composite PK collision is the only expected IntegrityError on
        # this INSERT path (user + org FKs are pre-checked above, role
        # CHECK is pre-validated by the Literal schema).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="membership_exists",
        )
    db.refresh(user)
    return _user_summary(db, user)


@router.delete(
    "/users/{user_id}/memberships/{organization_id}",
    response_model=UserSummary,
)
def remove_membership(
    user_id: UUID,
    organization_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Remove a (user, organization) membership. If the membership is the
    LAST active platform-super-admin seat, the request is refused with
    409 last_platform_admin. Advisory lock serialises every admin-count
    check so two concurrent removals cannot both pass "someone else
    remains" and leave zero admins.
    """
    db.execute(text(
        "SELECT pg_advisory_xact_lock(hashtext('platform_super_admin_guard'))"
    ))

    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND
    membership = db.get(OrganizationMembership, (user_id, organization_id))
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="membership_not_found",
        )

    # Last-platform-admin guard only applies when the membership being
    # removed is itself a platform-super-admin on an active platform org
    # held by an active user.
    if (
        membership.role == _PSA
        and user.status == UserStatus.ACTIVE.value
    ):
        org = db.get(Organization, organization_id)
        if (
            org is not None
            and org.kind == _PLATFORM
            and org.status == OrganizationStatus.ACTIVE.value
            and _count_other_active_platform_super_admins(db, user.id) == 0
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="last_platform_admin",
            )

    # Capture role BEFORE delete expires the attribute, and fetch org
    # once for both tenant attribution and the audit metadata.
    removed_role = membership.role
    tenant_org = db.get(Organization, organization_id)
    assert tenant_org is not None  # membership FK guarantees it
    db.delete(membership)
    emit_audit(
        db, tenant=_admin_tenant(actor, tenant_org.id, tenant_org.kind),
        action="membership.removed",
        entity_type="user", entity_id=user.id,
        metadata={"role": removed_role, "kind": tenant_org.kind},
        request_id=_rid(request),
    )
    db.commit()
    return _user_summary(db, user)


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(..., min_length=5, max_length=400)


@router.post(
    "/users/{user_id}/password-reset",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reset_user_password(
    user_id: UUID,
    payload: PasswordResetRequest,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> Response:
    """Set a new password for an existing user. The admin supplies the
    plaintext in the request body; the handler Argon2id-hashes it,
    writes the hash, and returns 204 with no body — plaintext never
    reaches the DB, logs, or the response. Email, status, roles and
    memberships are not touched.

    Rate-limit: 5 attempts per 15-minute window per (admin, target)
    pair. The 429 body matches the project's existing throttle shape.

    Session revocation: NOT supported. Sessions are HMAC-signed cookies
    with no per-user nonce or server-side revocation store. A user whose
    password is reset keeps any already-issued cookie until it expires.
    To force an immediate logout for Platform Super Admin targets, the
    caller can suspend+activate (``require_platform_super_admin``
    rechecks user.status on every request). For non-admin users, use
    ``PATCH .../suspend`` to block their next login.
    """
    # Defence-in-depth: dep already asserts these are not None.
    assert actor.user_id is not None
    key = f"pwreset:{actor.user_id}:{user_id}"
    if not _PASSWORD_RESET_LIMITER.allow(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_attempts",
        )

    password = payload.password
    if not password.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="password_required",
        )

    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND

    user.password_hash = hash_password(password)
    # Audit (3.6f-09): emit BEFORE commit so a failed audit rolls back
    # the hash update. Metadata is empty — never record passwords,
    # plaintext, hashes or reset tokens. Fact-only audit entry.
    emit_audit(
        db, tenant=_platform_tenant(actor),
        action="user.password_reset", entity_type="user",
        entity_id=user.id, metadata={}, request_id=_rid(request),
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/users/{user_id}/suspend", response_model=UserSummary)
def suspend_user(
    user_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Suspend a user. Idempotent. Refuses the LAST active platform
    super admin with ``409 last_platform_admin``.

    Concurrency: a transaction-scoped PostgreSQL advisory lock
    (``pg_advisory_xact_lock``) serialises every last-platform-admin
    check across the DB, so two concurrent suspend requests targeting
    different super-admins cannot both pass the "someone else exists"
    check and leave zero admins.
    """
    # Serialise last-admin checks. Released on commit/rollback.
    db.execute(text(
        "SELECT pg_advisory_xact_lock(hashtext('platform_super_admin_guard'))"
    ))

    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND

    target = UserStatus.SUSPENDED.value
    if user.status == target:
        return _user_summary(db, user)

    if _is_active_platform_super_admin(db, user.id):
        if _count_other_active_platform_super_admins(db, user.id) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="last_platform_admin",
            )

    before = user.status
    user.status = target
    emit_audit(
        db, tenant=_platform_tenant(actor),
        action="user.suspended", entity_type="user", entity_id=user.id,
        metadata={"before": before, "after": target},
        request_id=_rid(request),
    )
    db.commit()
    db.refresh(user)
    return _user_summary(db, user)


@router.patch("/users/{user_id}/activate", response_model=UserSummary)
def activate_user(
    user_id: UUID,
    request: Request,
    actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Activate a user. Idempotent. No last-admin guard needed —
    activation cannot reduce the admin count.

    Audit (3.6f-09): on a real status change, one ``user.activated``
    event is added to the Platform tenant's history.
    """
    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND

    target = UserStatus.ACTIVE.value
    if user.status != target:
        before = user.status
        user.status = target
        emit_audit(
            db, tenant=_platform_tenant(actor),
            action="user.activated", entity_type="user",
            entity_id=user.id,
            metadata={"before": before, "after": target},
            request_id=_rid(request),
        )
        db.commit()
        db.refresh(user)
    return _user_summary(db, user)


@router.get("/users/{user_id}", response_model=UserSummary)
def get_user(
    user_id: UUID,
    # User detail (emails, memberships) is Super Admin only: an Admin's
    # delegated work (registrations, invitations) never needs it.
    _actor: SessionUser = Depends(require_platform_super_admin),
    db: Session = Depends(get_db),
) -> UserSummary:
    """Return one user plus every organization membership they hold.

    A nonexistent user and any other lookup failure collapse to the same
    generic 404 ``user_not_found`` so a caller cannot probe for
    existence. ``password_hash`` is never selected into the response
    schema (``UserSummary`` has ``extra='forbid'``).
    """
    user = db.get(User, user_id)
    if user is None:
        raise _USER_NOT_FOUND
    return UserSummary(
        id=user.id,
        email=user.email,
        status=user.status,
        created_at=user.created_at,
        memberships=_memberships_for(db, user.id),
    )


__all__ = [
    "router",
    "AdminStatsResponse",
    "OrganizationSummary",
    "OrganizationListResponse",
    "OrganizationCreateRequest",
    "OrganizationUpdateRequest",
    "UserSummary",
    "UserListResponse",
    "MembershipSummary",
    "UserCreateRequest",
    "UserUpdateRequest",
    "MembershipCreateRequest",
    "InitialMembershipRequest",
    "PasswordResetRequest",
]
