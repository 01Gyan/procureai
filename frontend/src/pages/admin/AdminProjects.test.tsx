import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import AdminProjects from "./AdminProjects";
import AdminProjectDetail from "./AdminProjectDetail";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const row = (id: string, org: string, status = "draft") => ({
  id: `${id}-0000-0000`, name: `Project ${id}`, status, organization_id: `org-${org}`, organization_name: `Buyer ${org}`,
  owner_email: id === "p1" ? "owner@buyer-a.test" : null, created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-02T00:00:00Z", boq_items: 5, documents: 2,
});

function wire(handler: (path: string) => Response | undefined) {
  const paths: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    paths.push(path);
    return Promise.resolve(handler(path) ?? json(200, { items: [], total: 0, page: 1, page_size: 100, total_pages: 0 }));
  });
  return paths;
}

const mount = (path: string) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/admin/projects" element={<AdminProjects />} />
        <Route path="/admin/projects/:projectId" element={<AdminProjectDetail />} />
      </Routes>
    </MemoryRouter>
  </QueryClientProvider>,
);

describe("<AdminProjects />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists projects from several buyer organisations with status summary, filters and paging", async () => {
    const paths = wire((p) => p.startsWith("/admin/projects")
      ? json(200, { items: [row("p1", "A"), row("p2", "B", "in_review")], total: 30, page: 1, page_size: 25,
        total_pages: 2, by_status: { draft: 20, in_review: 10 } })
      : undefined);
    mount("/admin/projects");
    expect(await screen.findByText("Buyer A")).toBeInTheDocument();
    expect(screen.getByText("Buyer B")).toBeInTheDocument();
    expect(screen.getByText("owner@buyer-a.test")).toBeInTheDocument();
    expect(screen.getByText("Not recorded")).toBeInTheDocument();
    expect(screen.getByTestId("admin-projects-status")).toHaveTextContent("All 30");

    fireEvent.click(screen.getByRole("button", { name: /in review/i }));
    await waitFor(() => expect(paths.some((p) => p.includes("status=in_review"))).toBe(true));

    fireEvent.click(await screen.findByRole("button", { name: "Next" }));
    await waitFor(() => expect(paths.some((p) => p.includes("page=2"))).toBe(true));

    fireEvent.change(screen.getByTestId("admin-projects-q"), { target: { value: "substation" } });
    await waitFor(() => expect(paths.some((p) => p.includes("q=substation"))).toBe(true), { timeout: 2000 });
  });

  it("shows an error instead of fake rows when the API refuses", async () => {
    wire((p) => (p.startsWith("/admin/projects") ? json(403, { detail: "forbidden" }) : undefined));
    mount("/admin/projects");
    expect(await screen.findByText("Could not load projects.")).toBeInTheDocument();
  });
});

describe("<AdminProjectDetail />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders procurement information without prices and a pending-migration note for runs", async () => {
    wire((p) => p.startsWith("/admin/projects/p1") ? json(200, {
      id: "p1", name: "Substation 4", description: null, status: "draft", organization_id: "o1",
      organization_name: "Buyer A", owner_email: null, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
      counts: { boq_items: 1, quote_items: 2 }, boq: [{ line_no: 1, item_code: "C1", description: "Cable 4C", quantity: "100", unit: "m" }],
      boq_truncated: false,
      documents: [{ id: "d1", filename: "quote.pdf", type: "quotation", parse_status: "parsed", uploader_organization_name: "Buyer A", created_at: "2026-12-01T00:00:00Z" }],
      quotations: [{ supplier_name: "Volt Co", lines: 2, documents: ["quote.pdf"] }],
      compliance_by_result: { compliant: 3, non_compliant: 1 },
      compliance_overrides: [{ attribute: "voltage", result: "unknown", override_result: "compliant", override_reason: "Datasheet p.4", reviewed_by: "rev@a.test", reviewed_at: null }],
      anomaly_by_status: {}, anomaly_flags: [], reviews: [],
      audit: [{ occurred_at: "2026-12-01T00:00:00Z", action: "project.created", entity_type: "project", actor_email: "o@a.test", actor_role: "buyer_owner_admin" }],
      specialist_runs: { available: false, reason: "Specialist run history needs migration 20261207_0013 (not applied)." },
    }) : undefined);
    mount("/admin/projects/p1");
    expect(await screen.findByText("Substation 4")).toBeInTheDocument();
    expect(screen.getByText("Cable 4C")).toBeInTheDocument();
    expect(screen.getByText("Volt Co")).toBeInTheDocument();
    expect(screen.getByText("Datasheet p.4")).toBeInTheDocument();
    expect(screen.getByText("project.created")).toBeInTheDocument();
    expect(screen.getByText(/migration 20261207_0013/)).toBeInTheDocument();
    expect(screen.getByText(/Not recorded/)).toBeInTheDocument();
  });

  it("says not found on 404", async () => {
    wire((p) => (p.startsWith("/admin/projects/zz") ? json(404, { detail: "project_not_found" }) : undefined));
    mount("/admin/projects/zz");
    expect(await screen.findByTestId("admin-project-error")).toHaveTextContent("Project not found.");
  });
});
