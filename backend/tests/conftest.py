"""Shared test fixtures.

Each test runs inside a SAVEPOINT-based nested transaction so the real
``procureai`` database stays clean — every row the test writes rolls back
when the test ends. The document store is swapped for a temp-directory
instance so uploaded files never land in ``backend/storage/``.

The ``client`` fixture logs a shared test session in and auto-attaches the
CSRF header on every unsafe request, matching how the browser will behave
in production. Tests exercising the auth surface itself use the
``anonymous_client`` fixture instead.
"""

from __future__ import annotations

import os

# Auth env must be set BEFORE app.main imports (it captures get_settings()
# at module scope). These are test-only, never used for real credentials.
# Five independent accounts; existing tests use account 1.
for _i, _u, _p in [
    (1, "testuser1", "testpass1"),
    (2, "testuser2", "testpass2"),
    (3, "testuser3", "testpass3"),
    (4, "testuser4", "testpass4"),
    (5, "testuser5", "testpass5"),
]:
    os.environ.setdefault(f"PROCUREAI_USER_{_i}_USERNAME", _u)
    os.environ.setdefault(f"PROCUREAI_USER_{_i}_PASSWORD", _p)
os.environ.setdefault(
    "PROCUREAI_SESSION_SECRET",
    "test-session-secret-0123456789abcdef",
)
os.environ.setdefault("ALLOWED_ORIGINS", "http://testserver")

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.auth import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE
from app.db.session import get_db, get_engine
from app.main import app
from app.storage import DocumentStore, get_document_store


class _CsrfTestClient(TestClient):
    """TestClient that mirrors the browser's CSRF-header pattern on unsafe
    methods — reads procureai_csrf from the cookie jar, attaches
    X-CSRF-Token, lets explicit headers override."""

    def request(self, method, url, **kwargs):  # type: ignore[override]
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            csrf = self.cookies.get(CSRF_COOKIE)
            if csrf:
                headers = dict(kwargs.get("headers") or {})
                headers.setdefault(CSRF_HEADER, csrf)
                kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


@pytest.fixture(autouse=True)
def _route_agent_run_sessions_into_savepoint(request, monkeypatch):
    """Keep ``_record_evaluation_run``'s dedicated session inside the test's
    savepoint-wrapped connection so its writes rollback with the rest of
    the test. In production that function opens a fresh ``SessionLocal()``
    on its own connection — which, in tests, would open a second real DB
    connection that cannot see rows the test's outer transaction hasn't
    committed, causing FK violations on org/project. Durability / integration
    tests that deliberately want real cross-session behaviour opt out with the
    ``real_sessions`` marker (checked first, so a future fixture edit that
    transitively pulls ``db_session`` in cannot silently re-route them back
    into the shared savepoint connection).
    """
    if request.node.get_closest_marker("real_sessions"):
        return
    if "db_session" not in request.fixturenames:
        return
    from app.api import write_v2
    db_session = request.getfixturevalue("db_session")

    def _factory() -> Session:
        return Session(
            bind=db_session.connection(),
            join_transaction_mode="create_savepoint",
            autoflush=False,
        )

    monkeypatch.setattr(write_v2, "SessionLocal", _factory)


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()
    TestingSession = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
        join_transaction_mode="create_savepoint",
    )
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()


@pytest.fixture
def storage_root(tmp_path: Path) -> Path:
    return tmp_path / "storage"


@pytest.fixture
def anonymous_client(
    db_session: Session, storage_root: Path,
) -> Iterator[TestClient]:
    """TestClient without an active session — for auth-flow tests."""
    def _override_get_db() -> Iterator[Session]:
        yield db_session

    def _override_get_document_store() -> DocumentStore:
        return DocumentStore(root=storage_root)

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_document_store] = _override_get_document_store
    with _CsrfTestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def client(anonymous_client: TestClient) -> TestClient:
    """TestClient logged in as account 1 (testuser1); auto-attaches CSRF."""
    resp = anonymous_client.post(
        "/auth/login",
        json={"username": "testuser1", "password": "testpass1"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json().get("csrf_token"), "login body must carry csrf_token"
    assert anonymous_client.cookies.get("procureai_session")
    # CSRF cookie is still set for same-origin dev-client compatibility.
    assert anonymous_client.cookies.get(CSRF_COOKIE)
    return anonymous_client


# Argon2 is slow — hash once and reuse across every v2_buyer_client fixture
# call so an N-test run does not pay N× the KDF cost.
_V2_FIXTURE_PASSWORD_HASH: str | None = None


def _v2_fixture_password_hash() -> str:
    global _V2_FIXTURE_PASSWORD_HASH
    if _V2_FIXTURE_PASSWORD_HASH is None:
        from app.security.passwords import hash_password
        _V2_FIXTURE_PASSWORD_HASH = hash_password("unused-in-v2-fixture")
    return _V2_FIXTURE_PASSWORD_HASH


@pytest.fixture
def v2_buyer_client(
    anonymous_client: TestClient, db_session: Session,
) -> Iterator[TestClient]:
    """TestClient with a V2 buyer PO session (Phase 3.6e-06A).

    Seeds a fresh buyer organization, an active user and a buyer
    procurement_officer membership, then mints a V2 session cookie via
    the real ``_issue_session_v2`` helper. Use ONLY for the three
    V2-tenant-aware POST endpoints migrated in Phase 3.6e-05:
    ``POST /projects``, ``POST /documents``, ``POST /suppliers``. Keep
    using ``client`` (V1) for GET / PUT / DELETE on the still-legacy
    business routers.

    Shares the same ``app`` and the same ``get_db`` override as
    ``anonymous_client`` / ``client``, so a row written through this
    fixture is visible to the V1 client in the same test.
    """
    import os as _os
    import uuid as _uuid

    from app.auth import _issue_session_v2
    from app.models.organization import (
        Organization, OrganizationKind, OrganizationStatus,
    )
    from app.models.organization_membership import (
        MembershipRole, OrganizationMembership,
    )
    from app.models.user import User, UserStatus

    org = Organization(
        kind=OrganizationKind.BUYER.value,
        name=f"v2-buyer-{_uuid.uuid4()}",
        status=OrganizationStatus.ACTIVE.value,
    )
    db_session.add(org); db_session.flush()
    user = User(
        email=f"v2-buyer-{_uuid.uuid4()}@example.com",
        password_hash=_v2_fixture_password_hash(),
        status=UserStatus.ACTIVE.value,
    )
    db_session.add(user); db_session.flush()
    db_session.add(OrganizationMembership(
        user_id=user.id, organization_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
    ))
    db_session.flush()
    cookie, csrf, _iat = _issue_session_v2(
        _os.environ["PROCUREAI_SESSION_SECRET"],
        user_id=user.id,
        current_org_id=org.id,
        role=MembershipRole.PROCUREMENT_OFFICER.value,
        username="v2-buyer-po",
    )
    # Dedicated TestClient so its V2 cookies don't collide with the V1
    # cookies on `anonymous_client` / `client` in the same test.
    with _CsrfTestClient(app) as v2:
        v2.cookies.set(SESSION_COOKIE, cookie)
        v2.cookies.set(CSRF_COOKIE, csrf)
        # Phase 3.6e-06D: expose the fixture's tenant so ORM-level tests
        # can stamp organization_id on rows they insert directly, letting
        # V2-migrated GETs filter them in.
        v2.buyer_org_id = org.id  # type: ignore[attr-defined]
        v2.buyer_user_id = user.id  # type: ignore[attr-defined]
        yield v2
