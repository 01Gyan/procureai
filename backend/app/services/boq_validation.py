"""B04 — automated BOQ validation over already-parsed BOQ lines (pure, no DB).

The parser (``services/parsing.py``) already records row-local warnings on
``BoqItem.warnings`` (``missing_description``, ``non_numeric_quantity:…``,
``missing_unit`` …). This module adds the checks the parser cannot do from a
single row — cross-line duplicates and conflicts, mandatory-attribute and
specification completeness — and applies an explicit, evidence-based
confidence / auto-accept policy so only clean lines proceed automatically and
everything uncertain is routed to buyer review.

Design rules (match the project's honesty contract):
* Never invent a value and never silently resolve a conflict — both sides of a
  conflict are reported and the line is routed to review.
* Missing information is a finding, never a pass.
* ``confidence`` is a descriptive, rule-derived label from concrete evidence
  (source reference present, fields present, findings), NOT a fabricated
  accuracy number and NOT an arbitrary threshold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

BLOCKING = "blocking"
WARNING = "warning"

# Statuses / confidence are rule-derived, not numeric guesses.
STATUS_OK = "ok"
STATUS_REVIEW = "review"
CONF_HIGH = "high"
CONF_MEDIUM = "medium"
CONF_LOW = "low"

# Values that look filled in but state nothing concrete.
_PLACEHOLDERS = {
    "tbd", "tba", "n/a", "na", "none", "nil", "?", "-", "--", "xxx",
    "as required", "as per spec", "as specified", "as above", "do", "ditto",
}

DISCLAIMER = (
    "Automated extraction checks only. Clean lines (no findings, with source "
    "evidence) are auto-accepted; every line with a finding is routed to buyer "
    "review. The system never invents a value, never resolves a conflict, and "
    "never treats missing information as a pass."
)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str  # BLOCKING | WARNING
    message: str
    field: str | None = None
    detail: Any = None  # e.g. conflicting lines / values, never a guessed fix


@dataclass(frozen=True)
class BoqLineFacts:
    """ORM-independent view of one parsed BOQ line."""

    boq_item_id: str
    line_no: int
    item_code: str | None
    description: str | None
    quantity: Decimal | None
    unit: str | None
    source_ref: dict[str, Any] | None
    warnings: list[str]
    attributes: dict[str, Any] | None  # {"attributes": {...}, "mandatory": [...]}


@dataclass(frozen=True)
class ItemValidation:
    boq_item_id: str
    line_no: int
    item_code: str | None
    description: str | None
    status: str
    confidence: str
    auto_accept: bool
    has_source_evidence: bool
    source_page: int | None
    source_line: int | None
    findings: list[Finding]


@dataclass(frozen=True)
class BoqValidationReport:
    project_id: str
    total_items: int
    auto_accepted: int
    needs_review: int
    items: list[ItemValidation]
    project_findings: list[Finding]
    disclaimer: str = DISCLAIMER


def _norm(s: str | None) -> str:
    return " ".join((s or "").strip().lower().split())


def _is_placeholder(value: Any) -> bool:
    return _norm(str(value)) in _PLACEHOLDERS if value is not None else False


def _attr_envelope(attrs: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(attrs, dict):
        return {}, []
    values = attrs.get("attributes") if isinstance(attrs.get("attributes"), dict) else {}
    mandatory = attrs.get("mandatory") if isinstance(attrs.get("mandatory"), list) else []
    return values, [str(m) for m in mandatory]


# Parser warning codes → (our code, severity, field). Surfaced so the buyer sees
# the parser's own findings alongside the cross-line ones, uniformly classified.
_PARSER_WARNING_MAP = {
    "missing_description": ("missing_description", BLOCKING, "description"),
    "missing_quantity": ("missing_quantity", BLOCKING, "quantity"),
    "missing_unit": ("missing_unit", WARNING, "unit"),
}


def _row_findings(line: BoqLineFacts) -> list[Finding]:
    out: list[Finding] = []
    seen: set[str] = set()

    for w in line.warnings or []:
        base = w.split(":", 1)[0]
        if base in _PARSER_WARNING_MAP:
            code, sev, fld = _PARSER_WARNING_MAP[base]
            if code not in seen:
                out.append(Finding(code, sev, f"Parser flagged {base.replace('_', ' ')}.", fld))
                seen.add(code)
        elif base == "non_numeric_quantity":
            raw = w.split(":", 1)[1] if ":" in w else None
            out.append(Finding("malformed_quantity", BLOCKING,
                               "Quantity is not a number — cannot be used downstream.",
                               "quantity", detail=raw))
        elif base == "non_standard_unit":
            raw = w.split(":", 1)[1] if ":" in w else None
            out.append(Finding("non_standard_unit", WARNING,
                               "Unit is not a recognised unit — confirm it.", "unit", detail=raw))
        else:
            out.append(Finding(base, WARNING, f"Parser flagged '{w}'.", None, detail=w))

    # Independent mandatory-field checks (robust even if the parser did not flag).
    if not _norm(line.description) and "missing_description" not in seen:
        out.append(Finding("missing_description", BLOCKING, "No item description.", "description"))
    if line.quantity is None and "missing_quantity" not in seen \
            and not any(f.code == "malformed_quantity" for f in out):
        out.append(Finding("missing_quantity", BLOCKING, "No quantity.", "quantity"))
    if not _norm(line.unit) and "missing_unit" not in seen:
        out.append(Finding("missing_unit", WARNING, "No unit of measure.", "unit"))

    # Mandatory technical attributes + ambiguous specifications.
    values, mandatory = _attr_envelope(line.attributes)
    for name in mandatory:
        v = values.get(name)
        if v is None or _norm(str(v)) == "":
            out.append(Finding("incomplete_requirement", BLOCKING,
                               f"Mandatory requirement '{name}' has no value.", "attributes", detail=name))
        elif _is_placeholder(v):
            out.append(Finding("ambiguous_specification", WARNING,
                               f"Mandatory requirement '{name}' is a placeholder ({v!r}).",
                               "attributes", detail=name))
    for name, v in values.items():
        if name not in mandatory and _is_placeholder(v):
            out.append(Finding("ambiguous_specification", WARNING,
                               f"Specification '{name}' is a placeholder ({v!r}).", "attributes", detail=name))

    if not line.source_ref:
        out.append(Finding("no_source_evidence", WARNING,
                           "No source page/line recorded for this item.", "source_ref"))
    return out


def _cross_line_findings(lines: list[BoqLineFacts]) -> dict[str, list[Finding]]:
    """Duplicates and conflicts across lines, keyed by boq_item_id. Conflicts are
    never resolved — both lines are flagged so a human decides."""
    by_item: dict[str, list[Finding]] = {}
    groups: dict[str, list[BoqLineFacts]] = {}
    for ln in lines:
        key = _norm(ln.item_code) or _norm(ln.description)
        if key:
            groups.setdefault(key, []).append(ln)

    for members in groups.values():
        if len(members) < 2:
            continue
        line_nos = sorted(m.line_no for m in members)
        quantities = {m.quantity for m in members if m.quantity is not None}
        units = {_norm(m.unit) for m in members if _norm(m.unit)}
        for m in members:
            others = [n for n in line_nos if n != m.line_no]
            fs = [Finding("duplicate_item", WARNING,
                          f"Same item appears on line(s) {others}.", "item_code", detail=others)]
            if len(quantities) > 1:
                fs.append(Finding("conflicting_quantity", BLOCKING,
                                  "Duplicated item has conflicting quantities across lines — not resolved.",
                                  "quantity", detail=sorted(str(q) for q in quantities)))
            if len(units) > 1:
                fs.append(Finding("conflicting_unit", BLOCKING,
                                  "Duplicated item has conflicting units across lines — not resolved.",
                                  "unit", detail=sorted(units)))
            by_item.setdefault(m.boq_item_id, []).extend(fs)
    return by_item


def _confidence(findings: list[Finding], has_evidence: bool) -> str:
    if any(f.severity == BLOCKING for f in findings):
        return CONF_LOW
    if findings or not has_evidence:
        return CONF_MEDIUM
    return CONF_HIGH


def validate_boq(project_id: str, lines: list[BoqLineFacts]) -> BoqValidationReport:
    cross = _cross_line_findings(lines)
    items: list[ItemValidation] = []
    auto = 0
    for ln in lines:
        findings = _row_findings(ln) + cross.get(ln.boq_item_id, [])
        has_ev = bool(ln.source_ref)
        auto_accept = len(findings) == 0  # explicit rule: clean + evidence only
        if auto_accept:
            auto += 1
        ref = ln.source_ref or {}
        items.append(ItemValidation(
            boq_item_id=ln.boq_item_id, line_no=ln.line_no, item_code=ln.item_code,
            description=ln.description,
            status=STATUS_OK if auto_accept else STATUS_REVIEW,
            confidence=_confidence(findings, has_ev), auto_accept=auto_accept,
            has_source_evidence=has_ev,
            source_page=ref.get("page_no") if isinstance(ref, dict) else None,
            source_line=ref.get("line_no") if isinstance(ref, dict) else None,
            findings=findings,
        ))

    project_findings: list[Finding] = []
    if not lines:
        project_findings.append(Finding("no_boq_lines", WARNING,
                                        "No BOQ lines have been parsed for this project yet.", None))
    return BoqValidationReport(
        project_id=project_id, total_items=len(lines), auto_accepted=auto,
        needs_review=len(lines) - auto, items=items, project_findings=project_findings,
    )
