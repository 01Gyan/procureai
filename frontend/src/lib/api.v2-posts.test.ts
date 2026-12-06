/**
 * Phase 3.6e-06B: prove the three business POSTs migrated to V2 tenant
 * auth on the backend (POST /projects, /documents, /suppliers) use the
 * V2 session established by loginOrg() — same CSRF header, same
 * credentials:"include", no retry under /auth/login (V1).
 */
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

import {
  ApiError,
  createProject,
  createSupplier,
  loginOrg,
  setCsrfToken,
  uploadDocument,
} from "./api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const ORG_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";

async function establishV2Session(token: string): Promise<void> {
  vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
    Promise.resolve(jsonResponse(200, { csrf_token: token })),
  );
  await loginOrg("buyer@example.com", "pw", ORG_ID);
}

describe("V2-migrated POSTs carry the V2 CSRF + cookies", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
  });
  afterEach(() => vi.restoreAllMocks());

  it("POST /projects attaches V2 CSRF and credentials:'include'", async () => {
    await establishV2Session("v2-csrf");
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(201, { id: "p1", name: "x" })),
    );

    await createProject({ name: "x" });

    const [url, init] = spy.mock.calls[0];
    expect(String(url)).toMatch(/\/projects$/);
    const headers = (init as RequestInit).headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("v2-csrf");
    expect((init as RequestInit).credentials).toBe("include");
    expect((init as RequestInit).method).toBe("POST");
  });

  it("POST /documents (multipart) attaches V2 CSRF and credentials:'include'", async () => {
    await establishV2Session("v2-csrf-doc");
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(201, { id: "d1" })),
    );

    const file = new File([new Uint8Array([1, 2, 3])], "boq.pdf", {
      type: "application/pdf",
    });
    await uploadDocument({ project_id: "p1", type: "boq", file });

    const [url, init] = spy.mock.calls[0];
    expect(String(url)).toMatch(/\/documents$/);
    const headers = (init as RequestInit).headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("v2-csrf-doc");
    expect((init as RequestInit).credentials).toBe("include");
    // multipart: Content-Type must NOT be set (fetch injects its own boundary).
    expect(headers["Content-Type"]).toBeUndefined();
    // Body is the FormData object itself.
    expect((init as RequestInit).body).toBeInstanceOf(FormData);
  });

  it("POST /suppliers attaches V2 CSRF and credentials:'include'", async () => {
    await establishV2Session("v2-csrf-sup");
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(201, { id: "s1", name: "Acme" })),
    );

    await createSupplier({ name: "Acme" });

    const [url, init] = spy.mock.calls[0];
    expect(String(url)).toMatch(/\/suppliers$/);
    const headers = (init as RequestInit).headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("v2-csrf-sup");
    expect((init as RequestInit).credentials).toBe("include");
  });

  it("an expired V2 session (401) clears CSRF and fires SESSION_EXPIRED — no silent V1 fallback", async () => {
    await establishV2Session("v2-will-expire");
    const { getCsrfToken, SESSION_EXPIRED_EVENT } = await import("./api");
    expect(getCsrfToken()).toBe("v2-will-expire");

    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(401, { detail: "authentication_required" })),
    );

    await expect(createProject({ name: "x" })).rejects.toBeInstanceOf(ApiError);

    // CSRF cleared, session-expired fired.
    expect(getCsrfToken()).toBeNull();
    expect(expired).toHaveBeenCalled();
    // No silent fallback: only the one /projects call, not a V1 /auth/login.
    expect(spy.mock.calls.length).toBe(1);
    expect(spy.mock.calls.every(([u]) => !String(u).endsWith("/auth/login"))).toBe(true);
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  });
});
