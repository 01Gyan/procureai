import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Dashboard from "./Dashboard";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function wire(summary: () => Response) {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path === "/dashboard/summary") return Promise.resolve(summary());
    if (path === "/suppliers") return Promise.resolve(json(200, [{ id: "s1" }, { id: "s2" }]));
    return Promise.resolve(json(200, []));
  });
}

const mount = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><Dashboard /></MemoryRouter>
  </QueryClientProvider>,
);

describe("<Dashboard /> KPIs", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows real document, supplier and open-flag counts and the review queue", async () => {
    wire(() => json(200, { documents: 17, open_flags: 4 }));
    mount();
    expect(await screen.findByText("17")).toBeInTheDocument();
    expect(await screen.findByText("2")).toBeInTheDocument();
    expect(await screen.findByTestId("dashboard-review-queue")).toHaveTextContent("4 price-anomaly flags");
  });

  it("does not claim an empty review queue when the summary fails", async () => {
    wire(() => json(500, { detail: "internal_error" }));
    mount();
    expect(await screen.findByText("Review queue unavailable.")).toBeInTheDocument();
    expect(screen.queryByText("Nothing waiting for review")).toBeNull();
  });
});
