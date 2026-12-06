import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import ProjectDetail from "./ProjectDetail";

// The "Decision" workflow stage completes when a decision has been PERSISTED
// for the project (approved / rejected / needs_more_info), read from Review
// rows — not from project.status === "approved". "Decision recorded" is kept
// separate from "supplier approved": a rejected / needs_more_info decision
// completes the stage without making the (still-draft) project look approved.

const PROJECT_ID = "p-decision-stage";

type Check = { status: string; finished_at: string | null; error_code: string | null } | null;
type EvalStatus = { speccheck: Check; price_anomaly: Check };

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const PROJECT = {
  id: PROJECT_ID, name: "Decision-stage project", description: null,
  status: "draft", created_at: "2026-12-06T00:00:00Z", updated_at: "2026-12-06T00:00:00Z",
};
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
const completed = (iso: string): Check => ({ status: "completed", finished_at: iso, error_code: null });
// Both required agents completed → 6 stages done before Decision (Documents,
// Requirements, Quotations, Suppliers linked, Matched, Evaluated). A persisted
// decision then takes the count to 7.
const BOTH_DONE: EvalStatus = { speccheck: completed("2026-12-06T10:00:00Z"), price_anomaly: completed("2026-12-06T10:01:00Z") };

function review(decision: string, supplierId: string) {
  return {
    id: `r-${supplierId}`, project_id: PROJECT_ID, supplier_id: supplierId, decision,
    reviewer: "judge1", rationale: "because", notes: null, identity_verified: true,
    eligibility_snapshot: {}, score_snapshot: {}, risks_snapshot: {}, superseded_snapshots: [],
    created_at: "2026-12-06T11:00:00Z", updated_at: "2026-12-06T11:00:00Z",
  };
}

function handler(reviews: unknown[]) {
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
      return Promise.resolve(jsonResponse(200, BOTH_DONE));
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "", identity_warning: "" }));
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" }));
    if (url.endsWith(`/projects/${PROJECT_ID}/reviews`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, reviews, identity_warning: "" }));
    if (url.endsWith("/riskgraph"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" }));
    if (url.endsWith("/decisions/scores"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], weights: {}, cost_basis: "uncomputable", disclaimer: "" }));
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

async function doneCount(): Promise<number> {
  // Longer timeout: the stage bar only renders once all six project reads
  // resolve, which can exceed the 1000ms default under parallel-worker load.
  const bar = await screen.findByRole("progressbar", {}, { timeout: 5000 });
  return Number(bar.getAttribute("aria-valuenow"));
}

describe("<ProjectDetail /> — Decision stage (persisted-review driven)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("leaves Decision incomplete when no decision has been persisted", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(handler([]));
    mount();
    expect(await doneCount()).toBe(6); // 6 of 7; Decision still open
  });

  it("completes Decision on a persisted 'approved' decision", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(handler([review("approved", "s1")]));
    mount();
    expect(await doneCount()).toBe(7);
  });

  it("completes Decision on a persisted 'rejected' decision WITHOUT marking the project approved", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(handler([review("rejected", "s1")]));
    mount();
    expect(await doneCount()).toBe(7);
    // Project status is still draft — a rejection never makes it look approved.
    expect(screen.queryByText(/^Approved$/)).toBeNull();
    expect((await screen.findAllByText(/^Draft$/)).length).toBeGreaterThan(0);
  });

  it("completes Decision on a persisted 'needs_more_info' decision", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(handler([review("needs_more_info", "s1")]));
    mount();
    expect(await doneCount()).toBe(7);
    expect(screen.queryByText(/^Approved$/)).toBeNull();
  });

  it("multiple suppliers: a decision on one supplier completes the project's Decision stage", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler([review("rejected", "s1"), review("approved", "s2")]),
    );
    mount();
    expect(await doneCount()).toBe(7);
  });

  it("persists Decision completion across a remount (reads Review rows, not form state)", async () => {
    const h = handler([review("needs_more_info", "s1")]);
    vi.spyOn(globalThis, "fetch").mockImplementation(h);
    const { unmount } = mount();
    expect(await doneCount()).toBe(7);
    unmount();
    mount();
    expect(await doneCount()).toBe(7);
  });
});
