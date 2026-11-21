"""Shared test fixtures.

Each test runs inside a SAVEPOINT-based nested transaction so the real
``procureai`` database stays clean — every row the test writes rolls back
when the test ends. The document store is swapped for a temp-directory
instance so uploaded files never land in ``backend/storage/``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, get_engine
from app.main import app
from app.storage import DocumentStore, get_document_store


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
def client(db_session: Session, storage_root: Path) -> Iterator[TestClient]:
    def _override_get_db() -> Iterator[Session]:
        yield db_session

    def _override_get_document_store() -> DocumentStore:
        return DocumentStore(root=storage_root)

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_document_store] = _override_get_document_store
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
