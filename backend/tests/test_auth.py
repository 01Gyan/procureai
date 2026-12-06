"""Phase-1 auth security tests.

Covers: unauth-rejection on every router, login happy + wrong creds, session
expiry, tampered cookies, CSRF double-submit (missing / mismatched / safe
methods bypass), logout clears session, reviewer identity derived from
session (not the client body), and docs disabled when APP_ENV=production.
"""

from __future__ import annotations

import time
from decimal import Decimal

import pytest

from app.auth import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE


# ---- Unauth → 401 on every mutating router entry point ---------------------


UNAUTH_PROBES = [
    ("GET", "/projects"),
    ("POST", "/projects"),
    ("GET", "/suppliers"),
    ("POST", "/suppliers"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/documents"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/compliance-checks"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/anomaly-flags"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/riskgraph"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/decisions/scores"),
    ("GET", "/projects/00000000-0000-0000-0000-000000000000/bidlevel"),
    ("DELETE", "/documents/00000000-0000-0000-0000-000000000000"),
]


@pytest.mark.parametrize("method,path", UNAUTH_PROBES)
def test_protected_route_requires_session(anonymous_client, method, path):
    resp = anonymous_client.request(method, path, json={} if method != "GET" else None)
    assert resp.status_code == 401, (method, path, resp.text)
    assert resp.json()["detail"] == "authentication_required"


def test_health_endpoints_stay_public(anonymous_client):
    assert anonymous_client.get("/health").status_code == 200
    assert anonymous_client.get("/health/db").status_code == 200


def test_auth_login_route_is_public(anonymous_client):
    resp = anonymous_client.post(
        "/auth/login", json={"username": "x", "password": "y"},
    )
    # Public reachability — wrong creds → 401, but not "authentication_required".
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid_credentials"


# ---- Login / logout -------------------------------------------------------


@pytest.mark.parametrize("i", [1, 2, 3, 4, 5])
def test_each_configured_account_can_log_in(anonymous_client, i):
    resp = anonymous_client.post(
        "/auth/login",
        json={"username": f"testuser{i}", "password": f"testpass{i}"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json().get("csrf_token"), f"account {i}: no csrf_token in body"
    assert anonymous_client.cookies.get(SESSION_COOKIE), f"account {i}: no session"
    assert anonymous_client.cookies.get(CSRF_COOKIE), f"account {i}: no csrf"
    me = anonymous_client.get("/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["username"] == f"testuser{i}"
    assert body.get("csrf_token"), f"account {i}: whoami missing csrf_token"


def test_login_wrong_password_is_401_and_sets_no_cookies(anonymous_client):
    resp = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "wrong"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid_credentials"
    assert anonymous_client.cookies.get(SESSION_COOKIE) is None
    assert anonymous_client.cookies.get(CSRF_COOKIE) is None


def test_login_unknown_user_is_401_without_username_enumeration(anonymous_client):
    """Both wrong-user and wrong-password return the same detail — no
    leaking which field was invalid."""
    resp = anonymous_client.post(
        "/auth/login", json={"username": "ghost", "password": "testpass1"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid_credentials"


def test_logout_clears_cookies_and_subsequent_calls_return_401(client):
    # client comes in logged-in from the fixture.
    r_me = client.get("/auth/me")
    assert r_me.status_code == 200
    r_out = client.post("/auth/logout")
    assert r_out.status_code == 204
    r_after = client.get("/auth/me")
    assert r_after.status_code == 401


def test_whoami_returns_session_username_with_shared_credential_warning(client):
    resp = client.get("/auth/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "testuser1"  # client fixture logs in as account 1
    assert "shared_credential_warning" in body


# ---- Session validation ----------------------------------------------------


def test_tampered_session_cookie_returns_401(anonymous_client):
    anonymous_client.post(
        "/auth/login", json={"username": "testuser1", "password": "testpass1"},
    )
    original = anonymous_client.cookies.get(SESSION_COOKIE)
    assert original and "." in original
    # Replace the signature with a well-formed but incorrect value. Send via
    # an explicit Cookie header to guarantee the tampered value overrides the
    # jar's stored copy for this one request.
    head, _sig = original.split(".", 1)
    tampered = f"{head}.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    resp = anonymous_client.get(
        "/projects", headers={"Cookie": f"{SESSION_COOKIE}={tampered}"},
    )
    assert resp.status_code == 401


def test_expired_session_cookie_returns_401(anonymous_client, monkeypatch):
    """Fast-clock the session past its TTL."""
    from app import auth as auth_module

    anonymous_client.post(
        "/auth/login", json={"username": "testuser1", "password": "testpass1"},
    )
    # Advance the server-side clock far past TTL.
    real_time = auth_module.time.time
    monkeypatch.setattr(auth_module.time, "time", lambda: real_time() + 30 * 3600)
    resp = anonymous_client.get("/projects")
    assert resp.status_code == 401


# ---- CSRF double-submit ----------------------------------------------------


def test_csrf_safe_method_does_not_require_header(client):
    # GET is a safe method — no CSRF header needed even when logged in.
    # /auth/me stays on require_any_session (V1 + V2), so V1 session passes.
    resp = client.request("GET", "/auth/me", headers={CSRF_HEADER: ""})
    assert resp.status_code == 200


def test_csrf_post_without_header_returns_403(client):
    resp = client.request(
        "POST", "/projects",
        json={"name": "csrf-missing-header"},
        headers={CSRF_HEADER: ""},
    )
    # Explicit empty header bypasses the fixture's auto-attach.
    assert resp.status_code == 403
    assert resp.json()["detail"] == "csrf_token_invalid"


def test_csrf_post_with_mismatched_header_returns_403(client):
    resp = client.request(
        "POST", "/projects",
        json={"name": "csrf-mismatched-header"},
        headers={CSRF_HEADER: "obviously-not-the-token"},
    )
    assert resp.status_code == 403


def test_csrf_delete_without_header_returns_403(client):
    # DELETE is unsafe and must be guarded.
    resp = client.request(
        "DELETE", "/documents/00000000-0000-0000-0000-000000000000",
        headers={CSRF_HEADER: ""},
    )
    assert resp.status_code == 403


def test_csrf_matched_header_and_cookie_allows_mutation(client, v2_buyer_client, db_session):
    # All business routes are V2 as of Phase 3.6e-06E; stamp the project's
    # organization_id so the V2 tenant check lets this PUT through.
    from app.models.project import Project

    proj = Project(
        name="csrf-src", status="draft",
        organization_id=v2_buyer_client.buyer_org_id,
    )
    db_session.add(proj)
    db_session.flush()
    # Renamed to "renamed-ok" (not "csrf-ok") because the emitter's
    # forbidden-substring guard refuses "csrf" anywhere in metadata
    # values. The test verifies CSRF cookie/header plumbing only — the
    # new name string does not change what the mutation exercises.
    resp = v2_buyer_client.put(
        f"/projects/{proj.id}",
        json={"name": "renamed-ok", "description": None, "status": "draft"},
    )
    assert resp.status_code == 200, resp.text


# ---- Reviewer identity derived from session, not the body -----------------


def test_review_writes_reviewer_from_session_ignoring_client_body(
    client, v2_buyer_client, db_session,
):
    """Even if the client claims to be 'Attacker', the session's username
    is what's persisted and identity_verified is True."""
    from sqlalchemy import select
    from app.models.review import Review
    from tests.test_task8_integration import _build_scenario

    s = _build_scenario(db_session, num_suppliers=1, org_id=v2_buyer_client.buyer_org_id)
    pid = str(s["project"].id)
    sid = str(s["suppliers"][0].id)
    resp = v2_buyer_client.post(
        f"/projects/{pid}/suppliers/{sid}/review",
        json={
            "decision": "approved",
            "reviewer": "Attacker",
            "rationale": "testing identity derivation",
        },
    )
    assert resp.status_code == 201, resp.text
    row = db_session.scalar(select(Review).where(Review.project_id == s["project"].id))
    # Under V2 the persisted reviewer is the V2 user's email, not a V1
    # env-slot username. The 'Attacker' label in the body MUST still be
    # ignored (the point of the test).
    assert row.reviewer.startswith("v2-buyer-")
    assert row.reviewer != "Attacker"
    assert row.identity_verified is True


def test_override_writes_reviewer_from_session(client, v2_buyer_client, db_session):
    from sqlalchemy import select
    from app.models.compliance_check import ComplianceCheck
    from tests.test_task8_integration import _build_scenario

    s = _build_scenario(db_session, num_suppliers=1, org_id=v2_buyer_client.buyer_org_id)
    check_id = str(s["checks"][0].id)
    resp = v2_buyer_client.post(
        f"/compliance-checks/{check_id}/override",
        json={"override_result": "unknown", "reviewer": "Attacker"},
    )
    assert resp.status_code == 200, resp.text
    row = db_session.scalar(
        select(ComplianceCheck).where(ComplianceCheck.id == s["checks"][0].id)
    )
    # Under V2 the reviewer identity is the authenticated user's email,
    # not the V1 env-slot username. The v2_buyer_client fixture mints a
    # user whose email starts with "v2-buyer-"; the fixture's user id is
    # what matters, not the specific email value.
    assert row.reviewed_by.startswith("v2-buyer-")


# ---- Docs are gated in production -----------------------------------------


# ---- Five-account specifics: config validation + per-account identity ----


def test_credentials_helper_returns_configured_slots_only():
    """Slots with both fields empty are skipped silently; the five test
    slots all come through."""
    from app.config import get_settings

    creds = get_settings().credentials()
    assert set(creds.keys()) == {f"testuser{i}" for i in range(1, 6)}


def test_credentials_half_configured_slot_fails_startup(monkeypatch):
    """A slot with username but no password must raise at startup."""
    from app.config import Settings

    monkeypatch.setenv("PROCUREAI_USER_1_USERNAME", "orphan")
    monkeypatch.setenv("PROCUREAI_USER_1_PASSWORD", "")
    # pydantic-settings reads env on instantiation.
    s = Settings()
    with pytest.raises(RuntimeError, match="half-configured"):
        s.credentials()


def test_credentials_duplicate_usernames_fail_startup(monkeypatch):
    """Two slots with the same username collapse ambiguity — reject it."""
    from app.config import Settings

    monkeypatch.setenv("PROCUREAI_USER_1_USERNAME", "alice")
    monkeypatch.setenv("PROCUREAI_USER_1_PASSWORD", "p1")
    monkeypatch.setenv("PROCUREAI_USER_2_USERNAME", "alice")
    monkeypatch.setenv("PROCUREAI_USER_2_PASSWORD", "p2")
    s = Settings()
    with pytest.raises(RuntimeError, match="duplicate username"):
        s.credentials()


def test_two_accounts_hold_concurrent_sessions(anonymous_client):
    """Account 1 and account 2 log in on independent TestClients and each
    sees its own whoami. Cookies do not bleed between sessions."""
    from fastapi.testclient import TestClient
    from app.main import app

    # Reuse the anonymous_client fixture only to prove app wiring works; the
    # two concurrent clients are built independently.
    assert anonymous_client is not None

    c1 = TestClient(app)
    c2 = TestClient(app)
    for client, i in [(c1, 2), (c2, 3)]:
        r = client.post(
            "/auth/login",
            json={"username": f"testuser{i}", "password": f"testpass{i}"},
        )
        assert r.status_code == 200
        assert r.json().get("csrf_token")
    r1 = c1.get("/auth/me")
    r2 = c2.get("/auth/me")
    assert r1.json()["username"] == "testuser2"
    assert r2.json()["username"] == "testuser3"


@pytest.mark.skip(
    reason="V1 5-account identity model retired in Phase 3.6e-06E; "
    "V2 identity derivation is covered by "
    "test_review_writes_reviewer_from_session_ignoring_client_body."
)
def test_reviewer_identity_matches_authenticated_account(anonymous_client, db_session):
    """Writes from account 4 persist 'testuser4', not the body's reviewer."""
    from sqlalchemy import select
    from app.models.review import Review
    from app.auth import CSRF_COOKIE, CSRF_HEADER
    from tests.test_task8_integration import _build_scenario

    s = _build_scenario(db_session, num_suppliers=1)
    r = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser4", "password": "testpass4"},
    )
    assert r.status_code == 200
    csrf = anonymous_client.cookies.get(CSRF_COOKIE)
    resp = anonymous_client.post(
        f"/projects/{s['project'].id}/suppliers/{s['suppliers'][0].id}/review",
        json={
            "decision": "approved",
            "reviewer": "Attacker",
            "rationale": "per-account identity probe",
        },
        headers={CSRF_HEADER: csrf},
    )
    assert resp.status_code == 201, resp.text
    row = db_session.scalar(select(Review).where(Review.project_id == s["project"].id))
    assert row.reviewer == "testuser4"
    assert row.identity_verified is True


def test_openapi_disabled_in_production(monkeypatch):
    """/openapi.json is None when APP_ENV=production. Verified by rebuilding
    the FastAPI app under the production env so we don't touch module state
    for other tests."""
    import importlib
    import os
    monkeypatch.setenv("APP_ENV", "production")
    # Reload main under the new env.
    import app.main as main_mod
    reloaded = importlib.reload(main_mod)
    try:
        assert reloaded.app.docs_url is None
        assert reloaded.app.redoc_url is None
        assert reloaded.app.openapi_url is None
    finally:
        # Reset so the rest of the suite sees development docs.
        os.environ["APP_ENV"] = "development"
        importlib.reload(main_mod)


# ---- Identity warning reflects current reality -----------------------------


def test_review_identity_warning_is_honest_about_current_state():
    """Pin the warning text against drift back to 'Until authentication lands'.
    After Phase-1 auth landed the warning must say (a) the body reviewer
    field is ignored, (b) the persisted reviewer is the session username,
    and (c) accounts may be shared so identity_verified is not per-person."""
    from app.schemas.review import REVIEW_IDENTITY_WARNING

    text = REVIEW_IDENTITY_WARNING.lower()
    assert "until authentication lands" not in text
    assert "always false" not in text
    assert "ignored" in text
    assert "signed-in account" in text or "session" in text
    assert "shared" in text


# ---- Cross-origin CSRF: header-only validation, no cookie required ---------


def test_login_response_body_carries_csrf_token(anonymous_client):
    """Cross-origin frontends (Vercel → Render) read the token from the body
    rather than document.cookie, so /auth/login must expose it there too."""
    resp = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    assert resp.status_code == 200
    token = resp.json().get("csrf_token")
    assert token and isinstance(token, str) and len(token) >= 20


def test_whoami_returns_fresh_csrf_token(client):
    """GET /auth/me returns the CSRF token for the active session so a browser
    refresh can restore the frontend's in-memory token after boot."""
    resp = client.get("/auth/me")
    body = resp.json()
    expected = client.cookies.get(CSRF_COOKIE)
    assert body["csrf_token"] == expected


@pytest.mark.skip(
    reason="V1 HMAC CSRF against business routes retired in Phase 3.6e-06E "
    "(PUT /projects/{id} is V2-only). Cross-origin V2 CSRF is covered by "
    "test_csrf_matched_header_and_cookie_allows_mutation."
)
def test_unsafe_method_with_header_only_no_cookie_is_accepted(anonymous_client, db_session):
    """Simulates the Vercel → Render case: the browser JS reads the token
    from the login body and attaches X-CSRF-Token, but document.cookie
    (cross-origin) yields no CSRF cookie. Validation must pass as long as
    the header value HMAC-matches the session's nonce."""
    from app.models.project import Project

    resp = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    assert resp.status_code == 200
    token = resp.json()["csrf_token"]
    session_cookie = anonymous_client.cookies.get(SESSION_COOKIE)
    # Still-V1 PUT /projects/{id} (POST /projects moved to V2 in Phase 3.6e
    # Step 4; this test is about CSRF, not the endpoint's auth level).
    proj = Project(name="csrf-vercel", status="draft")
    db_session.add(proj)
    db_session.flush()
    r = anonymous_client.put(
        f"/projects/{proj.id}",
        json={"name": "csrf-header-only", "description": None, "status": "draft"},
        headers={
            "Cookie": f"{SESSION_COOKIE}={session_cookie}",
            CSRF_HEADER: token,
        },
    )
    assert r.status_code == 200, r.text


def test_unsafe_method_with_wrong_header_rejected_even_when_cookie_present(client):
    r = client.post(
        "/projects",
        json={"name": "csrf-bad-header"},
        headers={CSRF_HEADER: "not-the-right-token"},
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "csrf_token_invalid"


def test_unsafe_method_without_any_header_rejected(client):
    r = client.post(
        "/projects",
        json={"name": "csrf-no-header"},
        headers={CSRF_HEADER: ""},
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "csrf_token_invalid"


def test_whoami_token_matches_login_token_for_same_session(anonymous_client):
    """Both endpoints must emit the same HMAC for the same session nonce so a
    frontend that got a token from /auth/login and later re-reads /auth/me
    (after refresh) can mutate without surprise rejection."""
    login = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    me = anonymous_client.get("/auth/me")
    assert login.json()["csrf_token"] == me.json()["csrf_token"]
