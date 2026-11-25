import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "11111111-1111-1111-1111-111111111111";
const DOC_ID = "aaaaaaaa-0000-0000-0000-000000000001";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mountAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function installFetch(handler: FetchHandler) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      return Promise.resolve(handler(url, init));
    },
  );
}

const BASE_PROJECT = {
  id: PROJECT_ID,
  name: "Delete fixture project",
  description: null,
  status: "draft",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const INITIAL_DOC = {
  id: DOC_ID,
  project_id: PROJECT_ID,
  type: "boq",
  filename: "boq-to-delete.pdf",
  parse_status: "pending",
  created_at: "2026-11-02T11:00:00Z",
  updated_at: "2026-11-02T11:00:00Z",
};

describe("<ProjectDetail /> — document delete", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fires DELETE and removes the row when the user confirms", async () => {
    let currentDocs = [INITIAL_DOC];
    const calls: string[] = [];
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url}`);
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, currentDocs);
      if (url.endsWith(`/documents/${DOC_ID}`) && method === "DELETE") {
        currentDocs = [];
        return new Response(null, { status: 204 });
      }
      // Matches / anomaly / riskgraph / scores endpoints expect a shaped
      // envelope — a bare [] would crash the subsection renderers.
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
        return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
        return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
        return jsonResponse(200, { project_id: PROJECT_ID, cost_basis: "uncomputable", cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/bidlevel`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "" });
      // Fall-through: simple listings that the UI iterates with `?? []`.
      return jsonResponse(200, []);
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const deleteButton = await screen.findByTestId(`doc-delete-${DOC_ID}`);
    await user.click(deleteButton);

    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(confirmSpy.mock.calls[0][0]).toContain("boq-to-delete.pdf");
    expect(confirmSpy.mock.calls[0][0]).toContain("cannot be undone");

    await waitFor(() =>
      expect(calls).toContain(`DELETE http://127.0.0.1:8000/documents/${DOC_ID}`),
    );
    await waitFor(() =>
      expect(screen.queryByTestId(`doc-delete-${DOC_ID}`)).toBeNull(),
    );
    await screen.findByText(/Deleted boq-to-delete\.pdf/);
  });

  it("does not fire DELETE when the user cancels the confirmation", async () => {
    const calls: string[] = [];
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url}`);
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, [INITIAL_DOC]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
        return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
        return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
        return jsonResponse(200, { project_id: PROJECT_ID, cost_basis: "uncomputable", cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/bidlevel`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "" });
      return jsonResponse(200, []);
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const deleteButton = await screen.findByTestId(`doc-delete-${DOC_ID}`);
    await user.click(deleteButton);

    expect(confirmSpy).toHaveBeenCalledTimes(1);
    // No DELETE call fired, row still present.
    expect(calls.some((c) => c.startsWith(`DELETE `))).toBe(false);
    expect(screen.getByTestId(`doc-delete-${DOC_ID}`)).toBeInTheDocument();
  });

  it("surfaces a backend error without removing the row", async () => {
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, [INITIAL_DOC]);
      if (url.endsWith(`/documents/${DOC_ID}`) && method === "DELETE")
        return jsonResponse(500, { detail: "document_delete_failed" });
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
        return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
        return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
        return jsonResponse(200, { project_id: PROJECT_ID, cost_basis: "uncomputable", cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/bidlevel`))
        return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "" });
      return jsonResponse(200, []);
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const deleteButton = await screen.findByTestId(`doc-delete-${DOC_ID}`);
    await user.click(deleteButton);

    await screen.findByText(/document_delete_failed/);
    // Row still present — nothing silently removed on failure.
    expect(screen.getByTestId(`doc-delete-${DOC_ID}`)).toBeInTheDocument();
  });
});
