"""Declarative base for every ORM model.

Models live under ``app.models``; importing ``app.models`` registers them with
``Base.metadata`` so Alembic autogenerate can see them.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
