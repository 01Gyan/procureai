import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import ProjectDetail from "./ProjectDetail";

const PROJECT_ID = "p-1";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function baseHandler() {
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
    if (method === "GET" && url.endsWith("/matches"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/compliance-checks"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "", identity_warning: "" }));
    if (method === "GET" && url.endsWith("/riskgraph"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/decisions/scores"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], weights: {}, cost_basis: "uncomputable", disclaimer: "" }));
    if (method === "GET" && url.endsWith("/reviews"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, reviews: [], identity_warning: "" }));
    if (method === "GET" && url.endsWith("/anomaly-flags"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/bidlevel"))
      return Promise.resolve(jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "" }));
    if (method === "GET" && url.endsWith("/evaluation-status"))
      return Promise.resolve(jsonResponse(200, { speccheck: null, price_anomaly: null }));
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

describe("<ProjectDetail /> — SpecCheck Preparation (JSON upload withdrawn)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("shows the preparation placeholder and no JSON file-upload controls", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler());
    mount();

    // Placeholder copy is rendered.
    expect(await screen.findByTestId("attribute-seed-placeholder")).toBeInTheDocument();
    expect(screen.getByText(/SPECCHECK PREPARATION/i)).toBeInTheDocument();
    // Explains the honest SpecCheck state until seeded.
    expect(screen.getByText(/no_requirements_for_boq_line/)).toBeInTheDocument();
    // Explains the eligibility reason.
    expect(screen.getByText(/no_mandatory_attributes_seeded/)).toBeInTheDocument();

    // No upload controls remain.
    expect(screen.queryByTestId("attribute-seed-boq-file")).toBeNull();
    expect(screen.queryByTestId("attribute-seed-ds-file")).toBeNull();
    expect(screen.queryByTestId("attribute-seed-submit")).toBeNull();
  });
});
