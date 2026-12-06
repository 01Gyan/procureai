import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Users from "./Users";

const ORG = {
  id: "aaaa1111-1111-1111-1111-111111111111",
  name: "Alpha Buyer",
  kind: "buyer",
  status: "active",
  created_at: "2026-12-01T10:00:00Z",
};

const USER_A = {
  id: "11111111-1111-1111-1111-111111111111",
  email: "alice@example.com",
  status: "active",
  created_at: "2026-12-01T10:00:00Z",
  memberships: [
    {
      organization_id: ORG.id,
      organization_name: ORG.name,
      organization_kind: ORG.kind,
      role: "buyer_owner_admin",
    },
  ],
};
const USER_B = {
  id: "22222222-2222-2222-2222-222222222222",
  email: "bob@example.com",
  status: "suspended",
  created_at: "2026-11-01T10:00:00Z",
  memberships: [],
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type Handler = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Response | Promise<Response>;

function wire(script: Record<string, Handler>): void {
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : (input as URL).toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
    const key = `${method} ${path}`;
    const h = script[key];
    if (!h) throw new Error(`Unmocked ${key}`);
    return Promise.resolve(h(input, init));
  });
}

function mount() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  // These page tests exercise Super Admin actions; AdminGate (not mounted
  // here) normally provides the signed session. Admin-role hiding is
  // covered in routes.test.tsx.
  qc.setQueryData(["whoami"], {
    username: "root@example.com", csrf_token: "tok", shared_credential_warning: "",
    role: "platform_super_admin", organization_id: "00000000-0000-0000-0000-000000000001",
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Users />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const usersOK = (
  items: unknown[],
  extra: Partial<{ total: number; page: number; page_size: number; total_pages: number }> = {},
) =>
  jsonResponse(200, {
    items,
    total: extra.total ?? items.length,
    page: extra.page ?? 1,
    page_size: extra.page_size ?? 20,
    total_pages: extra.total_pages ?? (items.length ? 1 : 0),
  });

const orgsOK = (items: unknown[]) =>
  jsonResponse(200, {
    items,
    total: items.length,
    page: 1,
    page_size: 100,
    total_pages: items.length ? 1 : 0,
  });

describe("<Users />", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("renders user rows with email, status pill and memberships", async () => {
    wire({
      "GET /admin/users": () => usersOK([USER_A, USER_B]),
      "GET /admin/organizations": () => orgsOK([ORG]),
    });
    mount();
    expect(await screen.findByText("alice@example.com")).toBeInTheDocument();
    expect(screen.getByText("bob@example.com")).toBeInTheDocument();
    // Memberships rendered for A, "—" for B.
    expect(screen.getByText("Alpha Buyer")).toBeInTheDocument();
    expect(screen.getByText(/buyer_owner_admin/)).toBeInTheDocument();
  });

  it("renders the loading pane while the request is in flight", () => {
    wire({
      "GET /admin/users": () => new Promise<Response>(() => {}),
      "GET /admin/organizations": () => orgsOK([]),
    });
    mount();
    expect(screen.getByTestId("admin-users-loading")).toBeInTheDocument();
  });

  it("renders the empty pane when no users match", async () => {
    wire({
      "GET /admin/users": () => usersOK([]),
      "GET /admin/organizations": () => orgsOK([]),
    });
    mount();
    expect(await screen.findByTestId("admin-users-empty")).toBeInTheDocument();
  });

  it("renders error and recovers on retry", async () => {
    const seq = [jsonResponse(500, { detail: "oops" }), usersOK([USER_A])];
    wire({
      "GET /admin/users": () => seq.shift()!,
      "GET /admin/organizations": () => orgsOK([]),
    });
    mount();
    expect(await screen.findByTestId("admin-users-error")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("admin-users-retry"));
    expect(await screen.findByText("alice@example.com")).toBeInTheDocument();
  });

  it("propagates the email search to the API", async () => {
    let lastUsersUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) {
        lastUsersUrl = url;
        return Promise.resolve(usersOK([USER_A]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.type(screen.getByTestId("admin-users-search"), "alice");
    await screen.findByText("alice@example.com");
    expect(lastUsersUrl).toMatch(/q=alice/);
  });

  it("propagates the status and role filters to the API", async () => {
    let lastUsersUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) {
        lastUsersUrl = url;
        return Promise.resolve(usersOK([USER_B]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("bob@example.com");
    await userEvent.selectOptions(
      screen.getByTestId("admin-users-status"), "suspended",
    );
    await screen.findByText("bob@example.com");
    expect(lastUsersUrl).toMatch(/status=suspended/);

    await userEvent.selectOptions(
      screen.getByTestId("admin-users-role"), "procurement_officer",
    );
    await screen.findByText("bob@example.com");
    expect(lastUsersUrl).toMatch(/role=procurement_officer/);
  });

  it("populates the organization filter from /admin/organizations and sends organization_id", async () => {
    let lastUsersUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) {
        lastUsersUrl = url;
        return Promise.resolve(usersOK([USER_A]));
      }
      return Promise.resolve(orgsOK([ORG]));
    });
    mount();
    await screen.findByText("alice@example.com");
    // Wait for orgs query to populate the dropdown options.
    await screen.findByRole("option", { name: /Alpha Buyer/ });
    await userEvent.selectOptions(screen.getByTestId("admin-users-org"), ORG.id);
    await screen.findByText("alice@example.com");
    expect(lastUsersUrl).toMatch(new RegExp(`organization_id=${ORG.id}`));
  });

  // ---------- Step 10: Create / Edit / Suspend / Activate dialogs --------

  it("creates a user and refreshes the list, hiding the password on the wire", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    let created = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push({ url, init });
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && path === "/admin/users") {
        created = true;
        return Promise.resolve(jsonResponse(201, {
          id: "33333333-3333-3333-3333-333333333333",
          email: "carol@example.com",
          status: "active",
          created_at: "2026-12-04T10:00:00Z",
          memberships: [],
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK(created ? [USER_A, {
          id: "33333333-3333-3333-3333-333333333333",
          email: "carol@example.com",
          status: "active",
          created_at: "2026-12-04T10:00:00Z",
          memberships: [],
        }] : [USER_A]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId("admin-users-new"));
    await userEvent.type(screen.getByTestId("admin-user-create-email"), "carol@example.com");
    await userEvent.type(screen.getByTestId("admin-user-create-password"), "s3cret-pwd");
    await userEvent.click(screen.getByTestId("admin-user-create-submit"));
    await screen.findByText("carol@example.com");
    expect(screen.getByTestId("admin-users-flash")).toHaveTextContent(/carol@example.com/);

    const postCall = calls.find((c) => (c.init?.method ?? "GET") === "POST");
    expect(postCall).toBeDefined();
    const bodyStr = String(postCall!.init?.body ?? "");
    expect(bodyStr).toContain("carol@example.com");
    // Password is in the POST body (required); verify it is NOT echoed anywhere
    // else — no GET URL carries it as a query param.
    for (const c of calls) {
      if ((c.init?.method ?? "GET") === "GET") {
        expect(c.url).not.toContain("s3cret-pwd");
      }
    }
  });

  it("surfaces a 409 duplicate-email error on create and keeps the dialog open", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && path === "/admin/users") {
        return Promise.resolve(jsonResponse(409, { detail: "email_taken" }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId("admin-users-new"));
    await userEvent.type(screen.getByTestId("admin-user-create-email"), "alice@example.com");
    await userEvent.type(screen.getByTestId("admin-user-create-password"), "another-pwd");
    await userEvent.click(screen.getByTestId("admin-user-create-submit"));
    expect(await screen.findByTestId("admin-user-create-error"))
      .toHaveTextContent(/already exists/i);
    // Dialog still open.
    expect(screen.getByTestId("admin-user-create-form")).toBeInTheDocument();
  });

  it("validates password length client-side and never calls POST", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId("admin-users-new"));
    await userEvent.type(screen.getByTestId("admin-user-create-email"), "dan@example.com");
    // Our HTML input has minLength=5 which would normally block submit; type a
    // short value then force-submit via form to exercise our own guard.
    await userEvent.type(screen.getByTestId("admin-user-create-password"), "ab");
    // The native <form onSubmit> is wired to our submit() — but `required`
    // minlength blocks it. fireEvent.submit bypasses the HTML validation
    // and goes through React's event system (auto-wrapped in act()).
    fireEvent.submit(screen.getByTestId("admin-user-create-form"));
    expect(await screen.findByTestId("admin-user-create-error"))
      .toHaveTextContent(/at least 5/i);
    const postCalls = fetchSpy.mock.calls.filter(([, init]) =>
      (init as RequestInit | undefined)?.method === "POST",
    );
    expect(postCalls).toHaveLength(0);
  });

  it("edits an email, refreshes the list, and handles a 409 conflict", async () => {
    let renamed = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && path === `/admin/users/${USER_A.id}`) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { email?: string };
        if (body.email === "taken@example.com") {
          return Promise.resolve(jsonResponse(409, { detail: "email_taken" }));
        }
        renamed = true;
        return Promise.resolve(jsonResponse(200, {
          ...USER_A, email: body.email ?? USER_A.email,
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK([
          renamed ? { ...USER_A, email: "alice-new@example.com" } : USER_A,
        ]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");

    // First: conflict path.
    await userEvent.click(screen.getByTestId(`admin-user-edit-${USER_A.id}`));
    const emailInput = screen.getByTestId("admin-user-edit-email");
    await userEvent.clear(emailInput);
    await userEvent.type(emailInput, "taken@example.com");
    await userEvent.click(screen.getByTestId("admin-user-edit-submit"));
    expect(await screen.findByTestId("admin-user-edit-error"))
      .toHaveTextContent(/already exists/i);

    // Then: success path.
    await userEvent.clear(emailInput);
    await userEvent.type(emailInput, "alice-new@example.com");
    await userEvent.click(screen.getByTestId("admin-user-edit-submit"));
    await screen.findByText("alice-new@example.com");
    expect(screen.getByTestId("admin-users-flash")).toHaveTextContent(/alice-new/);
  });

  it("suspends an active user via the confirm dialog", async () => {
    let suspended = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && path === `/admin/users/${USER_A.id}/suspend`) {
        suspended = true;
        return Promise.resolve(jsonResponse(200, {
          ...USER_A, status: "suspended",
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK([
          suspended ? { ...USER_A, status: "suspended" } : USER_A,
        ]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    expect(screen.getByTestId(`admin-user-suspend-${USER_A.id}`)).toBeInTheDocument();
    await userEvent.click(screen.getByTestId(`admin-user-suspend-${USER_A.id}`));
    expect(screen.getByTestId("admin-user-confirm")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("admin-user-confirm-submit"));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-confirm")).not.toBeInTheDocument(),
    );
    expect(screen.getByTestId("admin-users-flash")).toHaveTextContent(/Suspended/i);
    // Reactivate button now visible instead of Suspend.
    await waitFor(() =>
      expect(screen.getByTestId(`admin-user-activate-${USER_A.id}`)).toBeInTheDocument(),
    );
  });

  it("surfaces last_platform_admin as a friendly 409 and keeps the row active", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && path === `/admin/users/${USER_A.id}/suspend`) {
        return Promise.resolve(jsonResponse(409, { detail: "last_platform_admin" }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-suspend-${USER_A.id}`));
    await userEvent.click(screen.getByTestId("admin-user-confirm-submit"));
    expect(await screen.findByTestId("admin-user-confirm-error"))
      .toHaveTextContent(/last active platform super admin/i);
    expect(screen.getByTestId("admin-user-confirm")).toBeInTheDocument();
  });

  it("activates a suspended user via the confirm dialog", async () => {
    let activated = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && path === `/admin/users/${USER_B.id}/activate`) {
        activated = true;
        return Promise.resolve(jsonResponse(200, {
          ...USER_B, status: "active",
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK([
          activated ? { ...USER_B, status: "active" } : USER_B,
        ]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("bob@example.com");
    // Suspended → only the Reactivate button is shown.
    expect(screen.queryByTestId(`admin-user-suspend-${USER_B.id}`)).not.toBeInTheDocument();
    expect(screen.getByTestId(`admin-user-activate-${USER_B.id}`)).toBeInTheDocument();
    await userEvent.click(screen.getByTestId(`admin-user-activate-${USER_B.id}`));
    await userEvent.click(screen.getByTestId("admin-user-confirm-submit"));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-confirm")).not.toBeInTheDocument(),
    );
    expect(screen.getByTestId("admin-users-flash")).toHaveTextContent(/Reactivated/i);
  });

  it("does not call the lifecycle API when the confirm dialog is cancelled", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-suspend-${USER_A.id}`));
    expect(screen.getByTestId("admin-user-confirm")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Cancel$/ }));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-confirm")).not.toBeInTheDocument(),
    );
    const patchCalls = fetchSpy.mock.calls.filter(([, init]) =>
      (init as RequestInit | undefined)?.method === "PATCH",
    );
    expect(patchCalls).toHaveLength(0);
  });

  it("clears the password input when the create dialog is cancelled", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId("admin-users-new"));
    await userEvent.type(screen.getByTestId("admin-user-create-password"), "typed-secret");
    await userEvent.click(screen.getByRole("button", { name: /^Cancel$/ }));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-create-form")).not.toBeInTheDocument(),
    );
    // Re-open: password must be empty.
    await userEvent.click(screen.getByTestId("admin-users-new"));
    expect(screen.getByTestId("admin-user-create-password")).toHaveValue("");
  });

  // ---------- Step 11: Memberships + Password Reset dialogs --------------

  const BUYER_ORG = {
    id: "bbbb2222-2222-2222-2222-222222222222",
    name: "Beta Buyer",
    kind: "buyer",
    status: "active",
    created_at: "2026-11-01T10:00:00Z",
  };
  const SUPPLIER_ORG = {
    id: "cccc3333-3333-3333-3333-333333333333",
    name: "Gamma Supplier",
    kind: "supplier",
    status: "active",
    created_at: "2026-11-01T10:00:00Z",
  };

  it("renders the memberships dialog with current memberships and an empty-list variant", async () => {
    wire({
      "GET /admin/users": () => usersOK([USER_A, USER_B]),
      "GET /admin/organizations": () => orgsOK([ORG, BUYER_ORG, SUPPLIER_ORG]),
    });
    mount();
    await screen.findByText("alice@example.com");

    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_A.id}`));
    expect(screen.getByTestId("admin-user-memberships")).toBeInTheDocument();
    expect(
      screen.getByTestId(`admin-user-membership-${ORG.id}`),
    ).toHaveTextContent("Alpha Buyer");
    // Close by clicking the visible Close text button (X has aria-label="Close" too).
    await userEvent.click(screen.getByText("Close"));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-memberships")).not.toBeInTheDocument(),
    );

    // USER_B has no memberships — empty variant.
    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_B.id}`));
    expect(screen.getByTestId("admin-user-memberships-empty"))
      .toHaveTextContent(/no memberships/i);
  });

  it("filters the add-membership org dropdown by role → kind, and adds a membership", async () => {
    const posted: { url: string; body: unknown }[] = [];
    let added = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && path === `/admin/users/${USER_B.id}/memberships`) {
        const body = JSON.parse(String(init?.body ?? "{}"));
        posted.push({ url, body });
        added = true;
        return Promise.resolve(jsonResponse(201, {
          ...USER_B,
          memberships: [
            {
              organization_id: SUPPLIER_ORG.id,
              organization_name: SUPPLIER_ORG.name,
              organization_kind: SUPPLIER_ORG.kind,
              role: "supplier_quotation_user",
            },
          ],
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK([
          added
            ? {
                ...USER_B,
                memberships: [
                  {
                    organization_id: SUPPLIER_ORG.id,
                    organization_name: SUPPLIER_ORG.name,
                    organization_kind: SUPPLIER_ORG.kind,
                    role: "supplier_quotation_user",
                  },
                ],
              }
            : USER_B,
        ]));
      }
      return Promise.resolve(orgsOK([BUYER_ORG, SUPPLIER_ORG]));
    });
    mount();
    await screen.findByText("bob@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_B.id}`));

    // Default role is buyer_owner_admin → org dropdown offers buyers only.
    const orgSel = (await screen.findByTestId("admin-user-membership-org")) as HTMLSelectElement;
    await waitFor(() => {
      // Wait until orgs are loaded.
      expect(orgSel.options.length).toBeGreaterThan(1);
    });
    const buyerOptions = Array.from(orgSel.options).map((o) => o.textContent);
    expect(buyerOptions).toContain("Beta Buyer");
    expect(buyerOptions).not.toContain("Gamma Supplier");

    // Switch role to supplier_quotation_user → dropdown must switch to suppliers.
    await userEvent.selectOptions(
      screen.getByTestId("admin-user-membership-role"),
      "supplier_quotation_user",
    );
    await waitFor(() => {
      const names = Array.from(orgSel.options).map((o) => o.textContent);
      expect(names).toContain("Gamma Supplier");
      expect(names).not.toContain("Beta Buyer");
    });

    // Submit is disabled with no org selected.
    expect(screen.getByTestId("admin-user-membership-add-submit")).toBeDisabled();
    await userEvent.selectOptions(orgSel, SUPPLIER_ORG.id);
    await userEvent.click(screen.getByTestId("admin-user-membership-add-submit"));

    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0].body).toEqual({
      organization_id: SUPPLIER_ORG.id,
      role: "supplier_quotation_user",
    });
    // Flash in the parent surfaces the change.
    await waitFor(() =>
      expect(screen.getByTestId("admin-users-flash"))
        .toHaveTextContent(/Added Supplier quotation user on "Gamma Supplier"/i),
    );
  });

  it("surfaces a 409 membership_exists from the add call and keeps the dialog open", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && path === `/admin/users/${USER_A.id}/memberships`) {
        return Promise.resolve(jsonResponse(409, { detail: "membership_exists" }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([ORG, BUYER_ORG]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_A.id}`));
    const orgSel = (await screen.findByTestId("admin-user-membership-org")) as HTMLSelectElement;
    await waitFor(() => expect(orgSel.options.length).toBeGreaterThan(1));
    await userEvent.selectOptions(orgSel, ORG.id);
    await userEvent.click(screen.getByTestId("admin-user-membership-add-submit"));
    expect(await screen.findByTestId("admin-user-membership-add-error"))
      .toHaveTextContent(/already has a membership/i);
    expect(screen.getByTestId("admin-user-memberships")).toBeInTheDocument();
  });

  it("removes a membership behind a confirmation, refreshes the parent list", async () => {
    let removed = false;
    const seenDeletes: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (
        method === "DELETE"
        && path === `/admin/users/${USER_A.id}/memberships/${ORG.id}`
      ) {
        seenDeletes.push(url);
        removed = true;
        return Promise.resolve(jsonResponse(200, {
          ...USER_A, memberships: [],
        }));
      }
      if (path === "/admin/users") {
        return Promise.resolve(usersOK([
          removed ? { ...USER_A, memberships: [] } : USER_A,
        ]));
      }
      return Promise.resolve(orgsOK([ORG]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_A.id}`));
    await userEvent.click(
      screen.getByTestId(`admin-user-membership-remove-${ORG.id}`),
    );
    expect(screen.getByTestId("admin-user-membership-confirm")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("admin-user-membership-remove-submit"));
    await waitFor(() => expect(seenDeletes).toHaveLength(1));
    // Flash shows the removal.
    await waitFor(() =>
      expect(screen.getByTestId("admin-users-flash"))
        .toHaveTextContent(/Removed membership on "Alpha Buyer"/i),
    );
    // Parent row re-renders with an empty memberships cell.
    await waitFor(() =>
      expect(screen.getAllByText("—").length).toBeGreaterThan(0),
    );
  });

  it("surfaces last_platform_admin from the remove call with a friendly message", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (
        method === "DELETE"
        && path === `/admin/users/${USER_A.id}/memberships/${ORG.id}`
      ) {
        return Promise.resolve(jsonResponse(409, { detail: "last_platform_admin" }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([ORG]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-memberships-${USER_A.id}`));
    await userEvent.click(
      screen.getByTestId(`admin-user-membership-remove-${ORG.id}`),
    );
    await userEvent.click(screen.getByTestId("admin-user-membership-remove-submit"));
    expect(await screen.findByTestId("admin-user-membership-remove-error"))
      .toHaveTextContent(/last active platform super admin/i);
    expect(screen.getByTestId("admin-user-membership-confirm")).toBeInTheDocument();
  });

  it("resets a password (204), clears the field, closes the dialog, shows success flash", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push({ url, init });
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (
        method === "POST" && path === `/admin/users/${USER_A.id}/password-reset`
      ) {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-reset-pw-${USER_A.id}`));
    const input = screen.getByTestId("admin-user-reset-pw-input") as HTMLInputElement;
    expect(input.type).toBe("password");
    await userEvent.type(input, "fresh-secret-value");
    await userEvent.click(screen.getByTestId("admin-user-reset-pw-submit"));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-reset-pw-form")).not.toBeInTheDocument(),
    );
    expect(screen.getByTestId("admin-users-flash"))
      .toHaveTextContent(/Password reset for "alice@example.com"/i);

    // Password must never appear in any later GET URL.
    for (const c of calls) {
      if ((c.init?.method ?? "GET") === "GET") {
        expect(c.url).not.toContain("fresh-secret-value");
      }
    }
  });

  it("surfaces 429 on password reset with a clear rate-limit message, keeps dialog open", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const path = url.split("?")[0].replace(/^https?:\/\/[^/]+/, "");
      const method = (init?.method ?? "GET").toUpperCase();
      if (
        method === "POST" && path === `/admin/users/${USER_A.id}/password-reset`
      ) {
        return Promise.resolve(jsonResponse(429, { detail: "too_many_attempts" }));
      }
      if (path === "/admin/users") return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-reset-pw-${USER_A.id}`));
    await userEvent.type(
      screen.getByTestId("admin-user-reset-pw-input"), "another-fresh-pwd",
    );
    await userEvent.click(screen.getByTestId("admin-user-reset-pw-submit"));
    expect(await screen.findByTestId("admin-user-reset-pw-error"))
      .toHaveTextContent(/too many password-reset attempts/i);
    expect(screen.getByTestId("admin-user-reset-pw-form")).toBeInTheDocument();
  });

  it("validates password length client-side on reset and does not call POST", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-reset-pw-${USER_A.id}`));
    await userEvent.type(screen.getByTestId("admin-user-reset-pw-input"), "ab");
    fireEvent.submit(screen.getByTestId("admin-user-reset-pw-form"));
    expect(await screen.findByTestId("admin-user-reset-pw-error"))
      .toHaveTextContent(/at least 5/i);
    const postCalls = fetchSpy.mock.calls.filter(([, init]) =>
      (init as RequestInit | undefined)?.method === "POST",
    );
    expect(postCalls).toHaveLength(0);
  });

  it("clears the password-reset input when the dialog is cancelled", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) return Promise.resolve(usersOK([USER_A]));
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.click(screen.getByTestId(`admin-user-reset-pw-${USER_A.id}`));
    await userEvent.type(
      screen.getByTestId("admin-user-reset-pw-input"), "sensitive-pw",
    );
    await userEvent.click(screen.getByRole("button", { name: /^Cancel$/ }));
    await waitFor(() =>
      expect(screen.queryByTestId("admin-user-reset-pw-form")).not.toBeInTheDocument(),
    );
    // Re-open: input is empty.
    await userEvent.click(screen.getByTestId(`admin-user-reset-pw-${USER_A.id}`));
    expect(screen.getByTestId("admin-user-reset-pw-input")).toHaveValue("");
  });

  it("reset button clears every filter and goes back to page 1", async () => {
    let lastUsersUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.includes("/admin/users")) {
        lastUsersUrl = url;
        return Promise.resolve(usersOK([USER_A]));
      }
      return Promise.resolve(orgsOK([]));
    });
    mount();
    await screen.findByText("alice@example.com");
    await userEvent.type(screen.getByTestId("admin-users-search"), "alice");
    await screen.findByText("alice@example.com");
    expect(lastUsersUrl).toMatch(/q=alice/);

    await userEvent.click(screen.getByTestId("admin-users-reset"));
    await screen.findByText("alice@example.com");
    expect(lastUsersUrl).not.toMatch(/q=/);
    expect(lastUsersUrl).not.toMatch(/status=/);
    expect(lastUsersUrl).not.toMatch(/role=/);
    expect(lastUsersUrl).not.toMatch(/organization_id=/);
  });
});
