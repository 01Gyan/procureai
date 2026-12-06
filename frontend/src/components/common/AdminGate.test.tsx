import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import AdminGate from "./AdminGate";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Mount AdminGate inside a MemoryRouter that defines all three landing
 *  routes an unauthorised / unauthenticated redirect could aim at:
 *    - the gated admin tree (/admin)
 *    - the business home (/) — where an authenticated but wrong-role
 *      caller is bounced
 *    - the unified login (/login) — where an unauthenticated caller
 *      is bounced
 */
function mount(initial = "/admin") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route
            path="/login"
            element={<div data-testid="admin-login-marker">login</div>}
          />
          <Route
            path="/"
            element={<div data-testid="business-home-marker">home</div>}
          />
          <Route
            element={
              <AdminGate>
                <div data-testid="admin-shell">admin shell</div>
              </AdminGate>
            }
          >
            <Route
              path="/admin"
              element={<div data-testid="admin-home">admin home</div>}
            />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function mockWhoami(body: unknown, status = 200): void {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const url = typeof input === "string" ? input : (input as URL).toString();
    if (url.endsWith("/auth/me"))
      return Promise.resolve(jsonResponse(status, body));
    return Promise.resolve(jsonResponse(404, {}));
  });
}

describe("<AdminGate />", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  // ---- 1. Access granted on strict role match -----------------------------

  it("renders children when role === 'platform_super_admin'", async () => {
    mockWhoami({
      username: "admin@example.com",
      csrf_token: "tok",
      shared_credential_warning: "",
      role: "platform_super_admin",
      organization_id: "11111111-1111-1111-1111-111111111111",
    });
    mount();
    expect(await screen.findByTestId("admin-shell")).toBeInTheDocument();
    expect(screen.queryByTestId("business-home-marker")).toBeNull();
    expect(screen.queryByTestId("admin-login-marker")).toBeNull();
  });

  it("renders children for an Admin (role === 'support_coordination_admin')", async () => {
    mockWhoami({
      username: "ops@example.com",
      csrf_token: "tok",
      shared_credential_warning: "",
      role: "support_coordination_admin",
      organization_id: "11111111-1111-1111-1111-111111111111",
    });
    mount();
    expect(await screen.findByTestId("admin-shell")).toBeInTheDocument();
    expect(screen.queryByTestId("business-home-marker")).toBeNull();
  });

  // ---- 2–8. Role rejections → redirect to business home ------------------

  it.each([
    ["buyer_owner_admin", "buyer_owner_admin"],
    ["supplier_owner_admin", "supplier_owner_admin"],
    ["missing role", undefined],
    ["null role", null],
    ["empty role", ""],
    ["trailing-whitespace role", "platform_super_admin "],
    ["unknown / malformed role", "PLATFORM_SUPER_ADMIN"],
  ])("denies access for %s", async (_label, role) => {
    mockWhoami({
      username: "someone@example.com",
      csrf_token: "tok",
      shared_credential_warning: "",
      // When role === undefined we intentionally omit the key to mimic
      // what the backend's response_model_exclude_none would do on V1.
      ...(role === undefined ? {} : { role }),
      organization_id: "22222222-2222-2222-2222-222222222222",
    });
    mount();
    expect(await screen.findByTestId("business-home-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-shell")).toBeNull();
    expect(screen.queryByTestId("admin-login-marker")).toBeNull();
  });

  // ---- 9. Unauthenticated → redirect to /login ----------------------------

  it("redirects to /login when /auth/me returns 401", async () => {
    mockWhoami({ detail: "authentication_required" }, 401);
    mount();
    expect(await screen.findByTestId("admin-login-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-shell")).toBeNull();
    expect(screen.queryByTestId("business-home-marker")).toBeNull();
  });

  // ---- 10. Loading state ---------------------------------------------------

  it("shows the loading pane while /auth/me is in flight", async () => {
    // fetch returns a promise that never resolves — keeps the query loading.
    vi.spyOn(globalThis, "fetch").mockImplementation(
      () => new Promise<Response>(() => { /* never resolves */ }),
    );
    mount();
    expect(screen.getByTestId("admin-gate-loading")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-shell")).toBeNull();
  });

  // ---- 11. /auth/me transport error → safe error pane --------------------

  it("renders an error pane when the /auth/me fetch rejects", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.reject(new TypeError("network down")),
    );
    mount();
    expect(await screen.findByTestId("admin-gate-error")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-shell")).toBeNull();
    // Must NOT silently route past the gate on transport error.
    expect(screen.queryByTestId("business-home-marker")).toBeNull();
    expect(screen.queryByTestId("admin-login-marker")).toBeNull();
  });

  // ---- 12. Role cannot be spoofed via localStorage / URL params ---------

  it("ignores role claims in localStorage, sessionStorage, and URL params", async () => {
    window.localStorage.setItem("role", "platform_super_admin");
    window.sessionStorage.setItem("role", "platform_super_admin");
    mockWhoami({
      username: "someone@example.com",
      csrf_token: "tok",
      shared_credential_warning: "",
      role: "buyer_owner_admin",
      organization_id: "33333333-3333-3333-3333-333333333333",
    });
    // URL carries a spoofed ?role= param.
    mount("/admin?role=platform_super_admin");
    expect(await screen.findByTestId("business-home-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-shell")).toBeNull();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });
});
