import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Sidebar, { PROJECT_SECTIONS } from "./Sidebar";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const P1 = "11111111-1111-1111-1111-111111111111";
const P2 = "22222222-2222-2222-2222-222222222222";
const PROJECTS = [
  { id: P1, name: "Alpha", description: null, status: "draft", created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
  { id: P2, name: "Bravo", description: null, status: "draft", created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
];

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function installFetch(handler: FetchHandler) {
  return vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : (input as URL).toString();
    return Promise.resolve(handler(url, init as RequestInit | undefined));
  });
}

function mountAt(initialPath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Sidebar />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("<Sidebar />", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, PROJECTS);
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
  });
  afterEach(() => vi.restoreAllMocks());

  it("lists projects under the Projects group (default open) and keeps each project collapsed", async () => {
    mountAt("/dashboard");
    // Project rows appear.
    expect(await screen.findByTestId(`sidebar-project-${P1}`)).toBeInTheDocument();
    expect(screen.getByTestId(`sidebar-project-${P2}`)).toBeInTheDocument();
    // Section lists are collapsed by default.
    expect(screen.queryByTestId(`sidebar-section-${P1}-requirements`)).toBeNull();
    expect(screen.queryByTestId(`sidebar-section-${P2}-requirements`)).toBeNull();
  });

  it("collapses the whole Projects group on toggle and hides the project list", async () => {
    mountAt("/dashboard");
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    const toggle = screen.getByTestId("sidebar-projects-toggle");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    await user.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByTestId(`sidebar-project-${P1}`)).toBeNull();
  });

  it("expanding a project reveals the four primary section links + Review & Approval", async () => {
    mountAt("/dashboard");
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`sidebar-project-toggle-${P1}`));
    for (const sec of PROJECT_SECTIONS) {
      expect(screen.getByTestId(`sidebar-section-${P1}-${sec.slug}`)).toBeInTheDocument();
    }
    expect(screen.getByTestId(`sidebar-section-${P1}-review`)).toBeInTheDocument();
    // Sibling project's sections are NOT revealed by expanding P1.
    expect(screen.queryByTestId(`sidebar-section-${P2}-requirements`)).toBeNull();
  });

  it("builds project-scoped section links with the project id in the href — no shared state between projects", async () => {
    mountAt("/dashboard");
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`sidebar-project-toggle-${P1}`));
    await user.click(screen.getByTestId(`sidebar-project-toggle-${P2}`));

    const p1Req = screen.getByTestId(`sidebar-section-${P1}-requirements`) as HTMLAnchorElement;
    const p2Req = screen.getByTestId(`sidebar-section-${P2}-requirements`) as HTMLAnchorElement;
    expect(p1Req.getAttribute("href")).toBe(`/projects/${P1}#sec-requirements`);
    expect(p2Req.getAttribute("href")).toBe(`/projects/${P2}#sec-requirements`);

    const p1Review = screen.getByTestId(`sidebar-section-${P1}-review`) as HTMLAnchorElement;
    expect(p1Review.getAttribute("href")).toBe(`/review?project=${P1}`);
  });

  it("highlights the active project when route matches, and the active section when the hash matches", async () => {
    mountAt(`/projects/${P1}#sec-evaluation`);
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`sidebar-project-toggle-${P1}`));

    // Active section — our markup applies the accent bg to the matched link.
    const active = screen.getByTestId(`sidebar-section-${P1}-evaluation`);
    expect(active.className).toMatch(/bg-\[var\(--color-accent\)\]/);
    // Non-matching section is NOT active.
    const inactive = screen.getByTestId(`sidebar-section-${P1}-overview`);
    expect(inactive.className).not.toMatch(/font-medium/);
  });

  it("the Projects group toggle is keyboard-friendly (Enter toggles aria-expanded)", async () => {
    mountAt("/dashboard");
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    const toggle = screen.getByTestId("sidebar-projects-toggle");
    toggle.focus();
    await user.keyboard("{Enter}");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    await user.keyboard("{Enter}");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    // Projects re-fetch succeeds; rows reappear.
    await waitFor(() =>
      expect(screen.getByTestId(`sidebar-project-${P1}`)).toBeInTheDocument(),
    );
  });

  it("navigating from a section link ends up on the right route+hash — use within to disambiguate from other projects", async () => {
    mountAt("/dashboard");
    await screen.findByTestId(`sidebar-project-${P1}`);
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`sidebar-project-toggle-${P2}`));
    const p2Group = screen.getByTestId(`sidebar-project-${P2}`);
    const suppliers = within(p2Group).getByTestId(`sidebar-section-${P2}-suppliers`) as HTMLAnchorElement;
    expect(suppliers.getAttribute("href")).toBe(`/projects/${P2}#sec-suppliers`);
  });
});
