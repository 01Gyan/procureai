import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Invitations from "./Invitations";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const row = (id: string, status: string) => ({
  id, organization_id: "o1", organization_name: "Acme Buyer", organization_kind: "buyer",
  email: `${id}@example.com`, role: "procurement_officer", status,
  expires_at: "2026-12-31T00:00:00Z", used_at: null, created_at: "2026-12-01T00:00:00Z",
});

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><MemoryRouter><Invitations /></MemoryRouter></QueryClientProvider>,
  );
}

describe("<Invitations /> list", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists invitations from the API and revokes only pending ones", async () => {
    const calls: string[] = [];
    vi.spyOn(window, "confirm").mockReturnValue(true);
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as Request).url ?? String(input);
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url.replace(/^https?:\/\/[^/]+/, "")}`);
      if (url.includes("/admin/organizations")) return Promise.resolve(json(200, { items: [], total: 0, page: 1, page_size: 100, total_pages: 0 }));
      if (url.includes("/revoke")) return Promise.resolve(json(200, row("p1", "revoked")));
      if (url.includes("/auth/csrf")) return Promise.resolve(json(200, { csrf_token: "t" }));
      if (url.includes("/admin/invitations")) {
        return Promise.resolve(json(200, { items: [row("p1", "pending"), row("a1", "accepted")],
          total: 2, page: 1, page_size: 25, total_pages: 1 }));
      }
      return Promise.resolve(json(404, {}));
    });

    mount();
    expect(await screen.findByText("p1@example.com")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("GET /admin/invitations?") && c.includes("status=pending"))).toBe(true);
    expect(screen.getByTestId("invite-status-a1")).toHaveTextContent("accepted");
    expect(screen.queryByTestId("invite-revoke-a1")).toBeNull();

    fireEvent.click(screen.getByTestId("invite-revoke-p1"));
    await waitFor(() => expect(calls).toContain("POST /admin/invitations/p1/revoke"));
  });

  it("shows an error state instead of fake rows when the list fails", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : String(input);
      if (url.includes("/admin/invitations")) return Promise.resolve(json(500, { detail: "internal_error" }));
      return Promise.resolve(json(200, { items: [], total: 0, page: 1, page_size: 100, total_pages: 0 }));
    });
    mount();
    expect(await screen.findByText("Could not load invitations.")).toBeInTheDocument();
  });
});
