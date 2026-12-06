import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import AppRoutes from "./routes";

const ORG_ID = "11111111-1111-1111-1111-111111111111";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Mount AppRoutes at a given URL inside a fresh QueryClient. */
function mount(initial: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initial]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Scripted fetch mock: dispatch by `${METHOD} ${pathname}`. Unmatched
 *  calls return a sensible default so one test does not need to enumerate
 *  every incidental endpoint the business shell might probe. */
type Script = Record<
  string,
  (init?: RequestInit) => Response | Promise<Response>
>;

function wireFetch(script: Script, fallback = jsonResponse(404, {})): void {
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : (input as URL).toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const key = `${method} ${url.split("?")[0].replace(/^https?:\/\/[^/]+/, "")}`;
    const handler = script[key];
    if (handler) return Promise.resolve(handler(init));
    return Promise.resolve(fallback);
  });
}

describe("<AppRoutes /> — Platform Admin integration", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  // ---- 1. /admin/login renders AdminLogin publicly ----------------------

  it("redirects the old /admin/login URL to the unified /login page", async () => {
    wireFetch({ "GET /auth/me": () => jsonResponse(401, { detail: "authentication_required" }) });
    mount("/admin/login");
    expect(await screen.findByTestId("login-email")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-login-email")).toBeNull();
  });

  // ---- 2. /admin renders AdminHome for platform_super_admin -----------

  it("renders AdminHome at /admin when whoami returns role=platform_super_admin", async () => {
    wireFetch({
      "GET /auth/me": () =>
        jsonResponse(200, {
          username: "admin@example.com",
          csrf_token: "tok",
          shared_credential_warning: "",
          role: "platform_super_admin",
          organization_id: ORG_ID,
        }),
    });
    mount("/admin");
    expect(
      await screen.findByTestId("admin-home-root"),
    ).toBeInTheDocument();
  });

  // ---- 3. Unauthenticated /admin → /login -------------------------------

  it.each(["/admin", "/admin/users", "/admin/organizations", "/admin/registrations", "/admin/invitations"])(
    "redirects unauthenticated %s to the unified /login",
    async (path) => {
      wireFetch({
        "GET /auth/me": () =>
          jsonResponse(401, { detail: "authentication_required" }),
      });
      mount(path);
      expect(await screen.findByTestId("login-email")).toBeInTheDocument();
      expect(screen.queryByTestId("admin-home-root")).toBeNull();
    },
  );

  // ---- 4–6. Wrong-role / malformed-role denied --------------------------

  it.each([
    ["buyer_owner_admin", "buyer_owner_admin"],
    ["supplier_owner_admin", "supplier_owner_admin"],
    ["missing role", undefined],
    ["null role", null],
    ["malformed role", "PLATFORM_SUPER_ADMIN"],
  ])(
    "denies /admin when whoami returns role=%s",
    async (_label, role) => {
      wireFetch({
        "GET /auth/me": () =>
          jsonResponse(200, {
            username: "someone@example.com",
            csrf_token: "tok",
            shared_credential_warning: "",
            ...(role === undefined ? {} : { role }),
            organization_id: ORG_ID,
          }),
        // AdminGate's denial path lands on /, which inside the business
        // AuthGate re-reads /auth/me (same cache); the re-read returns
        // the same V1-ish body, AuthGate allows, then / → /dashboard
        // → AppShell mounts. All downstream GETs can safely 404.
      }, jsonResponse(200, []));
      mount("/admin");
      // AdminHome must not render.
      expect(
        await screen.findByText(/.+/),
      ).toBeInTheDocument();                                 // something loads
      expect(screen.queryByTestId("admin-home-root")).toBeNull();
      expect(screen.queryByTestId("admin-login-email")).toBeNull();
    },
  );

  // ---- 7. Existing business route still renders -----------------------

  it("renders the business Login page at /login (email + password; no org-id field)", async () => {
    // No session needed; Login is public.
    wireFetch({});
    mount("/login");
    expect(await screen.findByTestId("login-email")).toBeInTheDocument();
    expect(screen.getByTestId("login-password")).toBeInTheDocument();
    // Phase 3.6h removed the Organization ID input.
    expect(screen.queryByTestId("login-org-id")).toBeNull();
    // And exposes a visible "Create account" link.
    expect(screen.getByTestId("login-register-link")).toBeInTheDocument();
  });

  it("renders the public Register page at /register", async () => {
    wireFetch({});
    mount("/register");
    expect(await screen.findByTestId("register-root")).toBeInTheDocument();
    expect(screen.getByTestId("register-kind")).toBeInTheDocument();
    expect(screen.getByTestId("register-submit")).toBeInTheDocument();
  });

  // ---- 8. Unknown routes still reach NotFound -------------------------

  it("routes an unknown authenticated URL to the existing NotFound page", async () => {
    wireFetch({
      "GET /auth/me": () =>
        jsonResponse(200, {
          username: "testuser1",
          csrf_token: "tok",
          shared_credential_warning: "",
          // V1 session — business AuthGate accepts.
        }),
    }, jsonResponse(200, []));
    mount("/definitely-not-a-real-path");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

describe("<AppRoutes /> — role-based workspaces (unified login)", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  function session(role: string | null) {
    return () =>
      jsonResponse(200, {
        username: "user@example.com",
        csrf_token: "tok",
        shared_credential_warning: "",
        role,
        organization_id: ORG_ID,
      });
  }

  it("sends a supplier session away from the buyer workspace to /supplier", async () => {
    wireFetch({ "GET /auth/me": session("supplier_quotation_user") }, jsonResponse(200, []));
    mount("/dashboard");
    expect(await screen.findByTestId("supplier-home-root")).toBeInTheDocument();
  });

  it("sends a buyer session away from /supplier to the buyer dashboard", async () => {
    wireFetch({ "GET /auth/me": session("procurement_officer") }, jsonResponse(200, []));
    mount("/supplier");
    expect(await screen.findByText(/.+/)).toBeInTheDocument();
    expect(screen.queryByTestId("supplier-home-root")).toBeNull();
  });

  it("sends a Platform Admin session from the buyer workspace to /admin", async () => {
    wireFetch({ "GET /auth/me": session("platform_super_admin") }, jsonResponse(200, {}));
    mount("/projects");
    expect(await screen.findByTestId("admin-home-root")).toBeInTheDocument();
  });

  it("admits an Admin (support_coordination_admin) to /admin", async () => {
    wireFetch({ "GET /auth/me": session("support_coordination_admin") }, jsonResponse(200, {}));
    mount("/admin");
    expect(await screen.findByTestId("admin-home-root")).toBeInTheDocument();
    expect(await screen.findByText("PLATFORM ADMIN · ADMIN")).toBeInTheDocument();
  });

  it("shows user-management actions to Super Admin only", async () => {
    const usersPage = () =>
      jsonResponse(200, {
        items: [{ id: "u1", email: "x@example.com", status: "active", created_at: "2026-01-01T00:00:00Z", memberships: [] }],
        total: 1, page: 1, page_size: 25, total_pages: 1,
      });
    wireFetch({ "GET /auth/me": session("platform_super_admin"), "GET /admin/users": usersPage },
      jsonResponse(200, { items: [], total: 0, page: 1, page_size: 100, total_pages: 0 }));
    const superView = mount("/admin/users");
    expect(await screen.findByTestId("admin-users-new")).toBeInTheDocument();
    expect(await screen.findByTestId("admin-user-edit-u1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Projects" })).toHaveAttribute("href", "/admin/projects");
    superView.unmount();
    vi.restoreAllMocks();

    wireFetch({ "GET /auth/me": session("support_coordination_admin"), "GET /admin/users": usersPage },
      jsonResponse(200, { items: [], total: 0, page: 1, page_size: 100, total_pages: 0 }));
    // Admin may not see the user directory (emails): /admin/users redirects to the overview.
    mount("/admin/users");
    expect(await screen.findByTestId("admin-home-root")).toBeInTheDocument();
    expect(screen.queryByText("x@example.com")).toBeNull();
    expect(screen.queryByTestId("admin-users-new")).toBeNull();
    expect(screen.queryByRole("link", { name: "Users" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Projects" })).toBeNull();
    expect(screen.getByRole("link", { name: "Invitations" })).toBeInTheDocument();
  });

  it("keeps Admin out of platform audit and settings", async () => {
    for (const path of ["/admin/audit", "/admin/settings", "/admin/projects", "/admin/projects/p1"]) {
      vi.restoreAllMocks();
      wireFetch({ "GET /auth/me": session("support_coordination_admin") }, jsonResponse(200, {}));
      const view = mount(path);
      expect(await screen.findByTestId("admin-home-root")).toBeInTheDocument();
      expect(screen.queryByTestId("admin-audit-root")).toBeNull();
      expect(screen.queryByTestId("admin-settings-root")).toBeNull();
      view.unmount();
    }
  });

  it.each(["buyer_owner_admin", "supplier_owner_admin"])(
    "keeps %s out of every admin route",
    async (role) => {
      for (const path of ["/admin", "/admin/users", "/admin/organizations", "/admin/registrations", "/admin/invitations"]) {
        vi.restoreAllMocks();
        wireFetch({ "GET /auth/me": session(role) }, jsonResponse(200, []));
        const view = mount(path);
        expect(await screen.findByText(/.+/)).toBeInTheDocument();
        expect(screen.queryByTestId("admin-home-root")).toBeNull();
        expect(screen.queryByTestId("admin-users-root")).toBeNull();
        view.unmount();
      }
    },
  );

  it("redirects unauthenticated /supplier to /login", async () => {
    wireFetch({ "GET /auth/me": () => jsonResponse(401, { detail: "authentication_required" }) });
    mount("/supplier");
    expect(await screen.findByTestId("login-email")).toBeInTheDocument();
  });

  it("does not show the login form to someone already signed in", async () => {
    wireFetch({ "GET /auth/me": session("supplier_owner_admin") }, jsonResponse(200, []));
    mount("/login");
    expect(await screen.findByTestId("supplier-home-root")).toBeInTheDocument();
    expect(screen.queryByTestId("login-email")).toBeNull();
  });

  it("serves /register/submitted publicly with the approval explanation", async () => {
    wireFetch({});
    mount("/register/submitted");
    expect(await screen.findByTestId("register-submitted-root")).toBeInTheDocument();
    expect(screen.getByText(/approval required/i)).toBeInTheDocument();
  });

  it("opens /invitations/:token publicly and explains an invalid, expired or used link", async () => {
    wireFetch({
      "GET /register/invitations/bad-token": () => jsonResponse(404, { detail: "invitation_not_found" }),
    });
    mount("/invitations/bad-token");
    expect(await screen.findByText(/invalid, has expired, or has already been used/i)).toBeInTheDocument();
    expect(screen.getByTestId("invite-login-link").getAttribute("href")).toBe("/login");
  });
});
