import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Projects from "./Projects";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const EXISTING = {
  id: "proj-1",
  name: "Existing Project",
  description: "already here",
  status: "draft",
  created_at: "2026-11-25T10:00:00Z",
  updated_at: "2026-11-25T10:00:00Z",
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Projects />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<Projects /> Action column — Edit", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("opens an edit dialog pre-populated, saves, and refreshes the list", async () => {
    let listCalls = 0;
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/projects") && method === "GET") {
        listCalls += 1;
        const row = listCalls === 1
          ? EXISTING
          : { ...EXISTING, name: "Renamed", description: "updated", status: "in_review" };
        return Promise.resolve(jsonResponse(200, [row]));
      }
      if (url.endsWith(`/projects/${EXISTING.id}`) && method === "PUT") {
        return Promise.resolve(jsonResponse(200, {
          ...EXISTING, name: "Renamed", description: "updated", status: "in_review",
        }));
      }
      return Promise.resolve(jsonResponse(404, { detail: `unexpected ${method} ${url}` }));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-edit-${EXISTING.id}`));

    const nameInput = screen.getByTestId("project-edit-name") as HTMLInputElement;
    expect(nameInput.value).toBe("Existing Project");
    expect((screen.getByTestId("project-edit-description") as HTMLTextAreaElement).value).toBe("already here");
    expect((screen.getByTestId("project-edit-status") as HTMLSelectElement).value).toBe("draft");

    await user.clear(nameInput);
    await user.type(nameInput, "Renamed");
    await user.selectOptions(screen.getByTestId("project-edit-status"), "in_review");
    await user.click(screen.getByTestId("project-edit-save"));

    await waitFor(() =>
      expect(spy.mock.calls.some(([u, i]) =>
        String(u).endsWith(`/projects/${EXISTING.id}`) && (i as RequestInit | undefined)?.method === "PUT")).toBe(true),
    );
    await waitFor(() =>
      expect(screen.queryByTestId("project-edit-dialog")).toBeNull(),
    );
    expect(await screen.findByText(/Updated: Renamed/)).toBeInTheDocument();
  });

  it("surfaces API error without closing the dialog", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/projects") && method === "GET")
        return Promise.resolve(jsonResponse(200, [EXISTING]));
      if (url.endsWith(`/projects/${EXISTING.id}`) && method === "PUT")
        return Promise.resolve(jsonResponse(500, { detail: "server_exploded" }));
      return Promise.resolve(jsonResponse(404, {}));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-edit-${EXISTING.id}`));
    await user.click(screen.getByTestId("project-edit-save"));
    expect(await screen.findByText(/500/)).toBeInTheDocument();
    expect(screen.getByTestId("project-edit-dialog")).toBeInTheDocument();
  });
});

describe("<Projects /> Action column — Delete", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("confirms with the project name and deletes on confirm; list is refreshed", async () => {
    let listCalls = 0;
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/projects") && method === "GET") {
        listCalls += 1;
        return Promise.resolve(jsonResponse(200, listCalls === 1 ? [EXISTING] : []));
      }
      if (url.endsWith(`/projects/${EXISTING.id}`) && method === "DELETE")
        return Promise.resolve(new Response(null, { status: 204 }));
      return Promise.resolve(jsonResponse(404, {}));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-delete-${EXISTING.id}`));
    const dialog = screen.getByTestId("project-delete-dialog");
    expect(dialog.textContent).toContain(EXISTING.name);

    await user.click(screen.getByTestId("project-delete-confirm"));
    await waitFor(() =>
      expect(spy.mock.calls.some(([u, i]) =>
        String(u).endsWith(`/projects/${EXISTING.id}`) && (i as RequestInit | undefined)?.method === "DELETE")).toBe(true),
    );
    await waitFor(() =>
      expect(screen.queryByTestId("project-delete-dialog")).toBeNull(),
    );
    expect(await screen.findByText(/Deleted: Existing Project/)).toBeInTheDocument();
  });

  it("cancels: Cancel closes the dialog without calling DELETE", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      if (url.endsWith("/projects")) return Promise.resolve(jsonResponse(200, [EXISTING]));
      return Promise.resolve(jsonResponse(404, {}));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-delete-${EXISTING.id}`));
    await user.click(screen.getByTestId("project-delete-cancel"));
    await waitFor(() => expect(screen.queryByTestId("project-delete-dialog")).toBeNull());
    expect(spy.mock.calls.some(([u, i]) =>
      String(u).endsWith(`/projects/${EXISTING.id}`) && (i as RequestInit | undefined)?.method === "DELETE")).toBe(false);
  });

  it("surfaces 409 dependent-data block with per-table counts and does not close", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/projects") && method === "GET")
        return Promise.resolve(jsonResponse(200, [EXISTING]));
      if (url.endsWith(`/projects/${EXISTING.id}`) && method === "DELETE")
        return Promise.resolve(jsonResponse(409, {
          detail: {
            code: "project_has_dependent_data",
            message: "refused",
            dependent_counts: { documents: 2, reviews: 1 },
          },
        }));
      return Promise.resolve(jsonResponse(404, {}));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-delete-${EXISTING.id}`));
    await user.click(screen.getByTestId("project-delete-confirm"));

    const dialog = await screen.findByTestId("project-delete-dialog");
    expect(dialog).toBeInTheDocument();
    await waitFor(() =>
      expect(dialog.textContent).toMatch(/documents: 2, reviews: 1/),
    );
    expect(dialog.textContent).toMatch(/Archive it instead/i);
  });

  it("surfaces a 401 as a session problem without silently deleting", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : (input as URL).toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/projects") && method === "GET")
        return Promise.resolve(jsonResponse(200, [EXISTING]));
      if (url.endsWith(`/projects/${EXISTING.id}`) && method === "DELETE")
        return Promise.resolve(jsonResponse(401, { detail: "authentication_required" }));
      return Promise.resolve(jsonResponse(404, {}));
    });

    mount();
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`project-delete-${EXISTING.id}`));
    await user.click(screen.getByTestId("project-delete-confirm"));
    const dialog = await screen.findByTestId("project-delete-dialog");
    await waitFor(() => expect(dialog.textContent).toMatch(/401/));
    expect(dialog).toBeInTheDocument();
  });
});
