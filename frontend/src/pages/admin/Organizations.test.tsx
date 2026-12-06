import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Organizations from "./Organizations";

const ORG_A = {
  id: "11111111-1111-1111-1111-111111111111",
  name: "Alpha Buyer",
  kind: "buyer",
  status: "active",
  created_at: "2026-12-01T10:00:00Z",
};
const ORG_B = {
  id: "22222222-2222-2222-2222-222222222222",
  name: "Beta Supplier",
  kind: "supplier",
  status: "suspended",
  created_at: "2026-11-01T10:00:00Z",
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type Handler = (input: RequestInfo | URL, init?: RequestInit) => Response | Promise<Response>;

/** Script fetch by `METHOD pathname`. Query params are stripped. */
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
        <Organizations />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const listOK = (items: unknown[], extra: Partial<{ total: number; page: number; page_size: number; total_pages: number }> = {}) =>
  jsonResponse(200, {
    items,
    total: extra.total ?? items.length,
    page: extra.page ?? 1,
    page_size: extra.page_size ?? 20,
    total_pages: extra.total_pages ?? (items.length ? 1 : 0),
  });

describe("<Organizations />", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  // 1. List renders.
  it("renders list rows", async () => {
    wire({ "GET /admin/organizations": () => listOK([ORG_A, ORG_B]) });
    mount();
    expect(await screen.findByText("Alpha Buyer")).toBeInTheDocument();
    expect(screen.getByText("Beta Supplier")).toBeInTheDocument();
  });

  // 2. Loading state.
  it("renders the loading pane while in flight", () => {
    wire({ "GET /admin/organizations": () => new Promise<Response>(() => {}) });
    mount();
    expect(screen.getByTestId("admin-orgs-loading")).toBeInTheDocument();
  });

  // 3. Empty state.
  it("renders the empty pane when no items match", async () => {
    wire({ "GET /admin/organizations": () => listOK([]) });
    mount();
    expect(await screen.findByTestId("admin-orgs-empty")).toBeInTheDocument();
  });

  // 4. Error + retry.
  it("renders error and recovers on retry", async () => {
    const seq = [jsonResponse(500, { detail: "oops" }), listOK([ORG_A])];
    wire({ "GET /admin/organizations": () => seq.shift()! });
    mount();
    expect(await screen.findByTestId("admin-orgs-error")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("admin-orgs-retry"));
    expect(await screen.findByText("Alpha Buyer")).toBeInTheDocument();
  });

  // 5. Search triggers a new fetch.
  it("fires a new request when the search box changes", async () => {
    let lastUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      lastUrl = typeof input === "string" ? input : (input as URL).toString();
      return Promise.resolve(listOK([ORG_A]));
    });
    mount();
    await screen.findByText("Alpha Buyer");
    await userEvent.type(screen.getByTestId("admin-orgs-search"), "alpha");
    // Debounce-free: each keystroke retriggers the query key.
    await screen.findByText("Alpha Buyer");
    expect(lastUrl).toMatch(/q=alpha/);
  });

  // 6. Kind filter is propagated.
  it("propagates the kind filter to the API", async () => {
    let lastUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      lastUrl = typeof input === "string" ? input : (input as URL).toString();
      return Promise.resolve(listOK([ORG_B]));
    });
    mount();
    await screen.findByText("Beta Supplier");
    await userEvent.selectOptions(
      screen.getByTestId("admin-orgs-kind"), "supplier",
    );
    await screen.findByText("Beta Supplier");
    expect(lastUrl).toMatch(/kind=supplier/);
  });

  // 7. Status filter is propagated.
  it("propagates the status filter to the API", async () => {
    let lastUrl = "";
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      lastUrl = typeof input === "string" ? input : (input as URL).toString();
      return Promise.resolve(listOK([ORG_B]));
    });
    mount();
    await screen.findByText("Beta Supplier");
    await userEvent.selectOptions(
      screen.getByTestId("admin-orgs-status"), "suspended",
    );
    await screen.findByText("Beta Supplier");
    expect(lastUrl).toMatch(/status=suspended/);
  });

  // 8. Pagination controls.
  it("advances to the next page", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push(url);
      return Promise.resolve(
        listOK([ORG_A], { total: 25, total_pages: 2, page: calls.length }),
      );
    });
    mount();
    await screen.findByText("Alpha Buyer");
    const next = await screen.findByTestId("admin-orgs-next");
    await userEvent.click(next);
    expect(calls.at(-1)).toMatch(/page=2/);
  });

  // 9. Create flow: 201 closes dialog and refreshes list.
  it("creates an organization and refreshes the list", async () => {
    const seq: Response[] = [
      listOK([]),
      listOK([{ ...ORG_A, name: "Fresh Buyer" }]),
    ];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && url.endsWith("/admin/organizations")) {
        return Promise.resolve(
          jsonResponse(201, { ...ORG_A, name: "Fresh Buyer" }),
        );
      }
      return Promise.resolve(seq.shift() ?? listOK([]));
    });
    mount();
    await screen.findByTestId("admin-orgs-empty");
    await userEvent.click(screen.getByTestId("admin-orgs-new"));
    await userEvent.type(
      screen.getByTestId("admin-org-create-name"), "Fresh Buyer",
    );
    await userEvent.click(screen.getByTestId("admin-org-create-submit"));
    expect(await screen.findByText("Fresh Buyer")).toBeInTheDocument();
    expect(await screen.findByTestId("admin-orgs-flash")).toHaveTextContent(
      /Created buyer "Fresh Buyer"/,
    );
  });

  // 10. Create 409 shows duplicate-name error, dialog stays open.
  it("shows a friendly duplicate-name error on 409", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "POST" && url.endsWith("/admin/organizations")) {
        return Promise.resolve(
          jsonResponse(409, { detail: "organization_name_taken" }),
        );
      }
      return Promise.resolve(listOK([]));
    });
    mount();
    await screen.findByTestId("admin-orgs-empty");
    await userEvent.click(screen.getByTestId("admin-orgs-new"));
    await userEvent.type(
      screen.getByTestId("admin-org-create-name"), "Dup",
    );
    await userEvent.click(screen.getByTestId("admin-org-create-submit"));
    expect(
      await screen.findByTestId("admin-org-create-error"),
    ).toHaveTextContent(/already exists/i);
    // Form is still mounted → user can edit and retry.
    expect(screen.getByTestId("admin-org-create-form")).toBeInTheDocument();
  });

  // 11. Create blocks empty-after-trim before hitting the network.
  it("blocks whitespace-only submit without hitting the network", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(listOK([]));
    mount();
    await screen.findByTestId("admin-orgs-empty");
    await userEvent.click(screen.getByTestId("admin-orgs-new"));
    const name = screen.getByTestId("admin-org-create-name") as HTMLInputElement;
    // Bypass HTML required= by setting value programmatically then submitting.
    name.value = "   ";
    name.dispatchEvent(new Event("input", { bubbles: true }));
    // Submit the form directly — required= still blocks click, so use the form.
    const form = screen.getByTestId("admin-org-create-form");
    form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    expect(
      await screen.findByTestId("admin-org-create-error"),
    ).toHaveTextContent(/required/i);
    // The only fetch was the initial list, not a POST.
    const postCalls = fetchSpy.mock.calls.filter(
      ([, init]) => (init?.method ?? "GET").toUpperCase() === "POST",
    );
    expect(postCalls).toHaveLength(0);
  });

  // 12. Edit flow.
  it("renames an organization", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && url.endsWith(`/admin/organizations/${ORG_A.id}`)) {
        return Promise.resolve(
          jsonResponse(200, { ...ORG_A, name: "Alpha Renamed" }),
        );
      }
      return Promise.resolve(listOK([ORG_A]));
    });
    mount();
    await screen.findByText("Alpha Buyer");
    await userEvent.click(screen.getByTestId(`admin-org-edit-${ORG_A.id}`));
    const nameInput = await screen.findByTestId("admin-org-edit-name");
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, "Alpha Renamed");
    await userEvent.click(screen.getByTestId("admin-org-edit-submit"));
    expect(await screen.findByTestId("admin-orgs-flash")).toHaveTextContent(
      /Renamed to "Alpha Renamed"/,
    );
  });

  // 13. Suspend confirmation + call.
  it("requires confirmation before suspending", async () => {
    let suspendCalled = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && url.endsWith(`/admin/organizations/${ORG_A.id}/suspend`)) {
        suspendCalled = true;
        return Promise.resolve(
          jsonResponse(200, { ...ORG_A, status: "suspended" }),
        );
      }
      return Promise.resolve(listOK([ORG_A]));
    });
    mount();
    await screen.findByText("Alpha Buyer");
    await userEvent.click(screen.getByTestId(`admin-org-suspend-${ORG_A.id}`));
    expect(await screen.findByTestId("admin-org-confirm")).toBeInTheDocument();
    expect(suspendCalled).toBe(false); // confirm dialog opened, no call yet
    await userEvent.click(screen.getByTestId("admin-org-confirm-submit"));
    expect(await screen.findByTestId("admin-orgs-flash")).toHaveTextContent(
      /Suspended "Alpha Buyer"/,
    );
    expect(suspendCalled).toBe(true);
  });

  // 14. Reactivate action appears for suspended rows and calls /activate.
  it("reactivates a suspended organization", async () => {
    let activateCalled = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PATCH" && url.endsWith(`/admin/organizations/${ORG_B.id}/activate`)) {
        activateCalled = true;
        return Promise.resolve(jsonResponse(200, { ...ORG_B, status: "active" }));
      }
      return Promise.resolve(listOK([ORG_B]));
    });
    mount();
    await screen.findByText("Beta Supplier");
    // Only Reactivate is rendered for suspended rows.
    expect(
      screen.queryByTestId(`admin-org-suspend-${ORG_B.id}`),
    ).toBeNull();
    await userEvent.click(screen.getByTestId(`admin-org-activate-${ORG_B.id}`));
    await userEvent.click(screen.getByTestId("admin-org-confirm-submit"));
    expect(activateCalled).toBe(true);
    expect(await screen.findByTestId("admin-orgs-flash")).toHaveTextContent(
      /Reactivated "Beta Supplier"/,
    );
  });

  // 15a. Reset button is disabled at defaults.
  it("reset button is disabled when all filters are at defaults", async () => {
    wire({ "GET /admin/organizations": () => listOK([ORG_A]) });
    mount();
    await screen.findByText("Alpha Buyer");
    const reset = screen.getByTestId("admin-orgs-reset");
    expect(reset).toBeDisabled();
    expect(reset).toHaveAttribute("aria-label", "Reset filters");
    expect(reset).toHaveAttribute("title", "Reset filters");
  });

  // 15b. Reset clears filters and re-fires the default query.
  it("reset clears search/kind/status and resets to page 1", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      calls.push(url);
      return Promise.resolve(
        listOK([ORG_A], { total: 25, total_pages: 2, page: calls.length }),
      );
    });
    mount();
    await screen.findByText("Alpha Buyer");

    // Dirty every filter + advance page.
    await userEvent.type(screen.getByTestId("admin-orgs-search"), "alpha");
    await userEvent.selectOptions(screen.getByTestId("admin-orgs-kind"), "buyer");
    await userEvent.selectOptions(screen.getByTestId("admin-orgs-status"), "active");
    await userEvent.click(screen.getByTestId("admin-orgs-next"));

    const reset = screen.getByTestId("admin-orgs-reset");
    expect(reset).not.toBeDisabled();
    await userEvent.click(reset);

    // Inputs cleared.
    expect((screen.getByTestId("admin-orgs-search") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("admin-orgs-kind") as HTMLSelectElement).value).toBe("");
    expect((screen.getByTestId("admin-orgs-status") as HTMLSelectElement).value).toBe("");

    // Last GET has only page_size=20 (defaults); no q/kind/status/page.
    await screen.findByText("Alpha Buyer");
    const lastList = [...calls].reverse().find((u) => u.includes("/admin/organizations"));
    expect(lastList).toBeDefined();
    const qs = new URL(lastList!).searchParams;
    expect(qs.get("q")).toBeNull();
    expect(qs.get("kind")).toBeNull();
    expect(qs.get("status")).toBeNull();
    // Page 1 is the default — explicit "page=1" is acceptable.
    expect(["1", null]).toContain(qs.get("page"));

    // And it's back to disabled.
    expect(screen.getByTestId("admin-orgs-reset")).toBeDisabled();
  });

  // 16. Cancel on confirm dialog never calls the API.
  it("does not call the lifecycle API when the confirm dialog is cancelled", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      listOK([ORG_A]),
    );
    mount();
    await screen.findByText("Alpha Buyer");
    await userEvent.click(screen.getByTestId(`admin-org-suspend-${ORG_A.id}`));
    const dialog = await screen.findByTestId("admin-org-confirm");
    await userEvent.click(within(dialog).getByRole("button", { name: /cancel/i }));
    const suspendCalls = fetchSpy.mock.calls.filter(([input, init]) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      return (init?.method ?? "GET").toUpperCase() === "PATCH"
        && url.includes("/suspend");
    });
    expect(suspendCalls).toHaveLength(0);
  });
});
