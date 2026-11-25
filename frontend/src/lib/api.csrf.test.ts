import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

import {
  apiRequest,
  login,
  logout,
  whoami,
  setCsrfToken,
  getCsrfToken,
  SESSION_EXPIRED_EVENT,
} from "./api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function emptyResponse(status: number): Response {
  return new Response(null, { status });
}

describe("CSRF token propagation (in-memory, cross-origin-safe)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
    // Nothing in jsdom's document.cookie: isolate from the cookie fallback.
    Object.defineProperty(document, "cookie", {
      configurable: true,
      get: () => "",
      set: () => {},
    });
  });
  afterEach(() => vi.restoreAllMocks());

  it("captures csrf_token from /auth/login response body", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/login"))
        return Promise.resolve(jsonResponse(200, { csrf_token: "login-tok" }));
      return Promise.resolve(jsonResponse(404, {}));
    });
    await login("u", "p");
    expect(getCsrfToken()).toBe("login-tok");
  });

  it("captures csrf_token from /auth/me response body", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/auth/me"))
        return Promise.resolve(jsonResponse(200, {
          username: "u", csrf_token: "me-tok", shared_credential_warning: "",
        }));
      return Promise.resolve(jsonResponse(404, {}));
    });
    await whoami();
    expect(getCsrfToken()).toBe("me-tok");
  });

  it("attaches X-CSRF-Token on POST from the in-memory token", async () => {
    setCsrfToken("in-memory-tok");
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(201, { id: "x" })),
    );
    await apiRequest("/projects", { method: "POST", json: { name: "x" } });
    const headers = (spy.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("in-memory-tok");
  });

  it("does not attach X-CSRF-Token on GET (safe method)", async () => {
    setCsrfToken("in-memory-tok");
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, [])),
    );
    await apiRequest("/projects", { method: "GET" });
    const headers = (spy.mock.calls[0][1] as RequestInit).headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBeUndefined();
  });

  it("clears the in-memory token on logout", async () => {
    setCsrfToken("will-be-cleared");
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(emptyResponse(204)),
    );
    await logout();
    expect(getCsrfToken()).toBeNull();
  });

  it("clears the in-memory token on a protected 401 and fires SESSION_EXPIRED", async () => {
    setCsrfToken("will-be-cleared-by-401");
    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(401, { detail: "authentication_required" })),
    );
    await expect(apiRequest("/projects", { method: "GET" })).rejects.toThrow();
    expect(getCsrfToken()).toBeNull();
    expect(expired).toHaveBeenCalled();
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  });

  it("does NOT clear the in-memory token on /auth/me 401 (first-load probe)", async () => {
    setCsrfToken("should-survive-auth-probe");
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(401, { detail: "authentication_required" })),
    );
    await expect(apiRequest("/auth/me", { method: "GET" })).rejects.toThrow();
    expect(getCsrfToken()).toBe("should-survive-auth-probe");
  });
});
