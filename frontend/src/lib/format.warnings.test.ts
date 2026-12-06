import { describe, it, expect } from "vitest";

import {
  formatAnomalyWarnings,
  formatSpecCheckWarnings,
} from "./format";

// These helpers are the honesty layer between the backend and the UI: a run
// that writes zero rows / zero flags MUST explain why, in actionable terms.

describe("formatSpecCheckWarnings", () => {
  it("returns an empty string when there is nothing to say", () => {
    expect(formatSpecCheckWarnings([])).toBe("");
    expect(formatSpecCheckWarnings(null)).toBe("");
    expect(formatSpecCheckWarnings(undefined)).toBe("");
  });

  it("aggregates no_requirements_for_boq_line into one actionable sentence", () => {
    const out = formatSpecCheckWarnings([
      "no_requirements_for_boq_line:3",
      "no_requirements_for_boq_line:1",
      "no_requirements_for_boq_line:1", // duplicate collapses
    ]);
    expect(out).toMatch(/BOQ lines 1, 3 have no seeded requirements/);
    expect(out).toMatch(/attribute-seed files/);
  });

  it("uses singular wording for one unseeded BOQ line", () => {
    expect(formatSpecCheckWarnings(["no_requirements_for_boq_line:7"])).toMatch(
      /BOQ line 7 has no seeded requirements/,
    );
  });

  it("explains no_confirmed_matches and no_matches_in_project in plain words", () => {
    expect(formatSpecCheckWarnings(["no_confirmed_matches"])).toMatch(
      /confirm at least one suggested match first/,
    );
    expect(formatSpecCheckWarnings(["no_matches_in_project"])).toMatch(
      /no matches at all — run matching before SpecCheck/,
    );
  });

  it("passes unknown codes through verbatim so no signal is hidden", () => {
    expect(formatSpecCheckWarnings(["brand_new_warning_code"])).toContain(
      "brand_new_warning_code",
    );
  });
});

describe("formatAnomalyWarnings", () => {
  it("returns an empty string when there are no warnings", () => {
    expect(formatAnomalyWarnings([])).toBe("");
    expect(formatAnomalyWarnings(null)).toBe("");
  });

  it("names BOQ lines with insufficient peers and the required floor (one supplier case)", () => {
    const out = formatAnomalyWarnings(["insufficient_peers:boq_line_1:n=1"]);
    expect(out).toMatch(/insufficient peers for line 1 \(n=1\)/);
    expect(out).toMatch(/need ≥3 confirmed matches/);
  });

  it("groups mixed currency and mixed unit warnings by line", () => {
    const out = formatAnomalyWarnings([
      "mixed_currencies_in_group:boq_line_2",
      "mixed_currencies_in_group:boq_line_5",
      "mixed_units_in_group:boq_line_6",
    ]);
    expect(out).toMatch(/mixed currencies on BOQ lines 2, 5/);
    expect(out).toMatch(/mixed units on BOQ line 6/);
  });

  it("aggregates missing-price warnings into a single row-count", () => {
    const out = formatAnomalyWarnings([
      "missing_price:boq_line_1:quote_item=abc",
      "missing_price:boq_line_1:quote_item=def",
      "missing_price:boq_line_2:quote_item=ghi",
    ]);
    expect(out).toMatch(/3 quote items excluded \(no unit_price\)/);
  });

  it("summarises a dense mix of warnings in one readable line", () => {
    const out = formatAnomalyWarnings([
      "insufficient_peers:boq_line_1:n=1",
      "insufficient_peers:boq_line_2:n=2",
      "mixed_currencies_in_group:boq_line_3",
      "missing_price:boq_line_4:quote_item=x",
    ]);
    expect(out).toContain("insufficient peers for line 1 (n=1), line 2 (n=2)");
    expect(out).toContain("mixed currencies on BOQ line 3");
    expect(out).toContain("1 quote item excluded (no unit_price)");
  });

  it("explains no_confirmed_matches / no_usable_matches / no_matches_in_project in plain words", () => {
    expect(formatAnomalyWarnings(["no_confirmed_matches"])).toMatch(
      /confirm at least one suggested match first/,
    );
    expect(formatAnomalyWarnings(["no_usable_matches"])).toMatch(
      /every candidate was excluded by unit or quantity mismatch/,
    );
    expect(formatAnomalyWarnings(["no_matches_in_project"])).toMatch(
      /run matching before scanning/,
    );
  });

  it("passes unknown codes through verbatim", () => {
    expect(formatAnomalyWarnings(["totally_new_code:x"])).toContain(
      "totally_new_code:x",
    );
  });
});
