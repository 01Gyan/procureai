import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import ProjectDetail from "./ProjectDetail";

// The "Evaluated" workflow stage must be driven by persisted AgentRun execution
// status (SpecCheck + Price Anomaly both COMPLETED), NOT by how many compliance
// rows or price flags were produced. A completed zero-finding run still counts;
// a failed or still-running agent does not; and evaluations completing must not
// auto-complete the separate Decision stage.

const PROJECT_ID = "p-evaluated-stage";

type Check = { status: string; finished_at: string | null; error_code: string | null } | null;
type EvalStatus = { speccheck: Check; price_anomaly: Check };

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const PROJECT = {
  id: PROJECT_ID, name: "Evaluated-stage project", description: null,
  status: "draft", created_at: "2026-12-06T00:00:00Z", updated_at: "2026-12-06T00:00:00Z",
};
// One BOQ document (no quotation documents → "Suppliers linked" has nothing
// unlinked), one parsed BOQ line, one parsed quote line. Matches are left empty
// so the only variable that moves the done-count is the Evaluated stage.
const BOQ_DOC = {
  id: "d-boq", project_id: PROJECT_ID, type: "boq", filename: "boq.pdf",
  parse_status: "parsed", created_at: "2026-12-06T00:00:00Z", updated_at: "2026-12-06T00:00:00Z",
};
const BOQ_ITEM = {
  id: "b1", project_id: PROJECT_ID, source_document_id: BOQ_DOC.id, line_no: 1,
  item_code: "C1", description: "Cable", specification: null, quantity: "1",
  unit: "m", source_ref: null, warnings: null, created_at: "", updated_at: "",
};
const QUOTE_ITEM = {
  id: "q1", project_id: PROJECT_ID, supplier_id: null, supplier_name: "ACME",
  description: "Cable", quantity: "1", unit: "m", unit_price: "10", currency: "USD",
  source_ref: null, warnings: null, created_at: "", updated_at: "",
};
const MATCH = {
  id: "m1", project_id: PROJECT_ID, boq_item_id: "b1", quote_item_id: "q1",
  similarity_score: 0.9, confidence_band: "high", status: "confirmed",
  quantity_mismatch: false, unit_mismatch: false,
  confirmed_by: "judge1", confirmed_at: "2026-12-06T09:00:00Z",
  rejected_by: null, rejected_at: null, notes: null, created_at: "", updated_at: "",
};
const CHECK_NC = {
  id: "c1", project_id: PROJECT_ID, boq_item_id: "b1", quote_item_id: "q1", item_match_id: "m1",
  attribute: "voltage", required_value: "11kV", quoted_value: "10kV",
  result: "non_compliant", override_result: null, override_reason: null,
  effective_result: "non_compliant", reason: "mismatch", mandatory: true, provisional: false,
  rule_applied: null, required_source_ref: null, quoted_source_ref: null,
  reviewed_by: null, reviewed_at: null, notes: null, created_at: "", updated_at: "",
};
const FLAG_OPEN = {
  id: "f1", project_id: PROJECT_ID, boq_item_id: "b1", quote_item_id: "q1",
  method: "peer_median", score: "0.9", reason: "high", status: "open", provisional: false,
  peer_group_size: 3, reviewed_by: null, reviewed_at: null, notes: null, created_at: "", updated_at: "",
  unit_price: "10", currency: "USD", peer_median_price: "8", peer_price_count: 3,
};

function handler(evalStatus: EvalStatus, compliance: unknown[] = [], flags: unknown[] = []) {
  return (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.endsWith("/auth/me"))
      return Promise.resolve(jsonResponse(200, { username: "judge1", csrf_token: "tok", shared_credential_warning: "" }));
    if (method === "GET" && url.endsWith("/projects"))
      return Promise.resolve(jsonResponse(200, [PROJECT]));
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
      return Promise.resolve(jsonResponse(200, [BOQ_DOC]));
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`))
      return Promise.resolve(jsonResponse(200, [BOQ_ITEM]));
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`))
      return Promise.resolve(jsonResponse(200, [QUOTE_ITEM]));
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, matches: [MATCH], disclaimer: "" }));
    if (url.endsWith(`/projects/${PROJECT_ID}/evaluation-status`))
      return Promise.resolve(jsonResponse(200, evalStatus));
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, checks: compliance, disclaimer: "", identity_warning: "" }));
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, flags, disclaimer: "" }));
    if (url.endsWith("/riskgraph"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" }));
    if (url.endsWith("/decisions/scores"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], weights: {}, cost_basis: "uncomputable", disclaimer: "" }));
    if (url.endsWith("/reviews"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, reviews: [], identity_warning: "" }));
    if (url.endsWith("/bidlevel"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "" }));
    return Promise.resolve(jsonResponse(200, []));
  };
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// doneStages is exposed on the progress bar's aria-valuenow. With this fixture
// five stages are done regardless of evaluation (Documents, Requirements parsed,
// Quotations parsed, Suppliers linked, Matched); Decision is not done (project
// still "draft"). So the Evaluated stage is the only stage whose done-ness can
// move the count: 6 when evaluated, 5 when not.
async function doneCount(): Promise<number> {
  // Longer timeout: the stage bar only renders once all project reads resolve,
  // which can exceed the 1000ms default under parallel-worker load.
  const bar = await screen.findByRole("progressbar", {}, { timeout: 5000 });
  return Number(bar.getAttribute("aria-valuenow"));
}

const completed = (iso: string): Check => ({ status: "completed", finished_at: iso, error_code: null });

describe("<ProjectDetail /> — Evaluated stage (AgentRun-driven)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("marks Evaluated done when both required agents completed with ZERO findings", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({ speccheck: completed("2026-12-06T10:00:00Z"), price_anomaly: completed("2026-12-06T10:01:00Z") }),
    );
    mount();
    // 5 base stages + Evaluated = 6. Decision (project still "draft") stays open.
    expect(await doneCount()).toBe(6);
  });

  it("marks Evaluated done when both completed WITH findings/warnings, and keeps the warnings visible", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler(
        { speccheck: completed("2026-12-06T10:00:00Z"), price_anomaly: completed("2026-12-06T10:01:00Z") },
        [CHECK_NC],
        [FLAG_OPEN],
      ),
    );
    mount();
    expect(await doneCount()).toBe(6);
    // Findings are not swallowed by the "completed" status (both rows show them).
    expect((await screen.findAllByText(/to review/i)).length).toBeGreaterThan(0);
  });

  it("does NOT mark Evaluated done when a required agent FAILED", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({
        speccheck: completed("2026-12-06T10:00:00Z"),
        price_anomaly: { status: "failed", finished_at: "2026-12-06T10:01:00Z", error_code: "anomaly_scan_failed" },
      }),
    );
    mount();
    expect(await doneCount()).toBe(5);
    expect(await screen.findByText(/Failed — retry/i)).toBeInTheDocument();
  });

  it("does NOT mark Evaluated done when a required agent is still RUNNING", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({
        speccheck: completed("2026-12-06T10:00:00Z"),
        price_anomaly: { status: "running", finished_at: null, error_code: null },
      }),
    );
    mount();
    expect(await doneCount()).toBe(5);
  });

  it("does NOT mark Evaluated done when neither agent has run (zero findings is not completion)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({ speccheck: null, price_anomaly: null }),
    );
    mount();
    expect(await doneCount()).toBe(5);
  });

  it("keeps Decision pending even once both agents completed (evaluations do not auto-award)", async () => {
    // Project status is "draft"; the Decision stage follows the award workflow,
    // not evaluation completion. So the count is 5, never 6.
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({ speccheck: completed("2026-12-06T10:00:00Z"), price_anomaly: completed("2026-12-06T10:01:00Z") }),
    );
    mount();
    expect(await doneCount()).toBe(6);
    expect(screen.getByText(/record the award decision/i)).toBeInTheDocument();
  });

  it("persists completed status across a remount (reads AgentRun, not transient state)", async () => {
    const h = handler({ speccheck: completed("2026-12-06T10:00:00Z"), price_anomaly: completed("2026-12-06T10:01:00Z") });
    vi.spyOn(globalThis, "fetch").mockImplementation(h);
    const { unmount } = mount();
    expect(await doneCount()).toBe(6);
    unmount();
    // A fresh mount (stand-in for refresh / new login) reads the same persisted
    // AgentRun status and still shows Evaluated done.
    mount();
    expect(await doneCount()).toBe(6);
  });
});
