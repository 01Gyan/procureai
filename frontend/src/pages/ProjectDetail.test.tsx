import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "11111111-1111-1111-1111-111111111111";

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
  // vi.spyOn(globalThis, "fetch") lets us route each call without touching real net.
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      return Promise.resolve(handler(url, init));
    },
  );
  return spy;
}

const BASE_PROJECT = {
  id: PROJECT_ID,
  name: "Electrical tender 2026",
  description: "Phase 2 switchgear",
  status: "draft",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-01T10:00:00Z",
};

const SAMPLE_DOCS = [
  {
    id: "aaaaaaaa-0000-0000-0000-000000000001",
    project_id: PROJECT_ID,
    type: "boq",
    filename: "boq.pdf",
    parse_status: "pending",
    created_at: "2026-11-02T09:00:00Z",
    updated_at: "2026-11-02T09:00:00Z",
  },
  {
    id: "aaaaaaaa-0000-0000-0000-000000000002",
    project_id: PROJECT_ID,
    type: "quotation",
    filename: "volteq.pdf",
    parse_status: "parsed",
    created_at: "2026-11-02T10:00:00Z",
    updated_at: "2026-11-02T10:00:00Z",
  },
];

describe("<ProjectDetail />", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders project header and the persisted document list", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, SAMPLE_DOCS);
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });

    mountAt(`/projects/${PROJECT_ID}`);

    expect(await screen.findByText("Electrical tender 2026")).toBeInTheDocument();
    expect(await screen.findByText("boq.pdf")).toBeInTheDocument();
    expect(screen.getByText("volteq.pdf")).toBeInTheDocument();
    // Pill labels for both parse states present. The backend's "parsed"
    // status is rendered as "extracted" so the label does not falsely imply
    // that BOQ rows are ready — that is driven by the parsed-items count,
    // not the extract step.
    expect(screen.getByText("pending")).toBeInTheDocument();
    expect(screen.getByText("extracted")).toBeInTheDocument();
  });

  it("shows the empty-state when the project has no documents", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, []);
      return jsonResponse(404, {});
    });

    mountAt(`/projects/${PROJECT_ID}`);

    expect(await screen.findByText("No documents yet")).toBeInTheDocument();
  });

  it("surfaces a backend error for the document listing", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(500, { detail: "database unreachable" });
      return jsonResponse(404, {});
    });

    mountAt(`/projects/${PROJECT_ID}`);

    expect(await screen.findByText("Could not load documents")).toBeInTheDocument();
    expect(await screen.findByText(/database unreachable/)).toBeInTheDocument();
  });

  it("shows a not-found panel when the id is unknown", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, []);
      return jsonResponse(404, {});
    });

    mountAt(`/projects/${PROJECT_ID}`);

    expect(
      await screen.findByText((text) => text.startsWith("No project with id")),
    ).toBeInTheDocument();
  });

  it("validates the upload form (no file selected) before calling the API", async () => {
    const spy = installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
        return jsonResponse(200, []);
      return jsonResponse(404, {});
    });

    mountAt(`/projects/${PROJECT_ID}`);

    await screen.findByText("No documents yet");

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /upload/i }));

    expect(
      await screen.findByText(/choose a file to upload/i),
    ).toBeInTheDocument();
    // Only the two GETs should have been issued — no POST /documents.
    const calls = spy.mock.calls.map((c) => c[0]);
    expect(calls.some((u) => String(u).endsWith("/documents") && !String(u).includes("/projects/"))).toBe(false);
  });

  it("exposes only the four primary workspace sections, not the technical steps", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, SAMPLE_DOCS);
      return jsonResponse(404, {});
    });
    mountAt(`/projects/${PROJECT_ID}`);
    const nav = await screen.findByTestId("project-section-nav");
    for (const label of ["Overview", "Requirements & documents", "Suppliers & quotations", "Evaluation & decision"]) {
      expect(within(nav).getByRole("link", { name: label })).toBeInTheDocument();
    }
    // Technical steps are consolidated, not separate nav entries.
    for (const gone of ["Matching", "Attribute seed", "Decision trace", "Price anomalies", "AI insights"]) {
      expect(within(nav).queryByRole("link", { name: gone })).toBeNull();
    }
  });

  it("computes progress and pending actions from real data without inventing results", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, SAMPLE_DOCS);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`))
        return jsonResponse(200, [{ id: "b1", project_id: PROJECT_ID, source_document_id: SAMPLE_DOCS[0].id, line_no: 1, item_code: "C1", description: "Cable", specification: null, quantity: "1", unit: "m", source_ref: null, warnings: null, created_at: "", updated_at: "" }]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`))
        return jsonResponse(200, []); // parsed BOQ but no quotes yet
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`)) return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`)) return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
      if (url.endsWith(`/projects/${PROJECT_ID}/evaluation-status`)) return jsonResponse(200, { speccheck: null, price_anomaly: null });
      if (url.endsWith(`/projects/${PROJECT_ID}/reviews`)) return jsonResponse(200, { project_id: PROJECT_ID, reviews: [], identity_warning: "" });
      return jsonResponse(404, {});
    });
    mountAt(`/projects/${PROJECT_ID}`);
    const stages = await screen.findByTestId("project-stages");
    // Documents + Requirements parsed are done; Quotations parsed is the next step.
    expect(within(stages).getByText("Documents")).toBeInTheDocument();
    expect(await screen.findByText(/Parse the supplier quotations\./)).toBeInTheDocument();
    // No fabricated compliance/price results: evaluation summary reads "Not run yet".
    expect(screen.getAllByText("Not run yet").length).toBeGreaterThan(0);
  });

  it("uploads a file and invalidates the document list", async () => {
    let docsCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) {
        docsCall += 1;
        // First call → empty, second call (after upload refetch) → one doc.
        return jsonResponse(
          200,
          docsCall === 1 ? [] : [SAMPLE_DOCS[0]],
        );
      }
      if (url.endsWith("/documents") && init?.method === "POST") {
        return jsonResponse(201, {
          id: SAMPLE_DOCS[0].id,
          project_id: PROJECT_ID,
          type: "boq",
          filename: "boq.pdf",
          storage_ref: "stored.pdf",
          parse_status: "pending",
          created_at: SAMPLE_DOCS[0].created_at,
          updated_at: SAMPLE_DOCS[0].updated_at,
        });
      }
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });

    mountAt(`/projects/${PROJECT_ID}`);
    await screen.findByText("No documents yet");

    const user = userEvent.setup();
    const file = new File([new Uint8Array([1, 2, 3, 4])], "boq.pdf", {
      type: "application/pdf",
    });
    await user.upload(screen.getByLabelText(/FILE/i), file);
    await user.click(screen.getByRole("button", { name: /upload/i }));

    await waitFor(() => expect(screen.getByText("boq.pdf")).toBeInTheDocument());
    // At least one POST to /documents was made.
    const posts = spy.mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(posts.length).toBe(1);
  });
});
