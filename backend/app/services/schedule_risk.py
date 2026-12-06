"""T23 — explainable schedule / delivery-risk rules (pure).

Severity is decided by explicit, ordered rules — no learned weights:

=========  ==============================================================
high       committed date after the milestone, expected arrival after the
           milestone, or the milestone date has already passed
medium     expected arrival on time but the pessimistic (p90) arrival is late
unknown    neither a lead-time estimate nor a supplier commitment exists
low        on time but slack below ``LOW_SLACK_DAYS``, or the supplier's
           commitment is earlier than its historical minimum
ok         on time with comfortable slack
=========  ==============================================================

``unknown`` ranks above ``low``: an unquantified risk cannot be dismissed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

LOW_SLACK_DAYS = 14

SEV_OK, SEV_LOW, SEV_UNKNOWN, SEV_MEDIUM, SEV_HIGH = "ok", "low", "unknown", "medium", "high"
SEVERITY_RANK = {SEV_OK: 0, SEV_LOW: 1, SEV_UNKNOWN: 2, SEV_MEDIUM: 3, SEV_HIGH: 4}

MITIGATIONS: dict[str, list[str]] = {
    "milestone_date_passed": [
        "Re-baseline the milestone with the project team",
        "Confirm whether the item is already on site",
    ],
    "commitment_after_due": [
        "Send the supplier a delivery-action request for a revised commitment",
        "Evaluate an alternative supplier (Alternative Finder)",
    ],
    "expected_after_due": [
        "Release the purchase order immediately or expedite",
        "Negotiate partial early delivery for the milestone quantity",
        "Evaluate an alternative supplier (Alternative Finder)",
    ],
    "p90_after_due": [
        "Request a written delivery commitment with penalties",
        "Monitor weekly and add schedule buffer",
    ],
    "low_slack": ["Track the order weekly; place it without delay"],
    "commitment_optimistic_vs_history": [
        "Verify the commitment against the supplier's recorded delivery history",
    ],
    "no_lead_time_estimate": [
        "Request a lead time from the supplier",
        "Record past deliveries so lead time can be estimated",
    ],
}


@dataclass(frozen=True)
class ItemRisk:
    severity: str
    slack_days: int | None
    basis_date: date | None
    causes: list[str] = field(default_factory=list)
    mitigations: list[str] = field(default_factory=list)
    explanation: list[str] = field(default_factory=list)


def worst(severities: list[str]) -> str:
    return max(severities, key=lambda s: SEVERITY_RANK[s]) if severities else SEV_OK


def assess_item(
    *,
    due: date,
    as_of: date,
    earliest: date | None,
    expected: date | None,
    latest: date | None,
    committed: date | None,
) -> ItemRisk:
    causes: list[str] = []
    expl: list[str] = []
    sev = SEV_OK

    if due < as_of:
        causes.append("milestone_date_passed")
        expl.append(f"Milestone date {due} is before the as-of date {as_of}")
        sev = SEV_HIGH

    basis = committed or expected
    if basis is None:
        causes.append("no_lead_time_estimate")
        expl.append("No lead-time estimate and no supplier commitment")
        sev = worst([sev, SEV_UNKNOWN])
        return ItemRisk(sev, None, None, causes, _mitigations(causes), expl)

    if committed is not None and committed > due:
        causes.append("commitment_after_due")
        expl.append(f"Supplier committed {committed}, {(committed - due).days} d after the milestone")
        sev = SEV_HIGH
    if expected is not None and expected > due:
        causes.append("expected_after_due")
        expl.append(f"Expected arrival {expected} is {(expected - due).days} d after the milestone")
        sev = SEV_HIGH
    elif latest is not None and latest > due:
        causes.append("p90_after_due")
        expl.append(f"Pessimistic arrival {latest} is after the milestone")
        sev = worst([sev, SEV_MEDIUM])

    slack = (due - basis).days
    if sev == SEV_OK and slack < LOW_SLACK_DAYS:
        causes.append("low_slack")
        expl.append(f"Only {slack} d of slack before the milestone")
        sev = SEV_LOW
    if committed is not None and earliest is not None and committed < earliest:
        causes.append("commitment_optimistic_vs_history")
        expl.append(f"Commitment {committed} is earlier than the historical earliest {earliest}")
        sev = worst([sev, SEV_LOW])
    if not causes:
        expl.append(f"{slack} d of slack before the milestone")
    return ItemRisk(sev, slack, basis, causes, _mitigations(causes), expl)


def _mitigations(causes: list[str]) -> list[str]:
    out: list[str] = []
    for c in causes:
        for m in MITIGATIONS.get(c, []):
            if m not in out:
                out.append(m)
    return out


__all__ = [
    "ItemRisk",
    "LOW_SLACK_DAYS",
    "MITIGATIONS",
    "SEVERITY_RANK",
    "SEV_HIGH",
    "SEV_LOW",
    "SEV_MEDIUM",
    "SEV_OK",
    "SEV_UNKNOWN",
    "assess_item",
    "worst",
]
