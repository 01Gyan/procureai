import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";

import {
  ApiError,
  getPlatformOrgId,
  loginOrg,
  setCsrfToken,
  getCsrfToken,
  whoami,
  type WhoAmI,
} from "./api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Snapshot localStorage + sessionStorage before each test so case 9 can
 * prove the auth client never writes to either. */
function storageKeys(): { local: string[]; session: string[] } {
  return {
    local: Object.keys(window.localStorage),
    session: Object.keys(window.sessionStorage),
  };
}

describe("Platform Admin API (Phase 3.6a Step 4)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
    window.localStorage.clear();
    window.sessionStorage.clear();
  });
  afterEach(() => vi.restoreAllMocks());

  // ---- 1. getPlatformOrgId happy path -----------------------------------

  it("getPlatformOrgId returns the organization_id on 200", async () => {
    const orgId = "11111111-1111-1111-1111-111111111111";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      expect(url).toMatch(/\/auth\/platform-org-id$/);
      return Promise.resolve(jsonResponse(200, { organization_id: orgId }));
    });

    const resp = await getPlatformOrgId();
    expect(resp).toEqual({ organization_id: orgId });
  });

  // ---- 2. getPlatformOrgId error handling -------------------------------

  it("getPlatformOrgId surfaces 503 and 429 as ApiError consistently", async () => {
    // 503 — zero / multiple platform orgs.
    vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
      Promise.resolve(
        jsonResponse(503, { detail: "platform_organization_unavailable" }),
      ),
    );
    await expect(getPlatformOrgId()).rejects.toBeInstanceOf(ApiError);

    // 429 — rate limit.
    vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
      Promise.resolve(jsonResponse(429, { detail: "too_many_attempts" })),
    );
    try {
      await getPlatformOrgId();
      throw new Error("should have thrown");
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError);
      expect((e as ApiError).status).toBe(429);
      expect((e as ApiError).message).toBe("too_many_attempts");
    }
  });

  // ---- 3. loginOrg happy path -------------------------------------------

  it("loginOrg POSTs email/password/organization_id and stores csrf", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      expect(url).toMatch(/\/auth\/login\/org$/);
      expect(init?.method).toBe("POST");
      return Promise.resolve(jsonResponse(200, { csrf_token: "v2-tok" }));
    });

    await loginOrg(
      "admin@example.com",
      "s3cret",
      "22222222-2222-2222-2222-222222222222",
    );
    expect(getCsrfToken()).toBe("v2-tok");
  });

  // ---- 4. Request body matches backend schema exactly -------------------

  it("loginOrg body has exactly {email, password, organization_id}", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, { csrf_token: "x" })),
    );
    await loginOrg("a@b.co", "pw", "33333333-3333-3333-3333-333333333333");

    const init = spy.mock.calls[0][1] as RequestInit;
    expect(init.method).toBe("POST");
    const body = JSON.parse(init.body as string);
    expect(Object.keys(body).sort()).toEqual(
      ["email", "organization_id", "password"],
    );
    expect(body).toEqual({
      email: "a@b.co",
      password: "pw",
      organization_id: "33333333-3333-3333-3333-333333333333",
    });
    // No sneaky role or kind on the wire.
    expect(body).not.toHaveProperty("role");
    expect(body).not.toHaveProperty("organization_kind");
  });

  // ---- 5. credentials: "include" on both auth requests ------------------

  it("getPlatformOrgId and loginOrg both send credentials: 'include'", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, { csrf_token: "x", organization_id: "1" })),
    );
    await getPlatformOrgId();
    await loginOrg("a@b.co", "pw", "44444444-4444-4444-4444-444444444444");

    for (const call of spy.mock.calls) {
      const init = call[1] as RequestInit;
      expect(init.credentials).toBe("include");
    }
  });

  // ---- 6. loginOrg error handling: 401 and 429 --------------------------

  it("loginOrg throws ApiError with the backend detail on 401 and 429", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
      Promise.resolve(jsonResponse(401, { detail: "invalid_credentials" })),
    );
    await expect(
      loginOrg("a@b.co", "wrong", "55555555-5555-5555-5555-555555555555"),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      message: "invalid_credentials",
    });

    vi.spyOn(globalThis, "fetch").mockImplementationOnce(() =>
      Promise.resolve(jsonResponse(429, { detail: "too_many_attempts" })),
    );
    await expect(
      loginOrg("a@b.co", "pw", "55555555-5555-5555-5555-555555555555"),
    ).rejects.toMatchObject({
      name: "ApiError",
      status: 429,
      message: "too_many_attempts",
    });
  });

  // ---- 7. V1 WhoAmI backwards-compat ------------------------------------

  it("WhoAmI parses a V1 body (no role / organization_id) unchanged", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, {
        username: "testuser1",
        csrf_token: "v1-tok",
        shared_credential_warning: "warn",
      })),
    );
    const resp: WhoAmI = await whoami();
    expect(resp.username).toBe("testuser1");
    expect(resp.csrf_token).toBe("v1-tok");
    expect(resp.role).toBeUndefined();
    expect(resp.organization_id).toBeUndefined();
  });

  // ---- 8. V2 WhoAmI carries role + organization_id ----------------------

  it("WhoAmI exposes role and organization_id on a V2 body", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, {
        username: "admin@example.com",
        csrf_token: "v2-tok",
        shared_credential_warning: "warn",
        role: "platform_super_admin",
        organization_id: "66666666-6666-6666-6666-666666666666",
      })),
    );
    const resp: WhoAmI = await whoami();
    expect(resp.role).toBe("platform_super_admin");
    expect(resp.organization_id).toBe(
      "66666666-6666-6666-6666-666666666666",
    );
  });

  // ---- 9. No session / credential data in browser storage --------------

  it("neither getPlatformOrgId nor loginOrg writes to localStorage / sessionStorage", async () => {
    const before = storageKeys();
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(jsonResponse(200, {
        organization_id: "77777777-7777-7777-7777-777777777777",
        csrf_token: "v2-tok",
      })),
    );

    await getPlatformOrgId();
    await loginOrg(
      "admin@example.com",
      "s3cret",
      "77777777-7777-7777-7777-777777777777",
    );

    const after = storageKeys();
    expect(after.local).toEqual(before.local);
    expect(after.session).toEqual(before.session);

    // The CSRF token lives in module memory only — proves it did not
    // sneak into storage via a reader we forgot.
    for (const k of after.local) {
      expect(window.localStorage.getItem(k)).not.toBe("v2-tok");
      expect(window.localStorage.getItem(k)).not.toBe("s3cret");
    }
    for (const k of after.session) {
      expect(window.sessionStorage.getItem(k)).not.toBe("v2-tok");
      expect(window.sessionStorage.getItem(k)).not.toBe("s3cret");
    }
  });
});
