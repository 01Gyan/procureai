"""Focused unit test for the SQLAlchemy connection-pool caps.

Asserts that the `db_pool_size`, `db_max_overflow` and `db_pool_timeout_seconds`
settings reach the engine's QueuePool. No real database connection is made —
``create_engine`` is lazy, so the engine is constructed but never connects.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.db import session as db_session_mod


@pytest.fixture
def _restore_engine_cache():
    # Ensure neither state before nor after this test leaks the fake-settings
    # engine into other tests (conftest.db_session calls get_engine()).
    db_session_mod.get_engine.cache_clear()
    yield
    db_session_mod.get_engine.cache_clear()


def test_db_pool_caps_reach_queue_pool(monkeypatch, _restore_engine_cache):
    fake = SimpleNamespace(
        database_url="postgresql+psycopg://u:p@localhost:5432/procureai_unused",
        db_pool_size=7,
        db_max_overflow=3,
        db_pool_timeout_seconds=42,
    )
    monkeypatch.setattr(db_session_mod, "get_settings", lambda: fake)

    engine = db_session_mod.get_engine()

    pool = engine.pool
    assert pool.size() == 7
    assert pool._max_overflow == 3
    assert pool._timeout == 42
    # pool_pre_ping remains on, unchanged from pre-Step-2 behaviour.
    assert getattr(pool, "_pre_ping", False) is True


def test_db_pool_defaults_match_assessment(_restore_engine_cache):
    # Separate guard: the real Settings() defaults must be the "zero-change"
    # 5 / 10 / 30 trio documented in the Step 2 assessment. Catches an
    # accidental raise in config.py.
    from app.config import Settings

    s = Settings()
    assert s.db_pool_size == 5
    assert s.db_max_overflow == 10
    assert s.db_pool_timeout_seconds == 30
