"""SQLAlchemy engine, session factory, and FastAPI dependency."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Lazily construct the SQLAlchemy engine from settings.

    Raised errors are surfaced only on first database use, so endpoints that don't
    touch the DB (e.g. ``/health``) keep working even if ``DATABASE_URL`` is unset.
    """
    url = get_settings().database_url
    if not url:
        raise RuntimeError(
            "DATABASE_URL is empty. Set it in backend/.env — see .env.example."
        )
    return create_engine(url, pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(
        bind=get_engine(), autoflush=False, autocommit=False, class_=Session
    )


def SessionLocal() -> Session:
    """Construct a new SQLAlchemy ``Session``. Caller is responsible for closing it."""
    return _session_factory()()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: yields a session and closes it after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
