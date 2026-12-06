"""Role hierarchy + role-checked login — DB-free.

Nothing here opens a database connection: ``get_db`` is overridden with an
in-memory fake and the membership query is stubbed. Covers:

* login with a chosen role group (match, mismatch, wrong password, pending /
  suspended user, unknown email = never-approved registration, multi-org filter);
* the Super Admin vs Admin platform gates;
* every /admin route's gate (Admin read-only except registration review);
* the single-Super-Admin rule on user / membership creation.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api import admin as admin_api
from app.api import auth as auth_api
from app.db.session import get_db
from app.main import app
from app.models.organization import Organization
from app.models.organization_membership import MembershipRole, OrganizationMembership
from app.models.user import User
from app.security import admin_auth
from app.security.admin_auth import require_platform_admin, require_platform_super_admin

R = MembershipRole
ALL_ROLES = [r.value for r in R]


# ---------------------------------------------------------------- fakes
class FakeDB:
    def __init__(self) -> None:
        self.rows: dict[tuple[type, Any], Any] = {}
        self.user: Any = None
        self.added: list[Any] = []

    def scalar(self, _stmt: Any) -> Any:  # login: user lookup by email
        return self.user

    def get(self, model: type, key: Any) -> Any:
        return self.rows.get((model, key))

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    def flush(self) -> None:  # pragma: no cover - must never be reached in the singleton tests
        raise AssertionError("no write may happen")


def _org(kind: str, status: str = "active") -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), kind=kind, status=status, name=f"{kind}-org")


def _kind_for(role: str) -> str:
    return {"super_admin": "platform", "admin": "platform", "buyer": "buyer",
            "supplier": "supplier"}[auth_api.ROLE_GROUP[role]]


@pytest.fixture
def login(monkeypatch: pytest.MonkeyPatch):
    """POST /auth/login/org against a fake user whose memberships are given."""
    db = FakeDB()
    captured: dict[str, Any] = {}

    def fake_cookies(_response, _settings, **kw):  # never signs a real cookie
        captured.update(kw)
        return "csrf-test"

    monkeypatch.setattr(auth_api, "argon2_verify", lambda pw, _h: pw == "right-password")
    monkeypatch.setattr(auth_api, "set_auth_cookies_v2", fake_cookies)
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    def call(*, roles: list[str], user_status: str = "active", password: str = "right-password",
             role_group: str | None = None, exists: bool = True, explicit_org: bool = False,
             extra: dict | None = None):
        captured.clear()
        uid = uuid4()
        db.user = SimpleNamespace(id=uid, email="x@example.com", password_hash="h",
                                  status=user_status) if exists else None
        pairs = []
        for role in roles:
            org = _org(_kind_for(role))
            m = SimpleNamespace(user_id=uid, organization_id=org.id, role=role)
            pairs.append((m, org))
            db.rows[(Organization, org.id)] = org
            db.rows[(OrganizationMembership, (uid, org.id))] = m
        monkeypatch.setattr(auth_api, "_active_memberships", lambda _db, _uid: list(pairs))
        body: dict[str, Any] = {"email": f"{uuid.uuid4().hex}@example.com", "password": password}
        if role_group is not None:
            body["role_group"] = role_group
        if explicit_org:
            body["organization_id"] = str(pairs[0][1].id)
        body.update(extra or {})
        return client.post("/auth/login/org", json=body), captured

    yield call
    app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------- login
GROUP_OF = {
    "platform_super_admin": "super_admin", "support_coordination_admin": "admin",
    "buyer_owner_admin": "buyer", "procurement_officer": "buyer", "buyer_approver": "buyer",
    "supplier_owner_admin": "supplier", "supplier_quotation_user": "supplier",
}


def test_every_role_has_exactly_one_login_group() -> None:
    assert auth_api.ROLE_GROUP == GROUP_OF
    assert set(auth_api.ROLE_GROUP) == set(ALL_ROLES)


@pytest.mark.parametrize("role", ALL_ROLES)
def test_correct_role_choice_signs_in_with_the_db_role(login, role: str) -> None:
    resp, cookie = login(roles=[role], role_group=GROUP_OF[role])
    assert resp.status_code == 200, resp.text
    assert resp.json()["csrf_token"] == "csrf-test"
    assert cookie["role"] == role  # signed role comes from the DB membership


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize("chosen", ["super_admin", "admin", "buyer", "supplier"])
def test_wrong_role_choice_is_refused(login, role: str, chosen: str) -> None:
    if GROUP_OF[role] == chosen:
        pytest.skip("matching choice covered above")
    resp, cookie = login(roles=[role], role_group=chosen)
    assert resp.status_code == 403
    assert resp.json() == {"detail": "role_not_authorized"}
    assert cookie == {}  # no session issued


def test_wrong_role_choice_refused_on_explicit_org_path(login) -> None:
    resp, cookie = login(roles=["buyer_owner_admin"], role_group="supplier", explicit_org=True)
    assert resp.status_code == 403 and cookie == {}


def test_buyer_cannot_claim_admin_or_super_admin(login) -> None:
    for chosen in ("admin", "super_admin"):
        resp, cookie = login(roles=["buyer_owner_admin"], role_group=chosen)
        assert resp.status_code == 403 and cookie == {}


def test_wrong_password_is_generic_401_even_with_matching_role(login) -> None:
    resp, cookie = login(roles=["buyer_owner_admin"], role_group="buyer", password="nope")
    assert resp.status_code == 401
    assert resp.json() == {"detail": "invalid_credentials"}
    assert cookie == {}


@pytest.mark.parametrize("status", ["pending_verification", "suspended"])
def test_pending_or_suspended_user_cannot_log_in(login, status: str) -> None:
    resp, cookie = login(roles=["buyer_owner_admin"], role_group="buyer", user_status=status)
    assert resp.status_code == 401 and cookie == {}


def test_pending_or_rejected_registration_has_no_account(login) -> None:
    # Registration creates NO user until approval, so a pending or rejected
    # applicant is an unknown email: generic 401.
    resp, cookie = login(roles=[], role_group="buyer", exists=False)
    assert resp.status_code == 401 and cookie == {}


def test_role_choice_filters_multi_membership(login) -> None:
    resp, cookie = login(roles=["buyer_owner_admin", "supplier_owner_admin"], role_group="supplier")
    assert resp.status_code == 200
    assert cookie["role"] == "supplier_owner_admin"


def test_without_role_choice_old_clients_keep_working(login) -> None:
    resp, cookie = login(roles=["procurement_officer"])
    assert resp.status_code == 200 and cookie["role"] == "procurement_officer"


@pytest.mark.parametrize("extra", [{"role": "platform_super_admin"}, {"role_group": "root"},
                                   {"organization_kind": "platform"}])
def test_client_cannot_send_role_claims(login, extra: dict) -> None:
    resp, cookie = login(roles=["buyer_owner_admin"], extra=extra)
    assert resp.status_code == 422 and cookie == {}


# ---------------------------------------------------------------- platform gates
def _gate_db(role_in_db: str, *, org_kind: str = "platform", user_status: str = "active"):
    db = FakeDB()
    uid, org = uuid4(), _org(org_kind)
    db.rows[(Organization, org.id)] = org
    db.rows[(User, uid)] = SimpleNamespace(id=uid, status=user_status)
    db.rows[(OrganizationMembership, (uid, org.id))] = SimpleNamespace(
        user_id=uid, organization_id=org.id, role=role_in_db)
    return db, uid, org.id


def _call_gate(monkeypatch, gate, *, signed_role: str, db_role: str | None = None, **kw):
    db, uid, oid = _gate_db(db_role or signed_role, **kw)
    session = SimpleNamespace(legacy_mode=False, role=signed_role, user_id=uid, current_org_id=oid)
    monkeypatch.setattr(admin_auth, "_parse_request_session", lambda _r, _s: session)
    return gate(request=None, settings=None, db=db)  # type: ignore[arg-type]


def test_super_admin_passes_both_gates(monkeypatch) -> None:
    for gate in (require_platform_super_admin, require_platform_admin):
        assert _call_gate(monkeypatch, gate, signed_role="platform_super_admin")


def test_admin_passes_admin_gate_but_not_super_gate(monkeypatch) -> None:
    assert _call_gate(monkeypatch, require_platform_admin, signed_role="support_coordination_admin")
    with pytest.raises(HTTPException) as exc:
        _call_gate(monkeypatch, require_platform_super_admin, signed_role="support_coordination_admin")
    assert exc.value.status_code == 403


@pytest.mark.parametrize("role", ["buyer_owner_admin", "procurement_officer", "buyer_approver",
                                  "supplier_owner_admin", "supplier_quotation_user"])
def test_buyer_and_supplier_never_pass_platform_gates(monkeypatch, role: str) -> None:
    for gate in (require_platform_admin, require_platform_super_admin):
        with pytest.raises(HTTPException):
            _call_gate(monkeypatch, gate, signed_role=role, org_kind=_kind_for(role))


def test_admin_cookie_with_changed_db_role_is_refused(monkeypatch) -> None:
    # Cookie says Admin, DB membership was downgraded → refused immediately.
    with pytest.raises(HTTPException):
        _call_gate(monkeypatch, require_platform_admin, signed_role="support_coordination_admin",
                   db_role="buyer_owner_admin")


def test_admin_cookie_cannot_claim_super_admin(monkeypatch) -> None:
    # Cookie forged/stale as Super Admin while the DB says Admin → refused.
    with pytest.raises(HTTPException):
        _call_gate(monkeypatch, require_platform_super_admin, signed_role="platform_super_admin",
                   db_role="support_coordination_admin")


@pytest.mark.parametrize("kw", [{"org_kind": "buyer"}, {"user_status": "suspended"}])
def test_admin_on_wrong_org_or_suspended_is_refused(monkeypatch, kw) -> None:
    with pytest.raises(HTTPException):
        _call_gate(monkeypatch, require_platform_admin, signed_role="support_coordination_admin", **kw)


# ---------------------------------------------------------------- /admin route gating
# Behavioural check over HTTP (public API only): the Super-Admin gate is
# stubbed to answer 403 "SUPER_ONLY", the Admin gate to admit, and get_db to
# answer 418 "REACHED". So for an Admin session each route answers either
# SUPER_ONLY (blocked) or something else (admitted). No DB is touched.
ADMIN_DELEGATED = {  # the only state-changing admin endpoints an Admin may call
    ("POST", "/admin/registrations/{registration_id}/approve"),
    ("POST", "/admin/registrations/{registration_id}/reject"),
    ("POST", "/admin/invitations"),
    ("POST", "/admin/invitations/{invitation_id}/revoke"),
}
# Reads an Admin may NOT make: full user directory (emails), org members, unrestricted audit, settings.
SUPER_ONLY_READS = {
    ("GET", "/admin/users"),
    ("GET", "/admin/users/{user_id}"),
    ("GET", "/admin/organizations/{organization_id}/members"),
    ("GET", "/admin/audit-events"),
    ("GET", "/admin/settings"),
    ("GET", "/admin/projects"),
    ("GET", "/admin/projects/{project_id}"),
}


@pytest.fixture
def as_admin():
    def admin_gate():
        return SimpleNamespace(user_id=uuid4(), current_org_id=uuid4(), role="support_coordination_admin",
                               legacy_mode=False)

    def super_gate():
        raise HTTPException(status_code=403, detail="SUPER_ONLY")

    def db_stub():
        raise HTTPException(status_code=418, detail="REACHED")

    app.dependency_overrides[require_platform_admin] = admin_gate
    app.dependency_overrides[require_platform_super_admin] = super_gate
    app.dependency_overrides[get_db] = db_stub
    client = TestClient(app, raise_server_exceptions=False)
    paths = app.openapi()["paths"]
    results: dict[tuple[str, str], int | str] = {}
    for path, ops in paths.items():
        if not path.startswith("/admin"):
            continue
        url = path
        for name in [seg[1:-1] for seg in path.split("/") if seg.startswith("{")]:
            url = url.replace("{" + name + "}", str(uuid4()))
        for method in ops:
            r = client.request(method.upper(), url, json={})
            detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else None
            results[(method.upper(), path)] = "SUPER_ONLY" if detail == "SUPER_ONLY" else r.status_code
    yield results
    for dep in (require_platform_admin, require_platform_super_admin, get_db):
        app.dependency_overrides.pop(dep, None)


def test_admin_routes_exist(as_admin) -> None:
    assert len(as_admin) >= 15
    for key in ADMIN_DELEGATED | {("POST", "/admin/users"), ("GET", "/admin/registrations")}:
        assert key in as_admin, key


def test_every_state_changing_admin_route_blocks_admin(as_admin) -> None:
    for (method, path), outcome in as_admin.items():
        if method in {"POST", "PATCH", "PUT", "DELETE"} and (method, path) not in ADMIN_DELEGATED:
            assert outcome == "SUPER_ONLY", (method, path, outcome)


def test_admin_may_read_and_review_registrations(as_admin) -> None:
    for (method, path), outcome in as_admin.items():
        if (method == "GET" and (method, path) not in SUPER_ONLY_READS) or (method, path) in ADMIN_DELEGATED:
            assert outcome != "SUPER_ONLY", (method, path)


def test_admin_cannot_read_user_directory_audit_or_settings(as_admin) -> None:
    for key in SUPER_ONLY_READS:
        assert as_admin.get(key) == "SUPER_ONLY", key


def test_admin_cannot_create_users_memberships_or_orgs(as_admin) -> None:
    for key in [("POST", "/admin/users"), ("POST", "/admin/users/{user_id}/memberships"),
                ("POST", "/admin/organizations"), ("POST", "/admin/users/{user_id}/password-reset")]:
        if key in as_admin:
            assert as_admin[key] == "SUPER_ONLY", key


def test_admin_routes_refuse_buyer_and_supplier_sessions(monkeypatch) -> None:
    # Real gates, real cookie parsing stubbed to a buyer / supplier session.
    for role, kind in (("buyer_owner_admin", "buyer"), ("supplier_owner_admin", "supplier")):
        db, uid, oid = _gate_db(role, org_kind=kind)
        sess = SimpleNamespace(legacy_mode=False, role=role, user_id=uid, current_org_id=oid)
        monkeypatch.setattr(admin_auth, "_parse_request_session", lambda _r, _s, s=sess: s)
        app.dependency_overrides[get_db] = lambda db=db: db
        try:
            client = TestClient(app)
            for url in ("/admin/stats", "/admin/users", "/admin/registrations", "/admin/projects",
                        f"/admin/projects/{uuid.uuid4()}"):
                r = client.get(url)
                assert r.status_code == 403 and r.json() == {"detail": "platform_admin_required"}, (role, url)
        finally:
            app.dependency_overrides.pop(get_db, None)


# ---------------------------------------------------------------- Super Admin singleton
def test_membership_api_refuses_a_second_super_admin() -> None:
    db = FakeDB()
    uid, plat = uuid4(), _org("platform")
    db.rows[(User, uid)] = SimpleNamespace(id=uid, status="active")
    db.rows[(Organization, plat.id)] = plat
    payload = admin_api.MembershipCreateRequest(organization_id=plat.id, role="platform_super_admin")
    with pytest.raises(HTTPException) as exc:
        admin_api.add_membership(uid, payload, request=None, actor=None, db=db)  # type: ignore[arg-type]
    assert exc.value.status_code == 409 and exc.value.detail == "super_admin_singleton"
    assert db.added == []


def test_user_create_refuses_initial_super_admin_membership() -> None:
    db, plat = FakeDB(), _org("platform")
    db.rows[(Organization, plat.id)] = plat
    payload = admin_api.UserCreateRequest(
        email="new@example.com", password="long-enough",
        initial_membership={"organization_id": str(plat.id), "role": "platform_super_admin"},
    )
    with pytest.raises(HTTPException) as exc:
        admin_api.create_user(payload, request=None, actor=None, db=db)  # type: ignore[arg-type]
    assert exc.value.status_code == 409 and exc.value.detail == "super_admin_singleton"
    assert db.added == []


def test_super_admin_can_still_add_an_admin_membership_past_the_guard() -> None:
    # The guard only blocks platform_super_admin; Admin reaches the INSERT.
    db = FakeDB()
    uid, plat = uuid4(), _org("platform")
    db.rows[(User, uid)] = SimpleNamespace(id=uid, status="active")
    db.rows[(Organization, plat.id)] = plat
    payload = admin_api.MembershipCreateRequest(organization_id=plat.id, role="support_coordination_admin")
    with pytest.raises(AssertionError, match="no write may happen"):
        admin_api.add_membership(uid, payload, request=None, actor=None, db=db)  # type: ignore[arg-type]
    assert len(db.added) == 1 and db.added[0].role == "support_coordination_admin"


def test_registration_and_invitation_schemas_never_offer_platform_roles() -> None:
    from pydantic import ValidationError

    from app.api.registration import InvitationCreateRequest, RegistrationCreateRequest
    role_field = InvitationCreateRequest.model_fields["role"].annotation
    assert "platform_super_admin" not in str(role_field)
    assert "support_coordination_admin" not in str(role_field)
    base = dict(organization_name="Acme", full_name="A B", email="a@example.com", password="long-enough")
    for kind in ("buyer", "supplier"):
        RegistrationCreateRequest(kind=kind, **base)
    for kind in ("platform", "admin", "super_admin"):
        with pytest.raises(ValidationError):
            RegistrationCreateRequest(kind=kind, **base)
    with pytest.raises(ValidationError):  # no client-chosen role or org on public registration
        RegistrationCreateRequest(kind="buyer", role="platform_super_admin", **base)
