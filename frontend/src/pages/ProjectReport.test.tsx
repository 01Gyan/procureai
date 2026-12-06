import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import ProjectReport from "./ProjectReport";
import * as api from "@/lib/api";
import type { ProcurementReport } from "@/lib/api";

// A minimal but type-valid report: one eligible/ranked supplier, one
// ineligible supplier (mandatory failure), one unknown compliance check,
// and the schedule section unavailable — the honesty cases that must render.
const REPORT: ProcurementReport = {
  meta: { project_id: "p1", project_name: "Substation 7", generated_at: "2026-12-05T10:00:00Z", source_version: "abc123", disclaimer: "Decision-support, not an award." },
  overview: { status: "in_review", boq_item_count: 2, supplier_count: 2, document_count: 3, match_count: 2, compliance_check_count: 3, open_anomaly_count: 1, review_count: 0 },
  requirements: [],
  suppliers: [],
  matches: { project_id: "p1", matches: [], disclaimer: "" },
  bidlevel: { project_id: "p1", suppliers: [], lines: [], warnings: ["Cross-currency comparison withheld."], disclaimer: "" },
  compliance: { project_id: "p1", disclaimer: "", checks: [
    { id: "c1", project_id: "p1", boq_item_id: "b1", quote_item_id: "q1", item_match_id: "m1", attribute: "voltage", required_value: "415V", quoted_value: null, result: "unknown", override_result: null, override_reason: null, effective_result: "unknown", reason: "missing", mandatory: true, provisional: false, rule_applied: null, required_source_ref: null, quoted_source_ref: null, reviewed_by: null, reviewed_at: null, notes: null, created_at: "2026-12-05T10:00:00Z", updated_at: "2026-12-05T10:00:00Z" },
  ] },
  schedule: { available: false, reason: "pending_migration_20261207_0013", detail: "Delivery and schedule data live in migration 0013 tables, which are not applied." },
  risk: { project_id: "p1", suppliers: [], project_warnings: [], disclaimer: "" },
  anomalies: { project_id: "p1", flags: [], disclaimer: "" },
  scores: { project_id: "p1", cost_basis: "landed_cost", cost_basis_detail: null, suppliers: [], weights: { cost: "0.4", compliance: "0.3" }, disclaimer: "" },
  ranking: [
    { supplier_id: "s1", supplier_name: "Alpha Cables", eligibility_status: "eligible", scoreable: true, weighted_score: "0.82", rank: 1, not_ranked_reason: null },
    { supplier_id: "s2", supplier_name: "Beta Switchgear", eligibility_status: "ineligible", scoreable: false, weighted_score: null, rank: null, not_ranked_reason: "supplier_ineligible" },
  ],
  reviews: { project_id: "p1", reviews: [], identity_warning: "identity warning text" },
  unresolved: { non_compliant_checks: 0, unknown_checks: 1, open_anomaly_flags: 1, suppliers_pending_eligibility: 0, suppliers_with_uncomputable_score: 0, suppliers_without_human_review: 1 },
  final_summary: { cost_basis: "landed_cost", suppliers_total: 2, suppliers_eligible: 1, suppliers_scoreable: 1, suppliers_ranked: 1, top_ranked_supplier_id: "s1", top_ranked_supplier_name: "Alpha Cables", human_approvals_recorded: 0, note: "DecisionTrace is decision-support, not an award." },
};

const mount = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={["/projects/p1/report"]}>
      <Routes><Route path="/projects/:id/report" element={<ProjectReport />} /></Routes>
    </MemoryRouter>
  </QueryClientProvider>,
);

describe("<ProjectReport />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders the ranking with the ineligible supplier unranked and reasoned", async () => {
    vi.spyOn(api, "getProjectReport").mockResolvedValue(REPORT);
    mount();
    // Ranked eligible supplier renders; ineligible shows the reason, no rank.
    expect((await screen.findAllByText("Alpha Cables")).length).toBeGreaterThan(0);
    expect(screen.getByText("Supplier ineligible")).toBeInTheDocument();
    expect(screen.getByText("Highest decision-support rank").parentElement).toHaveTextContent("Alpha Cables");
  });

  it("shows unknown as an unresolved item, never as a pass, and schedule as unavailable", async () => {
    vi.spyOn(api, "getProjectReport").mockResolvedValue(REPORT);
    mount();
    expect(await screen.findByText(/Insufficient information — not a pass/)).toBeInTheDocument();
    expect(screen.getByText(/migration 0013 tables, which are not applied/)).toBeInTheDocument();
    // No human review recorded → explicit note, not a silent approval.
    expect(screen.getByText(/No human review decision has been recorded/)).toBeInTheDocument();
  });

  it("reports an honest error when the report cannot be generated", async () => {
    vi.spyOn(api, "getProjectReport").mockRejectedValue(new Error("boom"));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent(/Could not generate the report/);
  });
});
