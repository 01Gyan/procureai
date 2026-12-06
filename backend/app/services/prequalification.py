"""T22 — supplier pre-qualification rules (pure).

Per required credential category, the best (latest-expiring) record decides:

======================  ======================================================
INSUFFICIENT_EVIDENCE   no record in the category
FAIL                    every record has expired
FLAG                    expires within ``EXPIRY_WARNING_DAYS``, no expiry date,
                        or missing issuer / reference number (the buyer cannot
                        verify the claim with the issuer)
PASS                    current, dated, issuer and reference stated — still a
                        self-declared claim; the buyer verifies before award
======================  ======================================================

Overall: FAIL > INSUFFICIENT_EVIDENCE > FLAG > PASS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

PASS, FLAG, FAIL, INSUFFICIENT = "PASS", "FLAG", "FAIL", "INSUFFICIENT_EVIDENCE"
EXPIRY_WARNING_DAYS = 30
DEFAULT_REQUIRED = ("license", "certification", "insurance")
_RANK = {PASS: 0, FLAG: 1, INSUFFICIENT: 2, FAIL: 3}


@dataclass(frozen=True)
class CredentialFacts:
    id: UUID
    title: str
    issuer: str | None
    reference_no: str | None
    valid_until: date | None
    source_url: str | None


@dataclass(frozen=True)
class CategoryResult:
    category: str
    status: str
    credential_id: UUID | None
    reasons: list[str] = field(default_factory=list)


def assess_category(category: str, creds: list[CredentialFacts], as_of: date) -> CategoryResult:
    if not creds:
        return CategoryResult(category, INSUFFICIENT, None, [f"No {category} record provided"])
    # Best record: undated last among current ones, expired ones last of all.
    def key(c: CredentialFacts) -> tuple[int, date]:
        if c.valid_until is None:
            return (1, date.min)
        return (2 if c.valid_until >= as_of else 0, c.valid_until)
    best = max(creds, key=key)
    reasons: list[str] = []
    if best.valid_until is not None and best.valid_until < as_of:
        return CategoryResult(category, FAIL, best.id, [f"'{best.title}' expired on {best.valid_until}"])
    if best.valid_until is None:
        reasons.append(f"'{best.title}' states no expiry date")
    elif (best.valid_until - as_of).days <= EXPIRY_WARNING_DAYS:
        reasons.append(f"'{best.title}' expires on {best.valid_until}")
    if not (best.issuer and best.reference_no):
        reasons.append(f"'{best.title}' lacks issuer or reference number — cannot be verified")
    status = FLAG if reasons else PASS
    if status == PASS:
        reasons.append(f"'{best.title}' current until {best.valid_until} (self-declared; verify with issuer)")
    return CategoryResult(category, status, best.id, reasons)


def overall(results: list[CategoryResult]) -> str:
    return max((r.status for r in results), key=_RANK.__getitem__) if results else INSUFFICIENT


__all__ = [
    "CategoryResult",
    "CredentialFacts",
    "DEFAULT_REQUIRED",
    "EXPIRY_WARNING_DAYS",
    "FAIL",
    "FLAG",
    "INSUFFICIENT",
    "PASS",
    "assess_category",
    "overall",
]
