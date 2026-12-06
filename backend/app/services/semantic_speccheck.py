"""T24 — semantic attribute comparison (pure).

Four-state outcome per (requirement, quoted value):

* ``COMPLIANT`` — equal, equal after a justified unit conversion or synonym,
  or satisfies an operator the REQUIREMENT itself states (≥, ≤, ±).
* ``DEVIATION`` — a definite mismatch.
* ``MISSING``   — the supplier gave no value. Missing is never compliant.
* ``UNCLEAR``   — cannot be decided safely (unit on one side only,
  incompatible units, partial text overlap, malformed requirement).

Design rules:

1. No invented tolerance. A numeric range is applied ONLY when the
   requirement text carries an operator ("≥ 25 kA", "min 4 mm²",
   "400 V ±10 %"). Bare "400 V" vs "415 V" is a DEVIATION.
2. Unit conversion only within one dimension and only for unambiguous
   symbols. ``mW`` vs ``MW`` is resolved case-sensitively.
3. Synonyms are a short table; every entry names its justification.
4. The existing ``SEMANTIC_RULES`` (IP rating, trip type, finish) keep
   their behaviour — this module delegates to ``compare_attribute``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.services.speccheck_rules import SEMANTIC_RULES, compare_attribute

COMPLIANT, DEVIATION, MISSING, UNCLEAR = "COMPLIANT", "DEVIATION", "MISSING", "UNCLEAR"
STATUSES = (COMPLIANT, DEVIATION, MISSING, UNCLEAR)

# ---- Units --------------------------------------------------------------------
# symbol → (dimension, factor to the dimension's base unit). Case-sensitive keys
# are tried first; the lower-case table only holds case-unambiguous symbols.
_UNITS_EXACT: dict[str, tuple[str, float]] = {
    "MW": ("power", 1e6), "mW": ("power", 1e-3),
    "MVA": ("apparent_power", 1e6),
    "MΩ": ("resistance", 1e6), "mΩ": ("resistance", 1e-3),
    "Mohm": ("resistance", 1e6), "mohm": ("resistance", 1e-3),
}
_UNITS_LOWER: dict[str, tuple[str, float]] = {
    "v": ("voltage", 1), "kv": ("voltage", 1e3), "mv": ("voltage", 1e-3),
    "a": ("current", 1), "ka": ("current", 1e3), "ma": ("current", 1e-3),
    "w": ("power", 1), "kw": ("power", 1e3),
    "va": ("apparent_power", 1), "kva": ("apparent_power", 1e3),
    "hz": ("frequency", 1), "khz": ("frequency", 1e3),
    "mm": ("length", 1e-3), "cm": ("length", 1e-2), "m": ("length", 1), "km": ("length", 1e3),
    "mm2": ("area", 1), "mm²": ("area", 1), "sqmm": ("area", 1), "sq mm": ("area", 1),
    "sq.mm": ("area", 1), "sq. mm": ("area", 1),
    "°c": ("temperature_c", 1), "degc": ("temperature_c", 1), "deg c": ("temperature_c", 1),
    "ω": ("resistance", 1), "ohm": ("resistance", 1), "ohms": ("resistance", 1),
    "kω": ("resistance", 1e3), "kohm": ("resistance", 1e3),
    "kg": ("mass", 1), "g": ("mass", 1e-3),
    "p": ("poles", 1), "pole": ("poles", 1), "poles": ("poles", 1),
    "c": ("cores", 1), "core": ("cores", 1), "cores": ("cores", 1),
    "%": ("percent", 1),
}

_OPS_PRE = [
    (re.compile(r"^(?:>=|≥|min(?:imum)?\.?|at least|not less than)\s*", re.I), "ge"),
    (re.compile(r"^(?:<=|≤|max(?:imum)?\.?|not more than|up to)\s*", re.I), "le"),
    (re.compile(r"^>\s*"), "gt"),
    (re.compile(r"^<\s*"), "lt"),
]
_OPS_POST = [
    (re.compile(r"\s*(?:min(?:imum)?\.?|or (?:more|above|higher))$", re.I), "ge"),
    (re.compile(r"\s*(?:max(?:imum)?\.?|or (?:less|below|lower))$", re.I), "le"),
]
_NUM_UNIT = re.compile(
    # Digits allowed after the first unit char: NFKC turns "mm²" into "mm2".
    r"^(?P<num>[-+]?\d+(?:[.,]\d+)?)\s*(?P<unit>[A-Za-zΩµ°²%][A-Za-z0-9Ωµ°²%.\s]*?)?"
    r"(?:\s*±\s*(?P<tol>\d+(?:\.\d+)?)\s*(?P<tolunit>%|[A-Za-zΩ°²]+)?)?$"
)


@dataclass(frozen=True)
class Quantity:
    value: float          # in the dimension's base unit
    raw_value: float
    unit: str | None      # as written (stripped)
    dimension: str | None
    op: str               # eq | ge | le | gt | lt | range
    low: float | None = None
    high: float | None = None


def _unit(symbol: str | None) -> tuple[str, float] | None:
    if not symbol:
        return None
    s = symbol.strip().rstrip(".")
    if s in _UNITS_EXACT:
        return _UNITS_EXACT[s]
    return _UNITS_LOWER.get(re.sub(r"\s+", " ", s.lower()))


def _to_float(num: str) -> float:
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+", num):
        return float(num.replace(",", ""))
    return float(num.replace(",", "."))


def parse_quantity(value: Any) -> Quantity | None:
    """Parse ``100``, ``"100 A"``, ``"≥ 25kA"``, ``"400V ±10%"``, ``"4 mm²"``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Quantity(float(value), float(value), None, None, "eq")
    if not isinstance(value, str):
        return None
    s = unicodedata.normalize("NFKC", value).strip()
    s = s.replace("mm^2", "mm²")
    op = "eq"
    for rx, name in _OPS_PRE:
        m = rx.match(s)
        if m:
            op, s = name, s[m.end():]
            break
    if op == "eq":
        for rx, name in _OPS_POST:
            m = rx.search(s)
            if m:
                op, s = name, s[: m.start()]
                break
    m = _NUM_UNIT.match(s.strip())
    if not m:
        return None
    raw = _to_float(m.group("num"))
    unit_txt = (m.group("unit") or "").strip() or None
    u = _unit(unit_txt)
    if unit_txt and u is None:
        return None  # unknown unit text — do not guess
    dim, factor = (u if u else (None, 1.0))
    base = raw * factor
    tol = m.group("tol")
    if tol is not None and op == "eq":
        t = float(tol)
        tu = m.group("tolunit")
        if tu == "%" or tu is None:
            delta = abs(base) * t / 100.0
        else:
            tu_u = _unit(tu)
            if tu_u is None or (dim is not None and tu_u[0] != dim):
                return None
            delta = t * tu_u[1]
        return Quantity(base, raw, unit_txt, dim, "range", base - delta, base + delta)
    return Quantity(base, raw, unit_txt, dim, op)


# ---- Synonyms -----------------------------------------------------------------
SYNONYMS: dict[str, dict[str, Any]] = {
    "copper": {"forms": ["cu", "copper"], "why": "IEC 60228 conductor material symbol Cu"},
    "aluminium": {"forms": ["al", "aluminium", "aluminum"], "why": "IEC 60228 conductor material symbol Al; US/UK spelling"},
    "xlpe": {"forms": ["xlpe", "cross linked polyethylene", "crosslinked polyethylene"],
             "why": "IEC 60502-1 abbreviation for cross-linked polyethylene insulation"},
    "pvc": {"forms": ["pvc", "polyvinyl chloride"], "why": "IEC 60502-1 abbreviation"},
    "frls": {"forms": ["frls", "fr ls", "flame retardant low smoke"], "why": "IS 7098 / IS 1554 sheath designation"},
    "swa": {"forms": ["swa", "steel wire armoured", "steel wire armored"], "why": "BS 5467 armour designation"},
    "sta": {"forms": ["sta", "steel tape armoured", "steel tape armored"], "why": "IS 1554 armour designation"},
    "galvanized": {"forms": ["galvanized", "galvanised"], "why": "US/UK spelling of the same process"},
    "three_phase": {"forms": ["3 phase", "3ph", "three phase"], "why": "Same supply configuration, different notation"},
    "true": {"forms": ["yes", "y", "true", "provided", "included"], "why": "Boolean affirmation"},
    "false": {"forms": ["no", "n", "false", "not provided", "not included"], "why": "Boolean negation"},
}
_FORM_TO_CANON = {f: canon for canon, d in SYNONYMS.items() for f in d["forms"]}


def normalize_text(value: Any) -> str:
    s = unicodedata.normalize("NFKC", str(value)).casefold()
    s = re.sub(r"[-_/,;]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().rstrip(".")


def canonical(value: Any) -> str:
    n = normalize_text(value)
    return _FORM_TO_CANON.get(n, n)


@dataclass(frozen=True)
class Finding:
    status: str
    reason: str
    rule: str | None
    explanation: str
    confidence: float
    review_required: bool


def _finding(status: str, reason: str, rule: str | None, expl: str, conf: float, mandatory: bool) -> Finding:
    review = (
        status == UNCLEAR
        or (mandatory and status in (DEVIATION, MISSING))
        or conf < 0.7
    )
    return Finding(status, reason, rule, expl, round(conf, 3), review)


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


# Requirements that do not name one specific value ("Any reputed make",
# "approved make", "X or equivalent"). Comparing them as text produced a false
# DEVIATION (benchmark gap: 'Any reputed' vs 'Volteq'). They need a human check
# against the buyer's approved-vendor list, so they are UNCLEAR — never a
# silent COMPLIANT and never a hard DEVIATION.
_OPEN_REQUIREMENT_RE = re.compile(
    r"^\s*(any|all)\s+(reputed|reputable|approved|standard|good|make|brand)\b"
    r"|\b(reputed|reputable)\s+(make|brand|manufacturer)s?\b"
    r"|\bapproved\s+(make|brand|vendor|manufacturer)s?\b"
    r"|\bas\s+(approved|per\s+approved|per\s+vendor\s+list)\b"
    r"|^\s*any\s*$",
    re.IGNORECASE,
)
_OR_EQUIVALENT_RE = re.compile(r"\s*(,|/)?\s*or\s+(approved\s+)?equivalent\s*$", re.IGNORECASE)


def _open_requirement(attribute: str, required: Any, quoted: Any, mandatory: bool) -> Finding | None:
    if not isinstance(required, str):
        return None
    if _OPEN_REQUIREMENT_RE.search(required):
        return _finding(UNCLEAR, "open_requirement", "open_requirement",
                        f"Requirement {required!r} names no specific value — confirm {quoted!r} is on the "
                        "approved-vendor list", 0.4, mandatory)
    base = _OR_EQUIVALENT_RE.sub("", required)
    if base != required and base.strip():
        if normalize_text(base) == normalize_text(quoted) or canonical(base) == canonical(quoted):
            return _finding(COMPLIANT, "equal", None, f"Quoted {quoted!r} is the named option in {required!r}",
                            0.9, mandatory)
        return _finding(UNCLEAR, "equivalence_claimed", "or_equivalent",
                        f"Requirement allows an equivalent to {base.strip()!r}; whether {quoted!r} is equivalent "
                        "needs engineering review", 0.4, mandatory)
    return None


def classify(attribute: str, required: Any, quoted: Any, *, mandatory: bool = False) -> Finding:
    if quoted is None or (isinstance(quoted, str) and not quoted.strip()):
        return _finding(MISSING, "missing_in_quote", None,
                        "Supplier did not state a value — treated as missing, never as compliant", 0.95, mandatory)
    if required is None or (isinstance(required, str) and not required.strip()):
        return _finding(UNCLEAR, "missing_requirement", None, "Requirement has no value", 0.3, mandatory)

    if attribute in SEMANTIC_RULES:
        result, reason, rule = compare_attribute(attribute, required, quoted)
        status = {"compliant": COMPLIANT, "non_compliant": DEVIATION, "unknown": UNCLEAR}[result]
        conf = {COMPLIANT: 0.95, DEVIATION: 0.9, UNCLEAR: 0.4}[status]
        return _finding(status, reason, rule, f"Standards rule '{rule}': {SEMANTIC_RULES[attribute]['justification']}",
                        conf, mandatory)

    if isinstance(required, (list, dict)) or isinstance(quoted, (list, dict)):
        same = required == quoted
        return _finding(COMPLIANT if same else DEVIATION, "equal" if same else "value_mismatch", None,
                        "Structured values compared exactly", 0.9, mandatory)

    rq, qq = parse_quantity(required), parse_quantity(quoted)
    if rq is not None and qq is not None:
        return _compare_quantities(rq, qq, required, quoted, mandatory)
    if (rq is None) != (qq is None) and (rq is not None and rq.dimension or qq is not None and qq.dimension):
        return _finding(UNCLEAR, "number_vs_text", None,
                        f"One side is a measured quantity and the other is text ({required!r} vs {quoted!r})",
                        0.4, mandatory)

    open_req = _open_requirement(attribute, required, quoted, mandatory)
    if open_req is not None:
        return open_req

    rc, qc = canonical(required), canonical(quoted)
    if normalize_text(required) == normalize_text(quoted):
        return _finding(COMPLIANT, "equal", None, "Values are identical (case / spacing ignored)", 0.95, mandatory)
    if rc == qc:
        why = SYNONYMS.get(rc, {}).get("why", "")
        return _finding(COMPLIANT, "synonym_equivalent", "synonym",
                        f"Equivalent terms: {required!r} ≡ {quoted!r} ({why})", 0.85, mandatory)
    rt, qt = set(rc.split()), set(qc.split())
    if rt and rt <= qt:
        return _finding(UNCLEAR, "partial_text_match", None,
                        f"Quoted text {quoted!r} contains the requirement {required!r} plus other terms — confirm",
                        0.5, mandatory)
    return _finding(DEVIATION, "value_mismatch", None,
                    f"Quoted {quoted!r} does not match required {required!r}", 0.75, mandatory)


def _compare_quantities(rq: Quantity, qq: Quantity, required: Any, quoted: Any, mandatory: bool) -> Finding:
    if rq.dimension and qq.dimension and rq.dimension != qq.dimension:
        return _finding(UNCLEAR, "unit_incompatible", None,
                        f"Units measure different things ({rq.unit} vs {qq.unit})", 0.4, mandatory)
    one_sided = bool(rq.dimension) != bool(qq.dimension)
    converted = bool(rq.unit and qq.unit and rq.unit.lower() != qq.unit.lower())
    rule = "unit_conversion" if converted else ("operator" if rq.op != "eq" else None)
    a, b = qq.value, rq.value
    if one_sided:
        return _finding(UNCLEAR, "unit_missing_one_side", None,
                        f"Unit stated on one side only ({required!r} vs {quoted!r}); cannot compare safely",
                        0.4, mandatory)
    if rq.op == "eq":
        if _close(a, b):
            return _finding(COMPLIANT, "unit_converted_equal" if converted else "equal", rule,
                            f"{quoted!r} equals required {required!r}", 0.9 if converted else 0.95, mandatory)
        return _finding(DEVIATION, "value_mismatch", rule,
                        f"{quoted!r} differs from required {required!r}; the requirement states no tolerance",
                        0.9, mandatory)
    checks = {
        "ge": (a >= b or _close(a, b), "meets_minimum", "below_minimum", "at least"),
        "le": (a <= b or _close(a, b), "within_maximum", "above_maximum", "at most"),
        "gt": (a > b and not _close(a, b), "exceeds_minimum", "not_above_minimum", "more than"),
        "lt": (a < b and not _close(a, b), "below_maximum", "not_below_maximum", "less than"),
    }
    if rq.op == "range":
        ok = rq.low is not None and rq.high is not None and rq.low - 1e-12 <= a <= rq.high + 1e-12
        return _finding(COMPLIANT if ok else DEVIATION, "within_stated_tolerance" if ok else "outside_stated_tolerance",
                        "requirement_tolerance",
                        f"Requirement {required!r} states its own tolerance; quoted {quoted!r} is "
                        f"{'inside' if ok else 'outside'} it", 0.9, mandatory)
    ok, good, bad, words = checks[rq.op]
    return _finding(COMPLIANT if ok else DEVIATION, good if ok else bad, rule or "operator",
                    f"Requirement is {words} {required!r}; quoted {quoted!r}", 0.9, mandatory)


__all__ = [
    "COMPLIANT",
    "DEVIATION",
    "Finding",
    "MISSING",
    "Quantity",
    "STATUSES",
    "SYNONYMS",
    "UNCLEAR",
    "canonical",
    "classify",
    "normalize_text",
    "parse_quantity",
]
