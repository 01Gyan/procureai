"""SpecCheck — compare quoted attributes against BOQ requirements.

Stages inserts/updates on the caller's session; does not commit. The API
endpoint wraps the call in a single transaction so a mid-run failure leaves
the DB untouched.

Confirmed matches produce authoritative rows (``provisional=False``).
Suggested matches produce rows only when ``mode='all'``, and every such row
is marked ``provisional=True``. Rejected matches never produce rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.services.speccheck_rules import compare_attribute


@dataclass
class SpecCheckOutcome:
    rows_created: int
    rows_updated: int
    rows_preserved_reviewed: int
    counts_by_result: dict[str, int]
    warnings: list[str]


def _boq_envelope(item: BoqItem) -> tuple[dict[str, Any], set[str]]:
    env = item.attributes or {}
    return env.get("attributes") or {}, set(env.get("mandatory") or [])


def _quote_attrs(item: QuoteItem) -> dict[str, Any]:
    env = item.attributes or {}
    return env.get("attributes") or {}


def _value_to_text(value: Any) -> str:
    """Compact text form for required_value / quoted_value persistence."""
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        import json
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def run_speccheck(
    db: Session, project_id: UUID, *, mode: str = "confirmed",
) -> SpecCheckOutcome:
    if mode not in {"confirmed", "all"}:
        raise ValueError(f"mode must be 'confirmed' or 'all', got {mode!r}")

    # Pull all matches once, filter in Python — n is small per project.
    matches = list(db.scalars(
        select(ItemMatch).where(ItemMatch.project_id == project_id)
    ).all())

    if mode == "confirmed":
        selected = [m for m in matches if m.status == MatchStatus.CONFIRMED.value]
    else:
        selected = [
            m for m in matches
            if m.status in (MatchStatus.CONFIRMED.value, MatchStatus.SUGGESTED.value)
        ]

    warnings: list[str] = []
    if not matches:
        warnings.append("no_matches_in_project")
        return SpecCheckOutcome(0, 0, 0, _empty_counts(), warnings)
    if not selected:
        warnings.append(
            "no_confirmed_matches" if mode == "confirmed" else "no_selected_matches"
        )
        return SpecCheckOutcome(0, 0, 0, _empty_counts(), warnings)

    # Preload existing checks for the project in one go so we don't issue a
    # SELECT per (match, attribute) pair.
    existing_rows = db.scalars(
        select(ComplianceCheck).where(ComplianceCheck.project_id == project_id)
    ).all()
    existing_by_key: dict[tuple[UUID, str], ComplianceCheck] = {
        (r.item_match_id, r.attribute): r for r in existing_rows
    }

    created = updated = preserved = 0
    counts = _empty_counts()

    for m in selected:
        boq = db.get(BoqItem, m.boq_item_id)
        quote = db.get(QuoteItem, m.quote_item_id)
        if boq is None or quote is None:
            # Foreign keys enforce this at the DB level; skip defensively.
            continue

        required_attrs, mandatory_set = _boq_envelope(boq)
        if not required_attrs:
            warnings.append(f"no_requirements_for_boq_line:{boq.line_no}")
            continue

        quoted_attrs = _quote_attrs(quote)
        provisional = (m.status == MatchStatus.SUGGESTED.value)
        req_source_ref = _ref_with_dataset(
            boq.source_ref, dataset="boq_attributes.json", boq_line_no=boq.line_no,
        )
        quo_source_ref = _ref_with_dataset(
            quote.source_ref, dataset="datasheets.json",
            boq_line_no=boq.line_no, quote_line_no=quote.line_no,
            quotation_ref=quote.quotation_ref,
        )

        for attr_name, required_value in required_attrs.items():
            quoted_value = quoted_attrs.get(attr_name)
            result, reason, rule = compare_attribute(
                attr_name, required_value, quoted_value,
            )

            key = (m.id, attr_name)
            existing = existing_by_key.get(key)
            if existing is None:
                db.add(ComplianceCheck(
                    project_id=project_id,
                    boq_item_id=boq.id,
                    quote_item_id=quote.id,
                    item_match_id=m.id,
                    attribute=attr_name,
                    required_value=_value_to_text(required_value),
                    quoted_value=(
                        None if quoted_value is None else _value_to_text(quoted_value)
                    ),
                    result=result,
                    reason=reason,
                    mandatory=(attr_name in mandatory_set),
                    provisional=provisional,
                    rule_applied=rule,
                    required_source_ref=req_source_ref,
                    quoted_source_ref=quo_source_ref,
                ))
                created += 1
                counts[result] += 1
            elif existing.override_result is not None:
                # An active reviewer override wins: preserve the row untouched
                # (keeps both override and audit trail). A cleared override
                # (override_result IS NULL) deliberately re-enters the else
                # branch below so the automated columns refresh — otherwise
                # ``result`` would stay frozen at its last run forever.
                preserved += 1
                counts[existing.result] += 1
            else:
                existing.required_value = _value_to_text(required_value)
                existing.quoted_value = (
                    None if quoted_value is None else _value_to_text(quoted_value)
                )
                existing.result = result
                existing.reason = reason
                existing.mandatory = attr_name in mandatory_set
                existing.provisional = provisional
                existing.rule_applied = rule
                existing.required_source_ref = req_source_ref
                existing.quoted_source_ref = quo_source_ref
                updated += 1
                counts[result] += 1

    return SpecCheckOutcome(
        rows_created=created,
        rows_updated=updated,
        rows_preserved_reviewed=preserved,
        counts_by_result=counts,
        warnings=warnings,
    )


def _empty_counts() -> dict[str, int]:
    return {"compliant": 0, "non_compliant": 0, "unknown": 0}


def _ref_with_dataset(
    base_ref: dict[str, Any] | None, **extras: Any,
) -> dict[str, Any]:
    """Merge the existing parser source_ref with a dataset anchor."""
    out: dict[str, Any] = dict(base_ref) if base_ref else {}
    for k, v in extras.items():
        if v is not None:
            out[k] = v
    return out
