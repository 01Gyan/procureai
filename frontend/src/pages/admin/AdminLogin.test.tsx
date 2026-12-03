import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import AdminLogin from "./AdminLogin";

const ORG_ID = "11111111-1111-1111-1111-111111111111";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Scripted fetch mock.
 *
 * Keys on URL + method so a test can wire each endpoint to a different
 * response. Any unmatched call throws a hard assertion so a test can
 * never silently depend on an unmocked endpoint.
 */
type Script = Record<string, (init?: RequestInit) => Response | Promise<Response>>;

function wireFetch(script: Script): ReturnType<typeof vi.spyOn> {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : (input as URL).toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const key = `${method} ${url.split("?")[0].replace(/^https?:\/\/[^/]+/, "")}`;
    const handler = script[key];
    if (!handler) {
      throw new Error(`Unmocked ${key}`);
    }
    return Promise.resolve(handler(init));
  });
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/admin/login"]}>
        <Routes>
          <Route path="/admin/login" element={<AdminLogin />} />
          <Route
            path="/admin"
            element={<div data-testid="admin-home-marker">admin home</div>}
          />
          <Route
            path="/"
            element={<div data-testid="business-home-marker">home</div>}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function typeCreds(email = "admin@example.com", pw = "s3cret") {
  const user = userEvent.setup();
  await user.type(screen.getByTestId("admin-login-email"), email);
  await user.type(screen.getByTestId("admin-login-password"), pw);
  return user;
}

describe("<AdminLogin />", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  // ---- 1. Platform organisation ID loads successfully -------------------

  it("loads the platform organisation id on mount and enables the submit button", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
    });
    mount();
    const btn = await screen.findByTestId("admin-login-submit");
    await waitFor(() => expect(btn).not.toBeDisabled());
  });

  // ---- 2. Platform organisation ID failure → disabled form + error -----

  it("shows a safe error and keeps the submit disabled when org-id 503", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(503, { detail: "platform_organization_unavailable" }),
    });
    mount();
    expect(
      await screen.findByText("Platform Admin is not available right now."),
    ).toBeInTheDocument();
    expect(screen.getByTestId("admin-login-submit")).toBeDisabled();
  });

  // ---- 3. Empty email / password validation blocks submit --------------

  it("rejects submission when email or password is empty and does not call login/org", async () => {
    const spy = wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
    });
    mount();
    const btn = await screen.findByTestId("admin-login-submit");
    await waitFor(() => expect(btn).not.toBeDisabled());
    const user = userEvent.setup();
    await user.click(btn);
    expect(await screen.findByText("Enter both email and password.")).toBeInTheDocument();
    const loginAttempts = spy.mock.calls.filter((c) => {
      const url = typeof c[0] === "string" ? c[0] : (c[0] as URL).toString();
      return url.includes("/auth/login/org");
    });
    expect(loginAttempts).toHaveLength(0);
  });

  // ---- 4 + 5 + 6. Happy path: correct sequence + navigation -----------

  it("POSTs login/org with the resolved org_id, verifies /auth/me, and navigates to /admin", async () => {
    const calls: string[] = [];
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const key = `${method} ${url.split("?")[0].replace(/^https?:\/\/[^/]+/, "")}`;
      calls.push(key);
      if (key === "GET /auth/platform-org-id")
        return Promise.resolve(jsonResponse(200, { organization_id: ORG_ID }));
      if (key === "POST /auth/login/org") {
        const body = JSON.parse((init?.body as string) ?? "{}");
        expect(body).toEqual({
          email: "admin@example.com",
          password: "s3cret",
          organization_id: ORG_ID,
        });
        return Promise.resolve(jsonResponse(200, { csrf_token: "v2-tok" }));
      }
      if (key === "GET /auth/me")
        return Promise.resolve(jsonResponse(200, {
          username: "admin@example.com",
          csrf_token: "v2-tok",
          shared_credential_warning: "",
          role: "platform_super_admin",
          organization_id: ORG_ID,
        }));
      throw new Error(`Unmocked ${key}`);
    });

    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));

    expect(await screen.findByTestId("admin-home-marker")).toBeInTheDocument();
    // Strict sequence: platform-org-id → login/org → /auth/me.
    expect(calls).toEqual([
      "GET /auth/platform-org-id",
      "POST /auth/login/org",
      "GET /auth/me",
    ]);
    spy.mockRestore();
  });

  // ---- 7–10. Wrong-role branches: stay, show error, call logout -----

  it.each([
    ["buyer_owner_admin", "buyer_owner_admin"],
    ["supplier_owner_admin", "supplier_owner_admin"],
    ["missing role", undefined],
    ["null role", null],
    ["trailing-whitespace role", "platform_super_admin "],
  ])("rejects login when whoami returns role=%s (logs out, no navigation)", async (_label, role) => {
    const script: Script = {
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
      "POST /auth/login/org": () => jsonResponse(200, { csrf_token: "v2-tok" }),
      "GET /auth/me": () => jsonResponse(200, {
        username: "someone@example.com",
        csrf_token: "v2-tok",
        shared_credential_warning: "",
        ...(role === undefined ? {} : { role }),
        organization_id: ORG_ID,
      }),
      "POST /auth/logout": () => jsonResponse(204, null),
    };
    const spy = wireFetch(script);

    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));

    expect(
      await screen.findByText(
        "This account is not authorized for the Platform Admin workspace.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("admin-home-marker")).toBeNull();
    // logout was called on the wrong-role branch.
    const logoutCalls = spy.mock.calls.filter((c) => {
      const url = typeof c[0] === "string" ? c[0] : (c[0] as URL).toString();
      return url.includes("/auth/logout");
    });
    expect(logoutCalls.length).toBeGreaterThanOrEqual(1);
  });

  // ---- 11. 401 — invalid credentials ------------------------------------

  it("shows 'Invalid credentials.' on 401 and does not navigate", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
      "POST /auth/login/org": () => jsonResponse(401, { detail: "invalid_credentials" }),
    });
    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds("admin@example.com", "wrong");
    await user.click(screen.getByTestId("admin-login-submit"));
    expect(await screen.findByText("Invalid credentials.")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-home-marker")).toBeNull();
  });

  // ---- 12. 429 — rate limit --------------------------------------------

  it("shows 'Too many attempts.' on 429", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
      "POST /auth/login/org": () => jsonResponse(429, { detail: "too_many_attempts" }),
    });
    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));
    expect(
      await screen.findByText("Too many attempts. Please try again later."),
    ).toBeInTheDocument();
  });

  // ---- 13. 503 on the org-id lookup (already covered by test 2) --------
  //     Extra: 503 on the login/org POST surfaces the same safe message.

  it("shows 'Platform Admin is not available right now.' on 503 at login", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
      "POST /auth/login/org": () => jsonResponse(503, { detail: "service_unavailable" }),
    });
    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));
    expect(
      await screen.findByText("Platform Admin is not available right now."),
    ).toBeInTheDocument();
  });

  // ---- 14. Network / transport failure ---------------------------------

  it("shows a safe message when /auth/login/org fetch rejects", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/platform-org-id"))
        return Promise.resolve(jsonResponse(200, { organization_id: ORG_ID }));
      // Everything else is a transport failure.
      return Promise.reject(new TypeError("network down"));
    });
    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));
    expect(
      await screen.findByText(
        "Unable to reach the server. Please check your connection.",
      ),
    ).toBeInTheDocument();
  });

  // ---- 15. No password / token in storage -----------------------------

  it("never writes password, email, or session token to local/session storage", async () => {
    wireFetch({
      "GET /auth/platform-org-id": () => jsonResponse(200, { organization_id: ORG_ID }),
      "POST /auth/login/org": () => jsonResponse(200, { csrf_token: "v2-tok" }),
      "GET /auth/me": () => jsonResponse(200, {
        username: "admin@example.com",
        csrf_token: "v2-tok",
        shared_credential_warning: "",
        role: "platform_super_admin",
        organization_id: ORG_ID,
      }),
    });
    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();
    await user.click(screen.getByTestId("admin-login-submit"));
    await screen.findByTestId("admin-home-marker");

    const probes = ["s3cret", "v2-tok", "admin@example.com", ORG_ID];
    for (let i = 0; i < window.localStorage.length; i++) {
      const k = window.localStorage.key(i)!;
      for (const p of probes) {
        expect(window.localStorage.getItem(k)).not.toBe(p);
      }
    }
    for (let i = 0; i < window.sessionStorage.length; i++) {
      const k = window.sessionStorage.key(i)!;
      for (const p of probes) {
        expect(window.sessionStorage.getItem(k)).not.toBe(p);
      }
    }
  });

  // ---- 16. Duplicate submission prevention -----------------------------

  it("disables the submit button while in flight (no duplicate login POSTs)", async () => {
    let releaseLogin: (r: Response) => void = () => { /* set below */ };
    const loginPromise = new Promise<Response>((res) => { releaseLogin = res; });
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/platform-org-id"))
        return Promise.resolve(jsonResponse(200, { organization_id: ORG_ID }));
      if (url.endsWith("/auth/login/org"))
        return loginPromise;             // never resolves until released
      if (url.endsWith("/auth/me"))
        return Promise.resolve(jsonResponse(200, {
          username: "admin@example.com",
          csrf_token: "v2-tok",
          shared_credential_warning: "",
          role: "platform_super_admin",
          organization_id: ORG_ID,
        }));
      throw new Error(`Unmocked ${url}`);
    });

    mount();
    await waitFor(() => expect(screen.getByTestId("admin-login-submit")).not.toBeDisabled());
    const user = await typeCreds();

    // First click starts the in-flight loginOrg.
    await user.click(screen.getByTestId("admin-login-submit"));
    const btn = screen.getByTestId("admin-login-submit");
    await waitFor(() => expect(btn).toBeDisabled());
    expect(btn.textContent?.trim()).toBe("Signing in…");

    // Second click while disabled must not fire a second login POST.
    await user.click(btn);
    const loginCalls = spy.mock.calls.filter((c) => {
      const url = typeof c[0] === "string" ? c[0] : (c[0] as URL).toString();
      return url.endsWith("/auth/login/org");
    });
    expect(loginCalls).toHaveLength(1);

    // Release so the test teardown does not leak an open promise.
    releaseLogin(jsonResponse(200, { csrf_token: "v2-tok" }));
    await screen.findByTestId("admin-home-marker");
  });
});
