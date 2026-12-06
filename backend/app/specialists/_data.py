"""Tenant-scoped data loaders shared by the specialists.

Every loader filters by an ALREADY tenant-validated project id or by the
caller's organization id — never by anything a client sent unchecked.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.document import Document
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.models.supplier import Supplier


@dataclass(frozen=True)
class MatchedQuote:
    match: ItemMatch
    quote: QuoteItem
    supplier: Supplier | None


def boq_items(db: Session, project_id: UUID) -> list[BoqItem]:
    return list(db.scalars(
        select(BoqItem).where(BoqItem.project_id == project_id).order_by(BoqItem.line_no)
    ).all())


def boq_attributes(item: BoqItem) -> tuple[dict[str, Any], set[str]]:
    env = item.attributes or {}
    attrs = env.get("attributes") if isinstance(env, dict) else None
    mandatory = env.get("mandatory") if isinstance(env, dict) else None
    return (dict(attrs) if isinstance(attrs, dict) else {}), set(mandatory or [])


def quote_attributes(item: QuoteItem) -> dict[str, Any]:
    env = item.attributes or {}
    attrs = env.get("attributes") if isinstance(env, dict) else None
    return dict(attrs) if isinstance(attrs, dict) else {}


def category_of(item: BoqItem) -> str | None:
    attrs, _ = boq_attributes(item)
    cat = attrs.get("category")
    return str(cat).strip().lower() if cat else None


def matches_by_boq(db: Session, project_id: UUID) -> dict[UUID, list[MatchedQuote]]:
    """Non-rejected matches per BOQ item: confirmed first, then by similarity."""
    rows = db.execute(
        select(ItemMatch, QuoteItem, Supplier)
        .join(QuoteItem, QuoteItem.id == ItemMatch.quote_item_id)
        .outerjoin(Supplier, Supplier.id == QuoteItem.supplier_id)
        .where(
            ItemMatch.project_id == project_id,
            ItemMatch.status != MatchStatus.REJECTED.value,
        )
    ).all()
    out: dict[UUID, list[MatchedQuote]] = defaultdict(list)
    for m, q, s in rows:
        out[m.boq_item_id].append(MatchedQuote(m, q, s))
    for lst in out.values():
        lst.sort(key=lambda mq: (
            0 if mq.match.status == MatchStatus.CONFIRMED.value else 1,
            -float(mq.match.similarity_score),
        ))
    return dict(out)


def documents_by_id(db: Session, project_id: UUID) -> dict[UUID, Document]:
    return {d.id: d for d in db.scalars(select(Document).where(Document.project_id == project_id)).all()}


__all__ = [
    "MatchedQuote",
    "boq_attributes",
    "boq_items",
    "category_of",
    "documents_by_id",
    "matches_by_boq",
    "quote_attributes",
]
