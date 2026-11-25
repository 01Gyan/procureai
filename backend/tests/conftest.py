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

from app.auth import CSRF_COOKIE, CSRF_HEADER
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
