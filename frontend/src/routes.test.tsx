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

  it("renders AdminLogin at /admin/login without requiring a session", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () =>
        jsonResponse(200, { organization_id: ORG_ID }),
      // Deliberately no /auth/me handler — the public route must not probe it.
    });
    mount("/admin/login");
    expect(await screen.findByTestId("admin-login-email")).toBeInTheDocument();
    expect(screen.getByTestId("admin-login-password")).toBeInTheDocument();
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

  // ---- 3. Unauthenticated /admin → /admin/login ------------------------

  it("redirects unauthenticated /admin to /admin/login", async () => {
    wireFetch({
      "GET /auth/me": () =>
        jsonResponse(401, { detail: "authentication_required" }),
      // The redirect lands on AdminLogin which immediately fetches org id.
      "GET /auth/platform-org-id": () =>
        jsonResponse(200, { organization_id: ORG_ID }),
    });
    mount("/admin");
    expect(await screen.findByTestId("admin-login-email")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-home-root")).toBeNull();
  });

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

  it("renders the business Login page at /login unchanged", async () => {
    // No session needed; Login is public.
    wireFetch({});
    mount("/login");
    expect(await screen.findByTestId("login-username")).toBeInTheDocument();
    expect(screen.getByTestId("login-password")).toBeInTheDocument();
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
