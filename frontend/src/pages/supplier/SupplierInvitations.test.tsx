import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import SupplierInvitations from "./SupplierInvitations";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const me = (role: string) => ({ authenticated: true, username: "s@example.com", role, organization_id: "o1",
  organization_kind: "supplier" });

const opp = { access_id: "a1", project_id: "p1", project_name: "Substation 4", buyer_name: "Acme Buyer",
  status: "invited", message: null, response_due_at: null, share_compliance_feedback: false,
  invited_at: "2026-12-01T00:00:00Z", submitted_at: null };

function wire(role: string, opportunities: () => Response) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    calls.push(`${init?.method ?? "GET"} ${path}`);
    if (path.startsWith("/auth/me")) return Promise.resolve(json(200, me(role)));
    if (path.startsWith("/auth/csrf")) return Promise.resolve(json(200, { csrf_token: "t" }));
    if (path === "/supplier/opportunities") return Promise.resolve(opportunities());
    if (path.endsWith("/respond")) return Promise.resolve(json(200, { ...opp, status: "accepted" }));
    return Promise.resolve(json(404, {}));
  });
  return calls;
}

const mount = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><SupplierInvitations /></MemoryRouter>
  </QueryClientProvider>,
);

describe("<SupplierInvitations />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("says the feature awaits migration 0013 on 503 and shows no fake rows", async () => {
    wire("supplier_owner_admin", () => json(503, { detail: "feature_pending_migration", migration: "20261207_0013" }));
    mount();
    expect(await screen.findByTestId("supplier-pending-migration")).toHaveTextContent("20261207_0013");
    expect(screen.queryByTestId("supplier-opportunities")).toBeNull();
  });

  it("lets the supplier owner accept an invitation", async () => {
    const calls = wire("supplier_owner_admin", () => json(200, [opp]));
    mount();
    fireEvent.click(await screen.findByTestId("supplier-accept-a1"));
    await waitFor(() => expect(calls).toContain("POST /supplier/opportunities/a1/respond"));
  });

  it("lets the supplier owner decline an invitation", async () => {
    const calls = wire("supplier_owner_admin", () => json(200, [opp]));
    mount();
    fireEvent.click(await screen.findByTestId("supplier-decline-a1"));
    await waitFor(() => expect(calls).toContain("POST /supplier/opportunities/a1/respond"));
  });

  it("hides accept/decline from quotation users (owner-only on the server too)", async () => {
    wire("supplier_quotation_user", () => json(200, [opp]));
    mount();
    expect(await screen.findByText("Substation 4")).toBeInTheDocument();
    expect(screen.queryByTestId("supplier-accept-a1")).toBeNull();
    expect(screen.queryByTestId("supplier-decline-a1")).toBeNull();
  });

  it("offers no accept once an invitation is already accepted (no double-accept in the UI)", async () => {
    wire("supplier_owner_admin", () => json(200, [{ ...opp, status: "accepted" }]));
    mount();
    expect(await screen.findByText("Substation 4")).toBeInTheDocument();
    expect(screen.queryByTestId("supplier-accept-a1")).toBeNull();
  });

  it("renders the accepted project name as a link into the supplier workspace", async () => {
    wire("supplier_owner_admin", () => json(200, [{ ...opp, status: "accepted" }]));
    mount();
    const link = await screen.findByTestId("supplier-open-a1");
    expect(link.tagName).toBe("A");
    expect(link).toHaveAttribute("href", "/supplier/opportunities/a1");
    expect(link).toHaveTextContent("Substation 4");
    // The label spells out that this opens the project workspace.
    expect(link).toHaveAccessibleName(/open .* workspace/i);
  });

  it("renders a declined invitation's project name as plain text with no link", async () => {
    wire("supplier_owner_admin", () => json(200, [{ ...opp, status: "declined" }]));
    mount();
    expect(await screen.findByText("Substation 4")).toBeInTheDocument();
    expect(screen.queryByTestId("supplier-open-a1")).toBeNull();
  });
});
