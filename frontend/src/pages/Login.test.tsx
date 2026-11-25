import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router";

import Login from "./Login";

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
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<Login />", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("posts credentials, navigates to /dashboard on 200, captures CSRF token for subsequent unsafe requests", async () => {
    const { setCsrfToken, getCsrfToken } = await import("@/lib/api");
    setCsrfToken(null);
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/login") && init?.method === "POST") {
        return Promise.resolve(jsonResponse(200, { csrf_token: "tok-abc" }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-username"), "testuser");
    await user.type(screen.getByTestId("login-password"), "testpass");
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByTestId("dashboard-marker")).toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith("/auth/login"))).toBe(true);
    expect(getCsrfToken()).toBe("tok-abc");
  });

  it("shows 'Invalid credentials.' on 401 and stays on /login", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/login") && init?.method === "POST") {
        return Promise.resolve(jsonResponse(401, { detail: "invalid_credentials" }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${url}` }));
    });
    mount();
    const user = userEvent.setup();
    await user.type(screen.getByTestId("login-username"), "testuser");
    await user.type(screen.getByTestId("login-password"), "wrong");
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByText(/Invalid credentials/i)).toBeInTheDocument();
    expect(screen.queryByTestId("dashboard-marker")).toBeNull();
  });

  it("refuses to submit with an empty form", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(new Response(null, { status: 204 })),
    );
    mount();
    const user = userEvent.setup();
    await user.click(screen.getByTestId("login-submit"));
    expect(await screen.findByText(/Enter both username and password/)).toBeInTheDocument();
    expect(spy).not.toHaveBeenCalled();
  });
});
