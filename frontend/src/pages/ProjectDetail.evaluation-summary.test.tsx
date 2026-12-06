import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import ProjectDetail from "./ProjectDetail";

const PROJECT_ID = "p-eval";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type EvalStatus = {
  speccheck: { status: string; finished_at: string | null; error_code: string | null } | null;
  price_anomaly: { status: string; finished_at: string | null; error_code: string | null } | null;
};

function handler(evalStatus: EvalStatus, compliance: unknown[] = [], anomalyFlags: unknown[] = []) {
  return (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.endsWith("/auth/me"))
      return Promise.resolve(jsonResponse(200, {
        username: "judge1", csrf_token: "tok", shared_credential_warning: "",
      }));
    if (method === "GET" && url.endsWith("/projects"))
      return Promise.resolve(jsonResponse(200, [{
        id: PROJECT_ID, name: "P", description: null, status: "draft",
        created_at: "2026-11-29T00:00:00Z", updated_at: "2026-11-29T00:00:00Z",
      }]));
    if (method === "GET" && url.endsWith(`/projects/${PROJECT_ID}/evaluation-status`))
      return Promise.resolve(jsonResponse(200, evalStatus));
    if (method === "GET" && url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, checks: compliance, disclaimer: "", identity_warning: "" }));
    if (method === "GET" && url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, flags: anomalyFlags, disclaimer: "" }));
    if (method === "GET" && url.endsWith("/matches"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/riskgraph"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/decisions/scores"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], weights: {}, cost_basis: "uncomputable", disclaimer: "" }));
    if (method === "GET" && url.endsWith("/reviews"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, reviews: [], identity_warning: "" }));
    if (method === "GET" && url.endsWith("/bidlevel"))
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

function findRow(label: string): HTMLElement {
  const link = screen.getByText(label);
  // the <li> ancestor is the row that holds the StatusPill
  const row = link.closest("li");
  if (!row) throw new Error(`no row for ${label}`);
  return row as HTMLElement;
}

describe("<ProjectDetail /> — Evaluation Summary (AgentRun-driven status)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("shows 'Not run yet' for SpecCheck + Anomaly when no AgentRun row exists", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({ speccheck: null, price_anomaly: null }),
    );
    mount();

    const speccheckRow = await screen.findByText(/Compliance \(SpecCheck\)/i).then(() => findRow("Compliance (SpecCheck)"));
    const anomalyRow = findRow("Price anomalies");
    expect(within(speccheckRow).getByText(/Not run yet/i)).toBeInTheDocument();
    expect(within(anomalyRow).getByText(/Not run yet/i)).toBeInTheDocument();
  });

  it("shows 'Completed — no findings' when AgentRun completed and zero rows were produced", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({
        speccheck: { status: "completed", finished_at: "2026-12-06T10:00:00Z", error_code: null },
        price_anomaly: { status: "completed", finished_at: "2026-12-06T10:01:00Z", error_code: null },
      }),
    );
    mount();

    const speccheckRow = await screen.findByText(/Compliance \(SpecCheck\)/i).then(() => findRow("Compliance (SpecCheck)"));
    const anomalyRow = findRow("Price anomalies");
    expect(within(speccheckRow).getByText(/Completed — no findings/i)).toBeInTheDocument();
    expect(within(anomalyRow).getByText(/Completed — no findings/i)).toBeInTheDocument();
  });

  it("shows 'Failed — retry' when AgentRun status is failed", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      handler({
        speccheck: { status: "failed", finished_at: "2026-12-06T10:00:00Z", error_code: "RuntimeError" },
        price_anomaly: { status: "failed", finished_at: "2026-12-06T10:01:00Z", error_code: "RuntimeError" },
      }),
    );
    mount();

    const speccheckRow = await screen.findByText(/Compliance \(SpecCheck\)/i).then(() => findRow("Compliance (SpecCheck)"));
    const anomalyRow = findRow("Price anomalies");
    expect(within(speccheckRow).getByText(/Failed — retry/i)).toBeInTheDocument();
    expect(within(anomalyRow).getByText(/Failed — retry/i)).toBeInTheDocument();
  });
});
