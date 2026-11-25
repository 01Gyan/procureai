"""Attribute comparison rules for SpecCheck.

**Exact comparison is the default.** Only attributes listed in
``SEMANTIC_RULES`` get a special comparator, and each entry MUST carry a
human-readable ``justification`` tied to a standard or technical reference.

Numeric tolerances (e.g. ±5 % on voltage) are DELIBERATELY ABSENT. A later
task validates each candidate tolerance against the actual procurement
requirement, records the justification, and adds a targeted test before
flipping the comparator. Until then, exact comparison applies — mismatches
are flagged honestly.
"""

from __future__ import annotations

import re
from typing import Any


# Each entry: a short code (used in compliance_check.rule_applied) → spec.
# NOTE: review every justification at code-review time. A rule without a
# defensible standard reference should not land here.
SEMANTIC_RULES: dict[str, dict[str, Any]] = {
    "ip_rating": {
        "type": "ip_atleast",
        "justification": (
            "IEC 60529 ingress-protection codes: a higher two-digit IP rating "
            "certifies protection against everything a lower rating protects "
            "against (first digit = solids, second = water). An IP66 enclosure "
            "therefore satisfies an IP65 requirement."
        ),
    },
    "trip_type": {
        "type": "specificity_ladder",
        "strict": ["electronic_lsig", "electronic+lsig", "lsig"],
        "base": ["electronic"],
        "justification": (
            "An 'electronic_LSIG' MCCB trip unit is a strict superset of a "
            "plain 'electronic' unit (adds Long-time, Short-time, Instantaneous "
            "and Ground-fault protection). A quote that only names 'electronic' "
            "does NOT confirm LSIG — the honest three-state result is "
            "'unknown', never 'non_compliant'."
        ),
    },
    "finish": {
        "type": "specificity_ladder",
        "strict": [
            "hot_dip_gi", "hot_dip_galvanized", "hot_dip_galvanised",
            "hot-dip galvanised", "hot-dip galvanized", "hdg",
        ],
        "base": ["gi", "galvanized", "galvanised", "galv"],
        "justification": (
            "Hot-dip galvanisation (ISO 1461) is a specific process with a "
            "minimum zinc coating thickness and adhesion requirement. A quote "
            "that says only 'GI' / 'galvanised' is not proof of hot-dip; the "
            "honest three-state result is 'unknown', never 'non_compliant'."
        ),
    },
    # Numeric tolerances live here only after validation. Empty on purpose.
}


_IP_RE = re.compile(r"^\s*IP\s*(\d)(\d)\s*$", re.I)


def _parse_ip(value: Any) -> tuple[int, int] | None:
    if value is None:
        return None
    m = _IP_RE.match(str(value))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def _norm_specificity(value: Any) -> str:
    """Normalise a specificity-ladder token: lowercase, strip whitespace,
    collapse '-' and spaces to '_' so "hot-dip GI" and "hot_dip_gi" compare
    equal. Unrelated attributes are not affected — they don't hit this path.
    """
    s = str(value).strip().lower() if value is not None else ""
    return s.replace("-", "_").replace(" ", "_")


def _values_equal_exact(required: Any, quoted: Any) -> bool:
    """Exact equality, tolerant only of trivial int/float difference and
    whitespace-only differences on strings. Lists and dicts compare in order.
    """
    if required is None and quoted is None:
        return True
    if required is None or quoted is None:
        return False
    if type(required) is type(quoted):
        return required == quoted
    # Numeric: int(100) should equal float(100.0) — no "tolerance", just type coercion.
    if isinstance(required, (int, float)) and isinstance(quoted, (int, float)):
        return float(required) == float(quoted)
    # Everything else: fall back to string comparison (whitespace-stripped).
    return str(required).strip() == str(quoted).strip()


def compare_attribute(
    name: str, required: Any, quoted: Any,
) -> tuple[str, str, str | None]:
    """Return ``(result, reason, rule_applied)``.

    ``result`` ∈ {'compliant', 'non_compliant', 'unknown'}.
    ``reason`` is a short machine-readable code.
    ``rule_applied`` is the SEMANTIC_RULES entry name, or ``None`` for exact.
    """
    if quoted is None:
        return "unknown", "missing_in_quote", None

    rule = SEMANTIC_RULES.get(name)
    if rule is None:
        return (
            ("compliant", "equal", None)
            if _values_equal_exact(required, quoted)
            else ("non_compliant", "value_mismatch", None)
        )

    rtype = rule["type"]
    if rtype == "ip_atleast":
        req = _parse_ip(required)
        quo = _parse_ip(quoted)
        if req is None:
            # Required value is malformed; treat as unknown rather than fail silently.
            return "unknown", "malformed_required_ip", "ip_rating"
        if quo is None:
            return "non_compliant", "malformed_quoted_ip", "ip_rating"
        if quo[0] >= req[0] and quo[1] >= req[1]:
            return "compliant", "ip_covers_required", "ip_rating"
        return "non_compliant", "ip_below_required", "ip_rating"

    if rtype == "specificity_ladder":
        strict = {_norm_specificity(s) for s in rule["strict"]}
        base = {_norm_specificity(s) for s in rule["base"]}
        req_norm = _norm_specificity(required)
        quo_norm = _norm_specificity(quoted)
        if req_norm in strict:
            if quo_norm in strict:
                return "compliant", "ladder_strict_match", name
            if quo_norm in base:
                # Quote confirms the base but not the strict qualifier — the
                # honest three-state answer. Never silently 'non_compliant'.
                return "unknown", "ladder_base_only", name
            return "non_compliant", "ladder_outside_both", name
        if req_norm in base:
            if quo_norm in base or quo_norm in strict:
                return "compliant", "ladder_base_match", name
            return "non_compliant", "ladder_outside_both", name
        # Required is outside the ladder this rule knows about (e.g. a
        # trip_type requirement of 'thermal-magnetic', which this rule says
        # nothing about). Fall back to the exact-match default so other
        # attribute values keep their original behaviour.
        return (
            ("compliant", "equal", None)
            if _values_equal_exact(required, quoted)
            else ("non_compliant", "value_mismatch", None)
        )

    # Unknown rule type — be loud rather than silently approve.
    return "non_compliant", f"unknown_rule_type:{rtype}", name
