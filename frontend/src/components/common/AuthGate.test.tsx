import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import AuthGate from "./AuthGate";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mount(initial = "/dashboard") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route path="/login" element={<div data-testid="login-marker">login</div>} />
          <Route
            element={<AuthGate><div data-testid="shell">shell</div></AuthGate>}
          >
            <Route path="/dashboard" element={<div data-testid="dashboard">dashboard</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<AuthGate />", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("renders children when /auth/me returns 200 and captures the fresh CSRF token", async () => {
    const { setCsrfToken, getCsrfToken } = await import("@/lib/api");
    setCsrfToken(null);
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/me"))
        return Promise.resolve(jsonResponse(200, {
          username: "testuser", csrf_token: "tok-me", shared_credential_warning: "",
        }));
      return Promise.resolve(jsonResponse(404, {}));
    });
    mount();
    expect(await screen.findByTestId("shell")).toBeInTheDocument();
    expect(getCsrfToken()).toBe("tok-me");
  });

  it("redirects to /login when /auth/me returns 401", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/me"))
        return Promise.resolve(jsonResponse(401, { detail: "authentication_required" }));
      return Promise.resolve(jsonResponse(404, {}));
    });
    mount();
    expect(await screen.findByTestId("login-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("shell")).toBeNull();
  });
});
