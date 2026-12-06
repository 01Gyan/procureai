import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import SupplierProfile from "./SupplierProfile";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const me = (role: string) => ({ authenticated: true, username: "s@example.com", role, organization_id: "o1" });
const PROFILE = {
  organization_id: "o1", name: "Volt Supplies", status: "active",
  created_at: "2026-02-01T00:00:00Z", your_role: "supplier_owner_admin", member_count: 2,
};

function wire(role: string) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    const method = init?.method ?? "GET";
    calls.push(`${method} ${path}`);
    if (path.startsWith("/auth/me")) return Promise.resolve(json(200, me(role)));
    if (path.startsWith("/auth/csrf")) return Promise.resolve(json(200, { csrf_token: "t" }));
    if (path === "/supplier/profile" && method === "PATCH")
      return Promise.resolve(json(200, { ...PROFILE, name: "Volt Power Supplies" }));
    if (path === "/supplier/profile") return Promise.resolve(json(200, PROFILE));
    if (path === "/supplier/credentials") return Promise.resolve(json(200, []));
    return Promise.resolve(json(404, {}));
  });
  return calls;
}

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><SupplierProfile /></MemoryRouter>
    </QueryClientProvider>,
  );

describe("<SupplierProfile />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lets the owner-admin rename the organisation", async () => {
    const calls = wire("supplier_owner_admin");
    mount();
    const input = await screen.findByTestId("supplier-org-name");
    await userEvent.clear(input);
    await userEvent.type(input, "Volt Power Supplies");
    await userEvent.click(screen.getByTestId("supplier-org-rename"));
    await waitFor(() =>
      expect(calls.some((c) => c === "PATCH /supplier/profile")).toBe(true),
    );
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("hides the rename control from a quotation user", async () => {
    wire("supplier_quotation_user");
    mount();
    expect(await screen.findByTestId("supplier-profile")).toBeInTheDocument();
    expect(screen.queryByTestId("supplier-org-rename")).toBeNull();
    expect(
      screen.getByText(/Only your organisation's owner \/ admin can change/i),
    ).toBeInTheDocument();
  });
});
