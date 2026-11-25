"""SpecCheck tests — confirmed-only authoritative; suggested-only provisional;
missing quote value → unknown; mandatory flag preserved; idempotent; rollback."""

from __future__ import annotations

import uuid
from pathlib import Path

from sqlalchemy import select

from app.models.boq_item import BoqItem
from app.models.compliance_check import ComplianceCheck
from app.models.item_match import ItemMatch, MatchStatus
from app.models.quote_item import QuoteItem
from app.services.attribute_seed import (
    seed_boq_attributes_from_file,
    seed_quote_attributes_from_file,
)
from app.services.speccheck_rules import (
    SEMANTIC_RULES,
    _values_equal_exact,
    compare_attribute,
)

DATASET_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "synthetic" / "electrical-v1" / "source"
)
PDF_DIR = DATASET_DIR / "pdf"


# ---- Setup helpers -----------------------------------------------------------


def _create_project(client, name: str) -> dict:
    r = client.post("/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _upload_extract_parse(client, project_id: str, filename: str, doc_type: str) -> None:
    pdf_bytes = (PDF_DIR / filename).read_bytes()
    up = client.post(
        "/documents",
        data={"project_id": project_id, "type": doc_type},
        files={"file": (filename, pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    ex = client.post(f"/documents/{doc_id}/extract")
    assert ex.status_code == 200 and ex.json()["parse_status"] == "parsed"
    pi = client.post(f"/documents/{doc_id}/parse-items")
    assert pi.status_code == 200, pi.text


def _prepare(client, db_session, name: str, quotations: list[str]) -> dict:
    proj = _create_project(client, name)
    _upload_extract_parse(client, proj["id"], "boq.pdf", "boq")
    for q in quotations:
        _upload_extract_parse(client, proj["id"], q, "quotation")
    # Matcher produces suggested matches to work from.
    sug = client.post(
        f"/projects/{proj['id']}/matches/suggest", json={"top_k": 3},
    )
    assert sug.status_code == 200, sug.text
    # Seed structured attributes.
    seed_boq_attributes_from_file(
        db_session, uuid.UUID(proj["id"]), DATASET_DIR / "boq_attributes.json",
    )
    seed_quote_attributes_from_file(
        db_session, uuid.UUID(proj["id"]), DATASET_DIR / "datasheets.json",
    )
    db_session.flush()
    return proj


def _confirm_best_match_for_boq(
    client, db_session, project_id: str, boq_code: str, supplier_name_fragment: str,
) -> str:
    """Confirm the highest-scoring suggested match for a BOQ item whose quote's
    description mentions ``supplier_name_fragment``-equivalent content."""
    boq = db_session.scalar(
        select(BoqItem)
        .where(BoqItem.project_id == uuid.UUID(project_id))
        .where(BoqItem.item_code == boq_code)
    )
    assert boq is not None, f"BOQ {boq_code} not found"
    candidates = db_session.scalars(
        select(ItemMatch)
        .where(ItemMatch.boq_item_id == boq.id)
        .order_by(ItemMatch.similarity_score.desc())
    ).all()
    # Pick the first candidate whose quote line_no equals the BOQ line (our
    # synthetic suppliers follow line parity).
    chosen = None
    for m in candidates:
        q = db_session.get(QuoteItem, m.quote_item_id)
        if q and q.line_no == boq.line_no and supplier_name_fragment in (q.quotation_ref or ""):
            chosen = m
            break
    assert chosen is not None, (
        f"no suggested match for BOQ {boq_code} with quotation_ref ~ {supplier_name_fragment}"
    )
    r = client.post(f"/matches/{chosen.id}/confirm", json={"reviewer": "Gyan"})
    assert r.status_code == 200
    return str(chosen.id)


def _confirm_all_line_parity_matches(
    client, db_session, project_id: str,
) -> list[str]:
    """Confirm the line_no-equal match for every BOQ line that has one."""
    boqs = db_session.scalars(
        select(BoqItem).where(BoqItem.project_id == uuid.UUID(project_id))
    ).all()
    confirmed_ids: list[str] = []
    for boq in boqs:
        matches = db_session.scalars(
            select(ItemMatch).where(ItemMatch.boq_item_id == boq.id)
        ).all()
        for m in matches:
            q = db_session.get(QuoteItem, m.quote_item_id)
            if q and q.line_no == boq.line_no:
                r = client.post(f"/matches/{m.id}/confirm", json={"reviewer": "Gyan"})
                assert r.status_code == 200
                confirmed_ids.append(str(m.id))
    return confirmed_ids


# ---- Pure-function tests on comparator ---------------------------------------


def test_exact_equality_default():
    assert compare_attribute("poles", 4, 4) == ("compliant", "equal", None)
    assert compare_attribute("poles", 4, 3) == ("non_compliant", "value_mismatch", None)


def test_ip_rating_semantic_rule():
    assert compare_attribute("ip_rating", "IP65", "IP66")[0] == "compliant"
    assert compare_attribute("ip_rating", "IP65", "IP66")[2] == "ip_rating"
    assert compare_attribute("ip_rating", "IP65", "IP54") == (
        "non_compliant", "ip_below_required", "ip_rating",
    )
    assert compare_attribute("ip_rating", "IP65", "IPxx")[:2] == (
        "non_compliant", "malformed_quoted_ip",
    )


def test_missing_quoted_value_is_unknown_never_compliant():
    assert compare_attribute("anything", "X", None) == (
        "unknown", "missing_in_quote", None,
    )


def test_tolerance_map_has_no_unvalidated_numeric_tolerances():
    # Numeric tolerances (±%, ±abs) need a validated justification before
    # they land here. Non-numeric classifier rules (IP ladder, specificity
    # ladders that only widen 'non_compliant' → 'unknown') are allowed.
    allowed_types = {"ip_atleast", "specificity_ladder"}
    for name, rule in SEMANTIC_RULES.items():
        assert rule["type"] in allowed_types, (
            f"SEMANTIC_RULES[{name!r}] has unvetted type {rule['type']!r}"
        )
    # The IP ladder must still be registered.
    assert SEMANTIC_RULES["ip_rating"]["type"] == "ip_atleast"


def test_values_equal_tolerant_only_between_numeric_types():
    assert _values_equal_exact(100, 100.0)
    assert _values_equal_exact(1.1, 1.1)
    # String-vs-number falls through to a trimmed-string compare on purpose:
    # a free-text "100" from a parser still represents the value 100.
    assert _values_equal_exact("100", 100)
    assert not _values_equal_exact("100.0", 100.5)
    assert not _values_equal_exact(100, 105)
    assert _values_equal_exact(["a", "b"], ["a", "b"])
    assert not _values_equal_exact(["a", "b"], ["b", "a"])


# ---- Route-level tests -------------------------------------------------------


def test_speccheck_confirmed_match_writes_authoritative_rows(client, db_session):
    proj = _prepare(client, db_session, "SpecCheck confirmed", ["quotation_volteq.pdf"])
    _confirm_best_match_for_boq(
        client, db_session, proj["id"], "BOQ-001", "VOLTEQ",
    )

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "confirmed"
    assert body["rows_created"] >= 5  # BOQ-001 has 5 required attrs
    assert body["counts_by_result"]["compliant"] >= 5
    assert body["counts_by_result"]["non_compliant"] == 0
    assert "Similarity" not in body["disclaimer"]  # SpecCheck disclaimer, not matcher

    rows = db_session.scalars(
        select(ComplianceCheck).where(
            ComplianceCheck.project_id == uuid.UUID(proj["id"])
        )
    ).all()
    assert all(row.provisional is False for row in rows)
    # Evidence refs on both sides.
    assert all(row.required_source_ref is not None for row in rows)
    assert all(row.quoted_source_ref is not None for row in rows)
    # Mandatory flag mirrors the BOQ JSON.
    poles_row = next(r for r in rows if r.attribute == "poles")
    assert poles_row.mandatory is True


def test_speccheck_non_compliance_on_wrong_poles(client, db_session):
    """Volteq L2 quotes 3-pole MCCB where BOQ-002 requires 4-pole."""
    proj = _prepare(client, db_session, "SpecCheck poles", ["quotation_volteq.pdf"])
    _confirm_best_match_for_boq(
        client, db_session, proj["id"], "BOQ-002", "VOLTEQ",
    )

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200
    assert r.json()["counts_by_result"]["non_compliant"] >= 1

    poles_row = db_session.scalar(
        select(ComplianceCheck).where(
            (ComplianceCheck.project_id == uuid.UUID(proj["id"]))
            & (ComplianceCheck.attribute == "poles")
        )
    )
    assert poles_row.result == "non_compliant"
    assert poles_row.reason == "value_mismatch"
    assert poles_row.mandatory is True


def test_speccheck_missing_quoted_attribute_is_unknown(client, db_session):
    """Meridian L2 omits trip_type — must come back as unknown, not non_compliant."""
    proj = _prepare(client, db_session, "SpecCheck unknown", ["quotation_meridian.pdf"])
    _confirm_best_match_for_boq(
        client, db_session, proj["id"], "BOQ-002", "MPS",
    )

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200

    trip = db_session.scalar(
        select(ComplianceCheck).where(
            (ComplianceCheck.project_id == uuid.UUID(proj["id"]))
            & (ComplianceCheck.attribute == "trip_type")
        )
    )
    assert trip is not None
    assert trip.result == "unknown"
    assert trip.reason == "missing_in_quote"


def test_speccheck_ip_rating_non_compliance(client, db_session):
    """Meridian L15 offers IP54 where BOQ-015 requires IP65."""
    proj = _prepare(client, db_session, "SpecCheck IP", ["quotation_meridian.pdf"])
    _confirm_best_match_for_boq(
        client, db_session, proj["id"], "BOQ-015", "MPS",
    )

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200

    ip_row = db_session.scalar(
        select(ComplianceCheck).where(
            (ComplianceCheck.project_id == uuid.UUID(proj["id"]))
            & (ComplianceCheck.attribute == "ip_rating")
        )
    )
    assert ip_row.result == "non_compliant"
    assert ip_row.reason == "ip_below_required"
    assert ip_row.rule_applied == "ip_rating"


def test_speccheck_mode_confirmed_ignores_suggested(client, db_session):
    proj = _prepare(client, db_session, "SpecCheck mode confirmed", ["quotation_volteq.pdf"])
    # No confirms at all → confirmed mode writes nothing and warns.

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows_created"] == 0
    assert "no_confirmed_matches" in body["warnings"]


def test_speccheck_mode_all_includes_suggested_as_provisional(client, db_session):
    proj = _prepare(client, db_session, "SpecCheck mode all", ["quotation_volteq.pdf"])

    r = client.post(
        f"/projects/{proj['id']}/speccheck/run", json={"mode": "all"},
    )
    assert r.status_code == 200
    assert r.json()["rows_created"] > 0

    rows = db_session.scalars(
        select(ComplianceCheck).where(
            ComplianceCheck.project_id == uuid.UUID(proj["id"])
        )
    ).all()
    assert all(row.provisional is True for row in rows)


def test_speccheck_idempotent_on_repeat(client, db_session):
    proj = _prepare(client, db_session, "SpecCheck idempotent", ["quotation_volteq.pdf"])
    _confirm_best_match_for_boq(client, db_session, proj["id"], "BOQ-001", "VOLTEQ")

    first = client.post(f"/projects/{proj['id']}/speccheck/run").json()
    second = client.post(f"/projects/{proj['id']}/speccheck/run").json()
    assert second["rows_created"] == 0
    assert second["rows_updated"] == first["rows_created"]

    rows = db_session.scalars(
        select(ComplianceCheck).where(
            ComplianceCheck.project_id == uuid.UUID(proj["id"])
        )
    ).all()
    assert len(rows) == first["rows_created"]


def test_speccheck_rolls_back_on_mid_run_failure(
    client, db_session, monkeypatch,
):
    proj = _prepare(client, db_session, "SpecCheck rollback", ["quotation_volteq.pdf"])
    _confirm_best_match_for_boq(client, db_session, proj["id"], "BOQ-001", "VOLTEQ")

    import app.services.speccheck as mod
    call_count = {"n": 0}
    real = mod.compare_attribute

    def flaky(name, required, quoted):
        call_count["n"] += 1
        if call_count["n"] > 2:
            raise RuntimeError("simulated persistence failure")
        return real(name, required, quoted)

    monkeypatch.setattr(mod, "compare_attribute", flaky)

    r = client.post(f"/projects/{proj['id']}/speccheck/run")
    assert r.status_code == 500
    assert r.json()["detail"] == "speccheck_failed"
    assert call_count["n"] > 2

    db_session.expire_all()
    leftover = db_session.scalars(
        select(ComplianceCheck).where(
            ComplianceCheck.project_id == uuid.UUID(proj["id"])
        )
    ).all()
    assert leftover == []


def test_list_compliance_checks(client, db_session):
    proj = _prepare(client, db_session, "SpecCheck list", ["quotation_volteq.pdf"])
    _confirm_best_match_for_boq(client, db_session, proj["id"], "BOQ-001", "VOLTEQ")
    client.post(f"/projects/{proj['id']}/speccheck/run")

    r = client.get(f"/projects/{proj['id']}/compliance-checks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["checks"]) >= 1
    assert "compliant" in body["disclaimer"]
    for check in body["checks"]:
        assert check["result"] in {"compliant", "non_compliant", "unknown"}
