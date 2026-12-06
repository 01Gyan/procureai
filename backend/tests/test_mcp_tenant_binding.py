"""MCP identity binding: every tool call is bound to the token's verified
user + organization + role and re-authorised with the T31 rules.

DB-independent: ``SessionLocal`` is replaced by ``FakeDB`` and every impl /
specialist runner by a recorder. Transport-level HTTP flows live in
test_mcp_http_transport.py; these cover the stdio path end-to-end through
``server.call_tool`` and the shared gate directly.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
from typing import Any
from uuid import uuid4

import pytest

from app.api import mcp_tokens
from app.mcp.auth import BearerTokenVerifier
from app.mcp.tenant import STDIO_TOKEN_ENV, TOKEN_ROLES, TOOL_ROLES, authorize
from app.models.organization_membership import MembershipRole
from app.security.tenant_auth import TenantAccessDenied, TenantContext
from app.specialists.registry import all_specs
from tests import _mcp_fakes as F

srv_mod = importlib.import_module("app.mcp.server")  # app.mcp re-exports the instance as `server`

ORIGINAL = {
    "riskgraph.get": ("riskgraph_impl", "riskgraph"),
    "decisions.scores": ("scores_impl", "decisions.scores"),
    "bidlevel.get": ("bidlevel_impl", "bidlevel"),
    "anomaly.flags.list": ("anomaly_flags_list_impl", "anomaly.flags"),
    "compliance.checks.list": ("compliance_checks_impl", "compliance.checks"),
}
SPECIALIST = {s.mcp_tool: s.name for s in all_specs() if s.mcp_tool and not s.writes}
ALL_TOOLS = set(ORIGINAL) | set(SPECIALIST)
BUYER_ROLES = ["buyer_owner_admin", "procurement_officer", "buyer_approver"]
SUPPLIER_ROLES = ["supplier_owner_admin", "supplier_quotation_user"]
PLATFORM_ROLES = ["platform_super_admin", "support_coordination_admin"]
KIND = {**{r: "buyer" for r in BUYER_ROLES}, **{r: "supplier" for r in SUPPLIER_ROLES},
        **{r: "platform" for r in PLATFORM_ROLES}}


@pytest.fixture
def env(monkeypatch):
    """Fake DB + settings + recording impls; returns a helper namespace."""
    db = F.FakeDB()
    calls: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(srv_mod, "get_settings", lambda: F.settings())
    monkeypatch.setattr(srv_mod, "SessionLocal", lambda: F.FakeSessionCM(db))
    for tool, (impl, label) in ORIGINAL.items():
        def _impl(_db, project_id, _label=label):
            calls.append((_label, {"project_id": str(project_id)}))
            return {**F.envelope(project_id=str(project_id)), "specialist": _label}
        monkeypatch.setattr(srv_mod, impl, _impl)

    def _run(_db, **kw):
        calls.append((kw["agent"], kw))
        return {**F.envelope(), "specialist": kw["agent"]}
    monkeypatch.setattr(srv_mod, "run_specialist", _run)
    monkeypatch.delenv(STDIO_TOKEN_ENV, raising=False)

    class E:
        pass
    e = E()
    e.db, e.calls, e.mp = db, calls, monkeypatch
    e.server = srv_mod.build_server()  # stdio instance: token from PROCUREAI_MCP_TOKEN
    return e


def _call(e, tool: str, args: dict[str, Any], tok: str | None) -> dict[str, Any]:
    if tok is None:
        e.mp.delenv(STDIO_TOKEN_ENV, raising=False)
    else:
        e.mp.setenv(STDIO_TOKEN_ENV, tok)
    return asyncio.run(e.server.call_tool(tool, args)).structured_content


def _buyer(e, role: str = "procurement_officer"):
    org = e.db.org("buyer")
    uid = e.db.member(org, role)
    return org, uid, F.token(uid, org, role)


def _args(e, tool: str, org) -> dict[str, Any]:
    if tool == "supplier.prequalify":
        return {"params": {"supplier_organization_id": str(uuid4())}}
    return {"project_id": str(e.db.project(org))}


# ---- Registration / schema ---------------------------------------------------------

def test_all_eleven_tools_registered_with_explicit_role_lists():
    names = {t.name for t in asyncio.run(srv_mod.build_server().list_tools())}
    assert names == ALL_TOOLS and len(names) == 11
    assert set(TOOL_ROLES) == ALL_TOOLS  # every tool has an explicit allow-list


def test_write_specialists_never_registered():
    names = {t.name for t in asyncio.run(srv_mod.build_server().list_tools())}
    writers = {s.mcp_tool for s in all_specs() if s.writes}
    assert names.isdisjoint(writers - {None})
    assert "document_ocr" not in names


def test_no_tool_schema_accepts_organization_or_role():
    for t in asyncio.run(srv_mod.build_server().list_tools()):
        props = set((t.input_schema or {}).get("properties", {}))
        assert not props & {"organization_id", "org", "org_id", "role", "user_id"}, t.name


def test_http_and_stdio_register_identical_tools(monkeypatch):
    monkeypatch.setattr(srv_mod, "get_settings", lambda: F.settings())
    shape = lambda s: {t.name: (t.description, t.input_schema) for t in asyncio.run(s.list_tools())}  # noqa: E731
    assert shape(srv_mod.build_server()) == shape(srv_mod.build_server(with_http_auth=True))


# ---- Authentication failures (stdio path, every tool) ------------------------------

@pytest.mark.parametrize("tool", sorted(ALL_TOOLS))
def test_missing_token_denied_on_every_tool(env, tool):
    org, _, _ = _buyer(env)
    out = _call(env, tool, _args(env, tool, org), None)
    assert out["status"] == "failed" and out["error"]["code"] == "unauthorized"
    assert env.calls == []


@pytest.mark.parametrize("bad", ["", "garbage", "a.b", "x" * 300])
def test_invalid_token_denied(env, bad):
    org, _, _ = _buyer(env)
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))}, bad)
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_expired_token_denied(env):
    org = env.db.org("buyer")
    uid = env.db.member(org, "procurement_officer")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.expired_token(uid, org, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_token_signed_with_other_secret_denied(env):
    org = env.db.org("buyer")
    uid = env.db.member(org, "procurement_officer")
    tok = F.token(uid, org, "procurement_officer", secret="z" * 48)
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))}, tok)
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_unconfigured_signing_secret_fails_closed(env):
    org, _, tok = _buyer(env)
    env.mp.setattr(srv_mod, "get_settings", lambda: F.settings(mcp_http_token_secret="short"))
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))}, tok)
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_legacy_token_without_identity_claims_rejected():
    import base64, hashlib, hmac, json, time  # noqa: E401
    now = int(time.time())
    body = json.dumps({"sub": "amber", "iat": now, "exp": now + 60, "scope": F.SCOPES,
                       "aud": F.RESOURCE}).encode()
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    legacy = f"{b64(body)}.{b64(hmac.new(F.SECRET.encode(), body, hashlib.sha256).digest())}"
    v = BearerTokenVerifier(secret=F.SECRET, resource_url=F.RESOURCE, required_scopes=F.SCOPES)
    assert v.decode(legacy) is None


# ---- Identity revalidation (revocation by DB state) ---------------------------------

def test_inactive_user_denied(env):
    org = env.db.org("buyer")
    uid = env.db.member(org, "procurement_officer", user_status="suspended")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.token(uid, org, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_unknown_user_denied(env):
    org = env.db.org("buyer")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.token(uuid4(), org, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("status", ["suspended", "pending"])
def test_inactive_organization_denied(env, status):
    org = env.db.org("buyer", status=status)
    uid = env.db.member(org, "procurement_officer")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.token(uid, org, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_unknown_organization_denied(env):
    org, uid, _ = _buyer(env)
    other = uuid4()  # signed, but no such organization
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.token(uid, other, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized"


def test_removed_membership_revokes_token(env):
    org, uid, tok = _buyer(env)
    pid = str(env.db.project(org))
    assert _call(env, "riskgraph.get", {"project_id": pid}, tok)["status"] == "ok"
    from app.models.organization_membership import OrganizationMembership
    del env.db.rows[(OrganizationMembership, (uid, org))]
    assert _call(env, "riskgraph.get", {"project_id": pid}, tok)["error"]["code"] == "unauthorized"


def test_role_change_revokes_token(env):
    org, uid, tok = _buyer(env, "procurement_officer")
    from app.models.organization_membership import OrganizationMembership
    env.db.rows[(OrganizationMembership, (uid, org))].role = "buyer_approver"
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))}, tok)
    assert out["error"]["code"] == "unauthorized"


def test_membership_in_other_org_does_not_authorise_claimed_org(env):
    # User is a member of A only; a token naming B (e.g. forged role/org pair) is denied.
    a = env.db.org("buyer")
    b = env.db.org("buyer")
    uid = env.db.member(a, "procurement_officer")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(b))},
                F.token(uid, b, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_role_on_wrong_organization_kind_denied(env):
    org = env.db.org("supplier")  # corrupted row: buyer role on a supplier org
    uid = env.db.member(org, "procurement_officer")
    out = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))},
                F.token(uid, org, "procurement_officer"))
    assert out["error"]["code"] == "unauthorized"


# ---- Role allow-lists ----------------------------------------------------------------

@pytest.mark.parametrize("role", BUYER_ROLES)
@pytest.mark.parametrize("tool", sorted(ALL_TOOLS))
def test_buyer_roles_allowed_on_every_tool(env, tool, role):
    org, _, tok = _buyer(env, role)
    out = _call(env, tool, _args(env, tool, org), tok)
    assert out["status"] == "ok", out
    assert len(env.calls) == 1


@pytest.mark.parametrize("role", SUPPLIER_ROLES + PLATFORM_ROLES)
@pytest.mark.parametrize("tool", sorted(ALL_TOOLS))
def test_supplier_and_platform_roles_denied_on_every_tool(env, tool, role):
    org = env.db.org(KIND[role])
    uid = env.db.member(org, role)
    out = _call(env, tool, _args(env, tool, org), F.token(uid, org, role))
    assert out["error"]["code"] == "unauthorized" and env.calls == []


def test_unknown_tool_name_is_default_deny():
    db = F.FakeDB()
    org = db.org("buyer")
    uid = db.member(org, "procurement_officer")
    with pytest.raises(TenantAccessDenied):
        authorize(db, F.token(uid, org, "procurement_officer"), "not.a.tool", F.settings())


# ---- Cross-tenant project access -----------------------------------------------------

@pytest.mark.parametrize("tool", sorted(ALL_TOOLS - {"supplier.prequalify"}))
def test_cross_tenant_project_is_opaque_not_found(env, tool):
    org_a, _, tok_a = _buyer(env)
    org_b = env.db.org("buyer")
    foreign = str(env.db.project(org_b))
    missing = str(uuid4())
    out_foreign = _call(env, tool, {"project_id": foreign}, tok_a)
    out_missing = _call(env, tool, {"project_id": missing}, tok_a)
    assert out_foreign["error"]["code"] == "project_not_found"
    # Same answer whether the project is foreign or absent: no existence oracle.
    assert out_foreign["error"] == out_missing["error"]
    assert env.calls == []


# ---- organization_id / role can never be overridden by the caller ------------------

@pytest.mark.parametrize("tool", sorted(SPECIALIST))
def test_params_cannot_override_organization_or_role(env, tool):
    org_a, uid_a, tok_a = _buyer(env, "buyer_approver")
    org_b = env.db.org("buyer")
    args = _args(env, tool, org_a)
    args["params"] = {**args.get("params", {}), "organization_id": str(org_b),
                      "role": "platform_super_admin", "user_id": str(uuid4())}
    out = _call(env, tool, args, tok_a)
    assert out["status"] == "ok"
    _, kw = env.calls[-1]
    assert kw["organization_id"] == org_a
    assert kw["role"] == "buyer_approver" and kw["user_id"] == uid_a
    assert kw["allow_writes"] is False and kw["trace"] is False


@pytest.mark.parametrize("tool", sorted(ORIGINAL))
def test_extra_organization_argument_is_never_used(env, tool):
    org_a, _, tok_a = _buyer(env)
    org_b = env.db.org("buyer")
    foreign = str(env.db.project(org_b))
    try:
        out = _call(env, tool, {"project_id": foreign, "organization_id": str(org_b)}, tok_a)
    except Exception:
        return  # SDK rejected the unknown argument: also safe
    assert out["error"]["code"] == "project_not_found" and env.calls == []


def test_project_id_with_invalid_uuid_reaches_impl_validation(env):
    _, _, tok = _buyer(env)
    _call(env, "riskgraph.get", {"project_id": "not-a-uuid"}, tok)
    assert env.calls == [("riskgraph", {"project_id": "not-a-uuid"})]


def test_specialist_invalid_project_id_is_validation_error(env):
    _, _, tok = _buyer(env)
    out = _call(env, "leadtime.predict", {"project_id": "nope"}, tok)
    assert out["error"]["code"] == "validation_error" and env.calls == []


def test_envelope_v1_preserved_on_denial(env):
    out = _call(env, "bidlevel.get", {"project_id": str(uuid4())}, None)
    assert out["envelope_version"] == "1.0" and out["specialist"] == "bidlevel"
    assert out["human_escalation_required"] is True or out["status"] == "failed"
    assert "unauthorized" == out["error"]["message"]  # generic: no enumeration detail


def test_stdio_db_session_rolled_back_after_specialist(env):
    org, _, tok = _buyer(env)
    _call(env, "leadtime.predict", {"project_id": str(env.db.project(org))}, tok)
    assert env.db.rolled_back == 1


# ---- Token issuance (POST /mcp/tokens), called directly ------------------------------

class _IssueDB:
    def __init__(self):
        self.added, self.commits = [], 0

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1


class _Req:
    class state:  # noqa: N801
        request_id = "req-1"


def test_issuance_gate_allows_only_tool_capable_roles():
    assert {r.value for r in mcp_tokens._ISSUE_ROLES} == set(BUYER_ROLES) == set(TOKEN_ROLES)


def test_issued_token_carries_session_identity_and_works(env):
    org = env.db.org("buyer")
    uid = env.db.member(org, "buyer_owner_admin")
    tenant = TenantContext(organization_id=org, organization_kind="buyer", user_id=uid, role="buyer_owner_admin")
    from fastapi import Response
    resp = Response()
    issue_db = _IssueDB()
    out = mcp_tokens.issue_mcp_token(_Req(), resp, tenant, F.settings(), issue_db)
    assert out.organization_id == org and out.role == "buyer_owner_admin"
    assert resp.headers["Cache-Control"] == "no-store"
    assert issue_db.commits == 1 and issue_db.added[0].action == "mcp_access.granted"
    assert "token" not in str(issue_db.added[0].event_metadata).lower()  # never audited
    claims = BearerTokenVerifier(secret=F.SECRET, resource_url=F.RESOURCE, required_scopes=F.SCOPES).decode(
        out.access_token)
    assert claims["sub"] == str(uid) and claims["org"] == str(org) and claims["role"] == "buyer_owner_admin"
    res = _call(env, "riskgraph.get", {"project_id": str(env.db.project(org))}, out.access_token)
    assert res["status"] == "ok"


def test_issuance_fails_closed_when_signing_unconfigured():
    from fastapi import HTTPException, Response
    tenant = TenantContext(organization_id=uuid4(), organization_kind="buyer", user_id=uuid4(),
                           role="procurement_officer")
    with pytest.raises(HTTPException) as exc:
        mcp_tokens.issue_mcp_token(_Req(), Response(), tenant, F.settings(mcp_http_token_secret=""), _IssueDB())
    assert exc.value.status_code == 503


def test_issuance_takes_no_organization_or_role_input():
    params = set(inspect.signature(mcp_tokens.issue_mcp_token).parameters)
    assert params == {"request", "response", "tenant", "settings", "db"}


def test_membership_role_enum_covers_every_allow_list_role():
    valid = {r.value for r in MembershipRole}
    for roles in TOOL_ROLES.values():
        assert roles <= valid
