import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import AdminHome from "./AdminHome";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AdminHome />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<AdminHome /> — Platform Admin dashboard", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  // ---- 1. Success — four values render ----------------------------------

  it("renders all four metric values returned by /admin/stats", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/admin/stats"))
        return Promise.resolve(jsonResponse(200, {
          organizations_total: 7,
          organizations_buyer: 3,
          organizations_supplier: 4,
          users_total: 12,
        }));
      throw new Error(`Unmocked ${url}`);
    });

    mount();

    // Each MetricCard renders its value as plain text inside a span.
    expect(await screen.findByText("7")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();

    // Labels present (upper-case per MetricCard styling).
    expect(screen.getByText("Total organisations")).toBeInTheDocument();
    expect(screen.getByText("Buyer organisations")).toBeInTheDocument();
    expect(screen.getByText("Supplier organisations")).toBeInTheDocument();
    expect(screen.getByText("Registered users")).toBeInTheDocument();
  });

  // ---- 2. Loading — em-dash + "No data yet" ----------------------------

  it("renders em-dash placeholders while /admin/stats is in flight", () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      () => new Promise<Response>(() => { /* never resolves */ }),
    );
    mount();
    // Four MetricCards → four em-dashes.
    const emDashes = screen.getAllByText("—");
    expect(emDashes.length).toBe(4);
    // Each card falls back to "No data yet" copy.
    expect(screen.getAllByText("No data yet").length).toBe(4);
  });

  // ---- 3. Error — same em-dash / no-data copy (gentle fallback) --------

  it("falls back to em-dash when /admin/stats returns 500", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/admin/stats"))
        return Promise.resolve(jsonResponse(500, { detail: "internal_error" }));
      throw new Error(`Unmocked ${url}`);
    });
    mount();
    // Wait for the query to reject — then em-dashes should be present.
    await screen.findByTestId("admin-home-root");
    // All four values render as em-dash.
    const emDashes = await screen.findAllByText("—");
    expect(emDashes.length).toBe(4);
  });
});
