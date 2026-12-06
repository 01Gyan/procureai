import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import ProjectSuppliers from "./ProjectSuppliers";
import ProjectSchedule from "./ProjectSchedule";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const pending = () => json(503, { detail: "feature_pending_migration", migration: "20261207_0013" });

function wire(routes: Record<string, () => Response>) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    const key = `${init?.method ?? "GET"} ${path}`;
    calls.push(key);
    if (path.startsWith("/auth/csrf")) return Promise.resolve(json(200, { csrf_token: "t" }));
    return Promise.resolve(routes[key]?.() ?? json(200, []));
  });
  return calls;
}

const mount = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

describe("<ProjectSuppliers />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("marks supplier collaboration as pending migration 0013 and offers no actions", async () => {
    wire({ "GET /projects/p1/supplier-access": pending });
    mount(<ProjectSuppliers projectId="p1" enabled />);
    expect(await screen.findByTestId("project-suppliers-pending")).toHaveTextContent("20261207_0013");
    expect(screen.queryByTestId("invite-supplier-send")).toBeNull();
  });

  it("says honestly when no supplier organisation exists", async () => {
    wire({ "GET /supplier-organizations": () => json(200, []) });
    mount(<ProjectSuppliers projectId="p1" enabled />);
    expect(await screen.findByTestId("no-supplier-orgs")).toBeInTheDocument();
  });

  it("invites a supplier organisation that is not yet invited", async () => {
    const calls = wire({
      "GET /supplier-organizations": () => json(200, [{ id: "s1", name: "Volt Co" }, { id: "s2", name: "Amp Ltd" }]),
      "GET /projects/p1/supplier-access": () => json(200, [{ id: "a2", project_id: "p1", supplier_organization_id: "s2",
        supplier_id: null, status: "accepted", message: null, response_due_at: null, share_compliance_feedback: false,
        responded_at: null, submitted_at: null, supplier_name: "Amp Ltd" }]),
      "POST /projects/p1/supplier-access": () => json(201, {}),
    });
    mount(<ProjectSuppliers projectId="p1" enabled />);
    const select = await screen.findByTestId("invite-supplier-org");
    await waitFor(() => expect(select.querySelectorAll("option").length).toBe(2)); // "Select…" + Volt Co (Amp already invited)
    fireEvent.change(select, { target: { value: "s1" } });
    fireEvent.click(screen.getByTestId("invite-supplier-send"));
    await waitFor(() => expect(calls).toContain("POST /projects/p1/supplier-access"));
    expect(screen.getByTestId("supplier-access-table")).toHaveTextContent("Amp Ltd");
  });
});

describe("<ProjectSchedule />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("marks milestones and delivery history as pending migration 0013", async () => {
    wire({ "GET /projects/p1/milestones": pending });
    mount(<ProjectSchedule projectId="p1" enabled />);
    expect(await screen.findByTestId("project-schedule-pending")).toHaveTextContent("20261207_0013");
  });

  it("adds a milestone once the tables exist", async () => {
    const calls = wire({ "POST /projects/p1/milestones": () => json(201, {}) });
    mount(<ProjectSchedule projectId="p1" enabled />);
    fireEvent.change(await screen.findByTestId("milestone-name"), { target: { value: "Energisation" } });
    fireEvent.change(screen.getByTestId("milestone-due"), { target: { value: "2027-03-01" } });
    fireEvent.click(screen.getByTestId("milestone-add"));
    await waitFor(() => expect(calls).toContain("POST /projects/p1/milestones"));
  });
});
