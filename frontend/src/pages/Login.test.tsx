import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import Login from "./Login";

const ORG_A = "11111111-2222-3333-4444-555555555555";
const ORG_B = "22222222-3333-4444-5555-666666666666";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/dashboard" element={<div data-testid="dashboard-marker">dashboard</div>} />
          <Route path="/admin" element={<div data-testid="admin-marker">admin</div>} />
          <Route path="/supplier" element={<div data-testid="supplier-marker">supplier</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<Login /> — Phase 3.6h (no Organization ID)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("posts email+password to /auth/login/org and signs in on single-membership", async () => {
    const { setCsrfToken, getCsrfToken } = await import("@/lib/api");
    setCsrfToken(null);
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push({ url, init });
      if (url.endsWith("/auth/login/org") && init?.method === "POST") {
        return Promise.resolve(jsonResponse(200, { csrf_token: "tok-v2", select: false }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-email"), "buyer@example.com");
    await user.type(screen.getByTestId("login-password"), "s3cret!");
    await user.selectOptions(screen.getByTestId("login-role"), "buyer");
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId("dashboard-marker")).toBeInTheDocument();
    const v2 = calls.find((c) => c.url.endsWith("/auth/login/org"));
    expect(v2).toBeTruthy();
    const body = JSON.parse(String(v2!.init!.body));
    expect(body).toEqual({ email: "buyer@example.com", password: "s3cret!", role_group: "buyer" });
    // Never hits the legacy V1 route.
    expect(calls.some((c) => c.url.endsWith("/auth/login"))).toBe(false);
    expect(getCsrfToken()).toBe("tok-v2");
  });

  it("shows picker on multi-membership and re-posts with chosen org", async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push({ url, init });
      if (url.endsWith("/auth/login/org") && init?.method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        if (!body.organization_id) {
          return Promise.resolve(jsonResponse(200, {
            select: true,
            csrf_token: null,
            memberships: [
              { organization_id: ORG_A, organization_name: "Buyer Co",
                organization_kind: "buyer", role: "procurement_officer" },
              { organization_id: ORG_B, organization_name: "Supplier Co",
                organization_kind: "supplier", role: "supplier_quotation_user" },
            ],
          }));
        }
        return Promise.resolve(jsonResponse(200, { csrf_token: "tok-v2", select: false }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-email"), "both@example.com");
    await user.type(screen.getByTestId("login-password"), "s3cret!");
    await user.selectOptions(screen.getByTestId("login-role"), "buyer");
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId("login-picker")).toBeInTheDocument();
    await user.click(screen.getByTestId(`login-picker-org-${ORG_A}`));
    expect(await screen.findByTestId("dashboard-marker")).toBeInTheDocument();
    // Last call carried the chosen org.
    const posts = calls.filter((c) => c.url.endsWith("/auth/login/org"));
    expect(posts.length).toBe(2);
    expect(JSON.parse(String(posts[1].init!.body))).toEqual({
      email: "both@example.com",
      password: "s3cret!",
      organization_id: ORG_A,
      role_group: "buyer",
    });
  });

  it("surfaces an error on 401 and stays on /login", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/login/org") && init?.method === "POST") {
        return Promise.resolve(jsonResponse(401, { detail: "invalid_credentials" }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-email"), "buyer@example.com");
    await user.type(screen.getByTestId("login-password"), "wrong");
    await user.selectOptions(screen.getByTestId("login-role"), "buyer");
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByText(/Invalid email or password/i)).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-marker")).toBeNull();
  });

  it("refuses to submit with missing fields and never posts a login", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(new Response(null, { status: 204 })),
    );
    mount();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("login-submit"));
    expect(
      await screen.findByText(/Enter email and password/i),
    ).toBeInTheDocument();
    // Only the "already signed in?" /auth/me probe may run; never a login POST.
    expect(spy.mock.calls.some(([input]) => String(input).endsWith("/auth/login/org"))).toBe(false);
  });

  it.each([
    ["platform_super_admin", "super_admin", "admin-marker"],
    ["support_coordination_admin", "admin", "admin-marker"],
    ["supplier_owner_admin", "supplier", "supplier-marker"],
    ["supplier_quotation_user", "supplier", "supplier-marker"],
    ["buyer_owner_admin", "buyer", "dashboard-marker"],
    ["procurement_officer", "buyer", "dashboard-marker"],
    ["buyer_approver", "buyer", "dashboard-marker"],
  ])("after sign-in, role %s (chosen as %s) opens its own workspace (role read from /auth/me)", async (role, group, marker) => {
    let signedIn = false;
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push({ url, init });
      if (url.endsWith("/auth/login/org") && init?.method === "POST") {
        signedIn = true;
        return Promise.resolve(jsonResponse(200, { csrf_token: "tok-v2", select: false }));
      }
      if (url.endsWith("/auth/me")) {
        return Promise.resolve(signedIn
          ? jsonResponse(200, { username: "u@example.com", csrf_token: "tok-v2",
              shared_credential_warning: "", role, organization_id: ORG_A })
          : jsonResponse(401, { detail: "authentication_required" }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(await screen.findByTestId("login-email"), "u@example.com");
    await user.type(screen.getByTestId("login-password"), "s3cret!");
    await user.selectOptions(screen.getByTestId("login-role"), group);
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId(marker)).toBeInTheDocument();
    // Only the chosen role GROUP is sent — never a role, org id or other claim.
    const post = calls.find((c) => c.url.endsWith("/auth/login/org"));
    expect(JSON.parse(String(post!.init!.body))).toEqual({ email: "u@example.com", password: "s3cret!", role_group: group });
  });

  it("rejects a malformed email before calling the server", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(401, {})),
    );
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-email"), "not-an-email");
    await user.type(screen.getByTestId("login-password"), "s3cret!");
    spy.mockClear();
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByText(/Enter a valid email address/i)).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });

  it("offers exactly the four roles and requires one", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(401, {})),
    );
    mount();
    const select = screen.getByTestId("login-role") as HTMLSelectElement;
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(
      ["Select role…", "Super Admin", "Admin", "Buyer", "Supplier"],
    );
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-email"), "u@example.com");
    await user.type(screen.getByTestId("login-password"), "s3cret!");
    spy.mockClear();
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByText(/Select the role you are signing in as/i)).toBeInTheDocument();
    expect(spy.mock.calls.some(([input]) => String(input).endsWith("/auth/login/org"))).toBe(false);
  });

  it.each(["super_admin", "admin", "buyer", "supplier"])(
    "shows a clear role error when the backend refuses role %s (403) and stays on /login",
    async (group) => {
      vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
        const url = typeof input === "string" ? input : (input as URL).toString();
        if (url.endsWith("/auth/login/org") && init?.method === "POST") {
          return Promise.resolve(jsonResponse(403, { detail: "role_not_authorized" }));
        }
        return Promise.resolve(jsonResponse(401, { detail: "authentication_required" }));
      });
      mount();
      const user = userEvent.setup();
      await user.type(screen.getByTestId("login-email"), "u@example.com");
      await user.type(screen.getByTestId("login-password"), "s3cret!");
      await user.selectOptions(screen.getByTestId("login-role"), group);
      await user.click(screen.getByTestId("login-submit"));
      expect(await screen.findByText(/not authorized to sign in as/i)).toBeInTheDocument();
      expect(screen.getByTestId("login-email")).toBeInTheDocument();
      expect(screen.queryByTestId("admin-marker")).toBeNull();
      expect(screen.queryByTestId("dashboard-marker")).toBeNull();
      expect(screen.queryByTestId("supplier-marker")).toBeNull();
    },
  );

  it("exposes a visible 'New here? Register' link", () => {
    mount();
    const link = screen.getByTestId("login-register-link");
    expect(link).toBeInTheDocument();
    expect(link.getAttribute("href")).toBe("/register");
  });
});
