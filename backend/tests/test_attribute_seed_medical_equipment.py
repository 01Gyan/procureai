"""Validation test for the Medical Equipment Procurement FY 2024-25
attribute-seed files.

Covers:
  * JSON shape matches what the seeder expects (``entries[*]`` with the
    required keys and value types).
  * Line-number set equals the project's BOQ-line set so the seeder does not
    reject the file for missing / duplicate / malformed entries.
  * The ``mandatory`` list on each BOQ entry references attributes that are
    actually declared in that entry's ``attributes`` block (otherwise the
    hard eligibility gate would reference a value that never existed).
  * ``datasheets.json`` entries carry a non-empty ``quotation_ref`` with the
    expected parser prefix (the seeder's prefix-match would silently drop
    empty or wrong refs).
  * Honesty guards specific to this project:
      - ``boq_attributes.json`` has NO buyer-required values (none were
        provided when these files were prepared; see README).
      - ``datasheets.json`` line 3 has an empty attributes block (the row
        was unpriced; nothing was supplier-stated).
      - Every datasheet entry uses the ``S1`` supplier label — the manually
        linked identifier in the project, not the letterhead name.

Does NOT:
  * Call ``seed_project_attributes`` against a DB — the shared test
    fixtures in ``test_attribute_seed.py`` currently fail with a
    ``Project.organization_id`` NOT NULL violation (pre-existing T31
    tenancy rot), so DB-seeding compatibility rides on that suite being
    fixed. Shape validation here is still a useful safety net: a seed file
    with a malformed envelope cannot reach the DB validator at all.
"""

from __future__ import annotations

import json
from pathlib import Path

SEED_DIR = (
    Path(__file__).resolve().parents[2]
    / "datasets" / "user" / "medical_equipment_fy2024_25" / "source"
)
BOQ_FILE = SEED_DIR / "boq_attributes.json"
DATASHEETS_FILE = SEED_DIR / "datasheets.json"

QUOTATION_REF_PREFIX = "TEST-QUO-2026-001"
EXPECTED_BOQ_LINE_SET = {1, 2, 3}
EXPECTED_SUPPLIER_LABEL = "S1"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---- JSON shape --------------------------------------------------------------


def test_boq_attributes_file_has_the_expected_envelope():
    data = _load(BOQ_FILE)
    assert "entries" in data and isinstance(data["entries"], list)
    line_nos = []
    for entry in data["entries"]:
        assert isinstance(entry["boq_line_no"], int)
        # An empty attributes block is the honest state when no buyer
        # requirement has been declared — the seeder accepts it and
        # SpecCheck surfaces a no_requirements_for_boq_line warning.
        assert isinstance(entry["attributes"], dict)
        assert isinstance(entry["mandatory"], list)
        for name in entry["mandatory"]:
            assert name in entry["attributes"], (
                f"BOQ line {entry['boq_line_no']}: mandatory attribute "
                f"{name!r} is not declared in 'attributes'"
            )
        line_nos.append(entry["boq_line_no"])
    # Unique line_nos — duplicates abort the seeder.
    assert len(line_nos) == len(set(line_nos))
    assert set(line_nos) == EXPECTED_BOQ_LINE_SET


def test_datasheets_file_has_the_expected_envelope():
    data = _load(DATASHEETS_FILE)
    assert "entries" in data and isinstance(data["entries"], list)
    for entry in data["entries"]:
        assert isinstance(entry["boq_line_no"], int)
        assert isinstance(entry["quote_line_no"], int)
        assert isinstance(entry["quotation_ref"], str) and entry["quotation_ref"].strip()
        assert isinstance(entry["attributes"], dict)


# ---- Cross-file + reference-integrity consistency ---------------------------


def test_every_boq_line_in_datasheets_is_declared_in_boq_attributes():
    boq_lines = {e["boq_line_no"] for e in _load(BOQ_FILE)["entries"]}
    for ds in _load(DATASHEETS_FILE)["entries"]:
        assert ds["boq_line_no"] in boq_lines, (
            f"datasheets.json line {ds['boq_line_no']} has no matching "
            f"boq_attributes.json entry — SpecCheck would have no "
            f"requirement to compare the quoted value against"
        )


def test_datasheet_entries_use_the_parser_quotation_ref_prefix():
    """Guard against a fat-finger that makes the datasheet entry a prefix of
    nothing the parser ever stored. The seeder matches on
    ``file_ref.startswith(row.quotation_ref)``, so a typo here silently
    produces zero quote-side writes."""
    for e in _load(DATASHEETS_FILE)["entries"]:
        assert e["quotation_ref"].startswith(QUOTATION_REF_PREFIX), e


def test_datasheet_entries_use_the_linked_supplier_identifier():
    """The quotation was manually linked to supplier S1 in the project.
    The 'supplier' field is a label (the seeder ignores it, keying on
    quotation_ref + quote_line_no), but keeping it in sync with the linked
    identifier avoids audit confusion later."""
    for e in _load(DATASHEETS_FILE)["entries"]:
        assert e["supplier"] == EXPECTED_SUPPLIER_LABEL, (
            f"datasheet entry for boq_line {e['boq_line_no']} carries "
            f"supplier={e['supplier']!r}; expected {EXPECTED_SUPPLIER_LABEL!r} "
            f"(the manual-link target in this project)"
        )


# ---- Honesty guards: no invented values -------------------------------------


def test_no_buyer_requirements_are_present_until_a_requisition_arrives():
    """Guard against someone re-introducing supplier-derived values into the
    buyer-requirements file. Until a buyer requisition document is supplied,
    every entry's attributes block MUST be empty — see README.
    """
    for e in _load(BOQ_FILE)["entries"]:
        assert e["attributes"] == {}, (
            f"BOQ line {e['boq_line_no']} has buyer-requirement values "
            f"{e['attributes']!r} but no buyer requisition document was "
            f"cited. Buyer-required values must never be inferred from "
            f"supplier quotations."
        )
        assert e["mandatory"] == []


def test_unpriced_line_has_no_supplier_attributes():
    """BOQ line 3 is intentionally unpriced on the quotation; no technical
    attribute was stated by the supplier for that row. Nothing must be
    filled in on its behalf — SpecCheck records missing evidence as
    ``unknown``, never silently as compliant.
    """
    line3 = next(
        e for e in _load(DATASHEETS_FILE)["entries"] if e["boq_line_no"] == 3
    )
    assert line3["attributes"] == {}, (
        f"line 3 datasheet entry has attributes {line3['attributes']!r} but "
        f"the row is unpriced with no stated specification"
    )


def test_datasheet_only_records_literally_stated_size_labels():
    """Lines 1 and 2 carry the row-description size the supplier used
    ('Large'/'Small'). No other attribute was stated by the supplier in
    the quotation, so no other attribute may appear here.
    """
    allowed_attr_names = {"size"}
    for e in _load(DATASHEETS_FILE)["entries"]:
        extras = set(e["attributes"].keys()) - allowed_attr_names
        assert not extras, (
            f"line {e['boq_line_no']} datasheet entry has unsupported "
            f"attributes {extras!r} — only values literally stated in the "
            f"supplier's quotation may be seeded"
        )
