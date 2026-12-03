import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

/** Minimal successful handlers for the project/documents/items endpoints so
 *  ProjectDetail renders past its gates. Only the attribute-seed POST varies
 *  between tests. */
function baseHandler(extra: (url: string, init?: RequestInit) => Response | null = () => null) {
  return (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const override = extra(url, init);
    if (override) return Promise.resolve(override);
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
    // Any other project-scoped list GET → empty array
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

function makeFile(name: string, content: string): File {
  return new File([content], name, { type: "application/json" });
}

describe("<ProjectDetail /> — Attribute Seed", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("renders the attribute-seed panel with both file inputs and explanatory copy", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler());
    mount();
    expect(await screen.findByTestId("attribute-seed-boq-file")).toBeInTheDocument();
    expect(screen.getByTestId("attribute-seed-ds-file")).toBeInTheDocument();
    expect(screen.getByTestId("attribute-seed-submit")).toBeInTheDocument();
    // Copy clearly says seeding ≠ compliance.
    expect(screen.getByText(/does NOT establish compliance/)).toBeInTheDocument();
    // Copy mentions the pending-eligibility reason.
    expect(screen.getByText(/no_mandatory_attributes_seeded/)).toBeInTheDocument();
  });

  it("refuses to submit without both files and does not call the API", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler());
    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("attribute-seed-submit"));
    expect(await screen.findByText(/Both files are required/i)).toBeInTheDocument();
    expect(spy.mock.calls.some(([u, i]) =>
      String(u).endsWith("/attributes/seed")
      && (i as RequestInit | undefined)?.method === "POST")).toBe(false);
  });

  it("uploads both files, shows success counts + warnings, and surfaces the run-SpecCheck hint", async () => {
    let submitted: RequestInit | undefined;
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/attributes/seed`)
          && (init?.method ?? "").toUpperCase() === "POST") {
        submitted = init;
        return jsonResponse(200, {
          boq_updated: 15,
          quote_updated: 43,
          warnings: ["file_has_unused_boq_entries:[99]"],
        });
      }
      return null;
    }));

    mount();
    const user = userEvent.setup();
    await user.upload(
      await screen.findByTestId("attribute-seed-boq-file") as HTMLInputElement,
      makeFile("boq_attributes.json", '{"entries":[]}'),
    );
    await user.upload(
      screen.getByTestId("attribute-seed-ds-file") as HTMLInputElement,
      makeFile("datasheets.json", '{"entries":[]}'),
    );
    await user.click(screen.getByTestId("attribute-seed-submit"));

    // success copy includes counts
    expect(await screen.findByText(/BoqItem updated:/)).toBeInTheDocument();
    expect(screen.getByText(/43/)).toBeInTheDocument();
    // warnings rendered honestly
    expect(screen.getByTestId("attribute-seed-warning-0")).toHaveTextContent("file_has_unused_boq_entries");
    // explicit next-step hint
    expect(screen.getByText(/Run SpecCheck next/i)).toBeInTheDocument();
    // multipart POST was made
    expect(spy.mock.calls.some(([u, i]) =>
      String(u).endsWith("/attributes/seed")
      && (i as RequestInit | undefined)?.method === "POST")).toBe(true);
    // Body is FormData with both fields
    expect(submitted?.body).toBeInstanceOf(FormData);
    const fd = submitted!.body as FormData;
    expect(fd.get("boq_attributes")).toBeInstanceOf(File);
    expect(fd.get("datasheets")).toBeInstanceOf(File);
  });

  it("renders the structured validation errors from a 400 seed_validation_failed", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/attributes/seed`)
          && (init?.method ?? "").toUpperCase() === "POST") {
        return jsonResponse(400, {
          detail: {
            code: "seed_validation_failed",
            errors: ["duplicate_boq_line_no_in_file:[1]", "missing_file_entry_for_boq_lines:[2,3]"],
          },
        });
      }
      return null;
    }));

    mount();
    const user = userEvent.setup();
    await user.upload(
      await screen.findByTestId("attribute-seed-boq-file") as HTMLInputElement,
      makeFile("boq_attributes.json", "{}"),
    );
    await user.upload(
      screen.getByTestId("attribute-seed-ds-file") as HTMLInputElement,
      makeFile("datasheets.json", "{}"),
    );
    await user.click(screen.getByTestId("attribute-seed-submit"));

    await waitFor(() =>
      expect(screen.getByText(/Attribute file validation failed/)).toBeInTheDocument(),
    );
    expect(screen.getByText(/duplicate_boq_line_no_in_file/)).toBeInTheDocument();
    expect(screen.getByText(/missing_file_entry_for_boq_lines/)).toBeInTheDocument();
    // No success block is shown
    expect(screen.queryByText(/BoqItem updated:/)).toBeNull();
  });

  it("falls back to a plain status·message error on non-structured failures", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(baseHandler((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/attributes/seed`)
          && (init?.method ?? "").toUpperCase() === "POST") {
        return jsonResponse(500, { detail: "seed_write_failed" });
      }
      return null;
    }));

    mount();
    const user = userEvent.setup();
    await user.upload(
      await screen.findByTestId("attribute-seed-boq-file") as HTMLInputElement,
      makeFile("boq.json", "{}"),
    );
    await user.upload(
      screen.getByTestId("attribute-seed-ds-file") as HTMLInputElement,
      makeFile("ds.json", "{}"),
    );
    await user.click(screen.getByTestId("attribute-seed-submit"));

    await waitFor(() => expect(screen.getByText(/500/)).toBeInTheDocument());
    expect(screen.getByText(/seed_write_failed/)).toBeInTheDocument();
  });
});
