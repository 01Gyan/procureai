import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "33333333-3333-3333-3333-333333333333";
const BOQ_ID = "b0000000-0000-0000-0000-000000000099";
const CHK_C = "cccccccc-0000-0000-0000-000000000001"; // compliant
const CHK_N = "cccccccc-0000-0000-0000-000000000002"; // non_compliant
const CHK_U = "cccccccc-0000-0000-0000-000000000003"; // unknown
const CHK_O = "cccccccc-0000-0000-0000-000000000004"; // non_compliant w/ compliant override

const PROJECT = {
  id: PROJECT_ID,
  name: "SpecCheck slice",
  description: null,
  status: "draft",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const BOQ_ITEM = {
  id: BOQ_ID,
  project_id: PROJECT_ID,
  source_document_id: "d",
  line_no: 1,
  item_code: "BOQ-001",
  description: "MCCB 100A",
  specification: null,
  quantity: "10.0000",
  unit: "pcs",
  source_ref: null,
  warnings: null,
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

function mkCheck(partial: Partial<Record<string, unknown>> & { id: string }) {
  return {
    project_id: PROJECT_ID,
    boq_item_id: BOQ_ID,
    quote_item_id: "q",
    item_match_id: "m",
    attribute: "voltage",
    required_value: "415V",
    quoted_value: "415V",
    result: "compliant",
    override_result: null,
    override_reason: null,
    effective_result: "compliant",
    reason: "exact_match",
    mandatory: true,
    provisional: false,
    rule_applied: null,
    required_source_ref: { page_no: 2, line_no: 7, dataset: "boq_attributes.json" },
    quoted_source_ref: { page_no: 1, line_no: 3, dataset: "datasheets.json" },
    reviewed_by: null,
    reviewed_at: null,
    notes: null,
    created_at: "2026-11-02T10:00:00Z",
    updated_at: "2026-11-02T10:00:00Z",
    ...partial,
  };
}

const COMPLIANT = mkCheck({ id: CHK_C, attribute: "voltage" });
const NON_COMPLIANT = mkCheck({
  id: CHK_N,
  attribute: "poles",
  result: "non_compliant",
  effective_result: "non_compliant",
  required_value: "4",
  quoted_value: "3",
  reason: "value_mismatch",
});
const UNKNOWN = mkCheck({
  id: CHK_U,
  attribute: "ip_rating",
  result: "unknown",
  effective_result: "unknown",
  quoted_value: null,
  reason: "missing_quoted_value",
});
const OVERRIDDEN = mkCheck({
  id: CHK_O,
  attribute: "voltage",
  result: "non_compliant",
  override_result: "compliant",
  override_reason: "rev B datasheet",
  effective_result: "compliant",
  reviewed_by: "Gyan",
});

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/projects/${PROJECT_ID}`]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
function installFetch(handler: FetchHandler) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      return Promise.resolve(handler(url, init));
    },
  );
}

function defaultHandler(checks: unknown[]): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, []);
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        matches: [],
        disclaimer: "d",
      });
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        checks,
        disclaimer: "SpecCheck compares quoted attribute values against the BOQ's stated requirements.",
      });
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

function rowFor(id: string): HTMLElement {
  const rows = screen.getAllByRole("row") as HTMLElement[];
  const found = rows.find((r) => r.getAttribute("data-check-id") === id);
  if (!found) throw new Error(`no row for check ${id}`);
  return found;
}

describe("<ProjectDetail /> SpecCheck", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });
  afterEach(() => vi.restoreAllMocks());

  it("renders compliant, non_compliant and unknown with distinct pills", async () => {
    installFetch(defaultHandler([COMPLIANT, NON_COMPLIANT, UNKNOWN]));
    mount();
    await screen.findByText("voltage");
    const compliantRow = rowFor(CHK_C);
    const nonRow = rowFor(CHK_N);
    const unknownRow = rowFor(CHK_U);
    expect(compliantRow.getAttribute("data-effective")).toBe("compliant");
    expect(nonRow.getAttribute("data-effective")).toBe("non_compliant");
    expect(unknownRow.getAttribute("data-effective")).toBe("unknown");
    expect(within(compliantRow).getByText("compliant")).toBeInTheDocument();
    expect(within(nonRow).getByText("non_compliant")).toBeInTheDocument();
    expect(within(unknownRow).getByText("unknown")).toBeInTheDocument();
  });

  it("never represents unknown as compliant — quoted_value null stays unknown", async () => {
    installFetch(defaultHandler([UNKNOWN]));
    mount();
    await screen.findByText("ip_rating");
    const row = rowFor(CHK_U);
    expect(row.getAttribute("data-effective")).toBe("unknown");
    // No "compliant" pill in the row.
    expect(within(row).queryByText("compliant")).toBeNull();
    // The reason surfaces that the quoted value was missing.
    expect(within(row).getByText(/missing_quoted_value/)).toBeInTheDocument();
  });

  it("displays the automated result alongside the reviewer override", async () => {
    installFetch(defaultHandler([OVERRIDDEN]));
    mount();
    await screen.findByText("voltage");
    const row = rowFor(CHK_O);
    expect(row.getAttribute("data-effective")).toBe("compliant");
    const banner = within(row).getByTestId("override-banner");
    // AUTO: non_compliant must be visible so the original evidence is preserved.
    expect(banner).toHaveTextContent(/AUTO:\s*non_compliant/);
    expect(banner).toHaveTextContent(/Gyan/);
  });

  it("surfaces EvidenceLinks built from required and quoted source refs", async () => {
    installFetch(defaultHandler([COMPLIANT]));
    mount();
    await screen.findByText("voltage");
    const row = rowFor(CHK_C);
    expect(within(row).getByText("BOQ p.2 L7")).toBeInTheDocument();
    expect(within(row).getByText("QUOTE p.1 L3")).toBeInTheDocument();
  });

  it("refuses to save an override without a reviewer name", async () => {
    const spy = installFetch(defaultHandler([NON_COMPLIANT]));
    mount();
    await screen.findByText("poles");
    const row = rowFor(CHK_N);
    const user = userEvent.setup();
    await user.click(within(row).getByRole("button", { name: /^override$/i }));
    // Expanded form is rendered below; the Save button is disabled without a reviewer.
    const save = screen.getByRole("button", { name: /save override/i });
    expect(save).toBeDisabled();
    // No POST to /override happened.
    const posts = spy.mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(posts.filter((c) => String(c[0]).includes("/override"))).toHaveLength(0);
  });

  it("saves an override and refreshes the list without losing the automated result", async () => {
    let listCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`)) {
        listCall += 1;
        const row =
          listCall === 1
            ? NON_COMPLIANT
            : { ...NON_COMPLIANT, override_result: "compliant", effective_result: "compliant", reviewed_by: "Gyan" };
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [row], disclaimer: "d" });
      }
      if (url.endsWith(`/compliance-checks/${CHK_N}/override`) && init?.method === "POST") {
        return jsonResponse(200, {
          id: CHK_N,
          project_id: PROJECT_ID,
          attribute: "poles",
          result: "non_compliant",
          override_result: "compliant",
          effective_result: "compliant",
          override_reason: "spec extension",
          reviewed_by: "Gyan",
          reviewed_at: "2026-11-02T10:05:00Z",
          notes: null,
          identity_verified: false,
          identity_warning: "label only",
        });
      }
      return defaultHandler([NON_COMPLIANT])(url, init);
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }
    mount();
    await screen.findByText("poles");
    const user = userEvent.setup();
    const row = rowFor(CHK_N);
    await user.click(within(row).getByRole("button", { name: /^override$/i }));
    // Choose compliant (already defaulted) + save.
    await user.click(screen.getByRole("button", { name: /save override/i }));
    await waitFor(() => {
      // Row now carries an override banner — AUTO: non_compliant preserved.
      const r = rowFor(CHK_N);
      expect(r.getAttribute("data-effective")).toBe("compliant");
      expect(within(r).getByTestId("override-banner")).toHaveTextContent(/AUTO:\s*non_compliant/);
    });
    const posts = spy.mock.calls.filter(
      ([u, init]) =>
        (init as RequestInit | undefined)?.method === "POST" &&
        String(u).includes("/override"),
    );
    expect(posts).toHaveLength(1);
  });

  it("clears an existing override", async () => {
    let listCall = 0;
    installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`)) {
        listCall += 1;
        const row =
          listCall === 1
            ? OVERRIDDEN
            : { ...OVERRIDDEN, override_result: null, effective_result: "non_compliant" };
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [row], disclaimer: "d" });
      }
      if (url.endsWith(`/compliance-checks/${CHK_O}/override`) && init?.method === "POST") {
        return jsonResponse(200, {
          id: CHK_O,
          project_id: PROJECT_ID,
          attribute: "voltage",
          result: "non_compliant",
          override_result: null,
          effective_result: "non_compliant",
          override_reason: null,
          reviewed_by: "Gyan",
          reviewed_at: "2026-11-02T10:06:00Z",
          notes: null,
          identity_verified: false,
          identity_warning: "label only",
        });
      }
      return defaultHandler([OVERRIDDEN])(url, init);
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }
    mount();
    await screen.findByText("voltage");
    const user = userEvent.setup();
    const row = rowFor(CHK_O);
    await user.click(within(row).getByRole("button", { name: /edit override/i }));
    await user.click(screen.getByRole("button", { name: /clear override/i }));
    await waitFor(() => {
      const r = rowFor(CHK_O);
      expect(r.getAttribute("data-effective")).toBe("non_compliant");
      expect(within(r).queryByTestId("override-banner")).toBeNull();
    });
  });

  it("running SpecCheck refreshes the list and preserves active overrides", async () => {
    let listCall = 0;
    installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`)) {
        listCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          checks: [OVERRIDDEN], // same row both reads — override preserved
          disclaimer: "d",
        });
      }
      if (url.endsWith(`/projects/${PROJECT_ID}/speccheck/run`) && init?.method === "POST") {
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          mode: "confirmed",
          rows_created: 0,
          rows_updated: 0,
          rows_preserved_reviewed: 1,
          counts_by_result: { compliant: 0, non_compliant: 1, unknown: 0 },
          warnings: [],
          disclaimer: "d",
        });
      }
      return defaultHandler([OVERRIDDEN])(url, init);
    });
    mount();
    await screen.findByText("voltage");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /run speccheck/i }));
    await waitFor(() =>
      expect(screen.getByText(/preserved:\s*1/)).toBeInTheDocument(),
    );
    // Override banner must still be present after re-run.
    const r = rowFor(CHK_O);
    expect(within(r).getByTestId("override-banner")).toHaveTextContent(/AUTO:\s*non_compliant/);
  });

  it("surfaces unseeded-BOQ warnings on the status line when SpecCheck returns zero rows", async () => {
    installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`)) {
        return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "d" });
      }
      if (url.endsWith(`/projects/${PROJECT_ID}/speccheck/run`) && init?.method === "POST") {
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          mode: "confirmed",
          rows_created: 0,
          rows_updated: 0,
          rows_preserved_reviewed: 0,
          counts_by_result: { compliant: 0, non_compliant: 0, unknown: 0 },
          warnings: [
            "no_requirements_for_boq_line:1",
            "no_requirements_for_boq_line:2",
          ],
          disclaimer: "d",
        });
      }
      return defaultHandler([])(url, init);
    });
    mount();
    // Empty-state renders first; click Run SpecCheck.
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /run speccheck/i }));
    // The aggregated warning text must appear on the status line, naming the
    // specific BOQ lines and pointing at the attribute-seed step.
    expect(
      await screen.findByText(
        /BOQ lines 1, 2 have no seeded requirements — upload the attribute-seed files/i,
      ),
    ).toBeInTheDocument();
  });

  it("surfaces a backend error on the compliance-checks endpoint", async () => {
    installFetch((url) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
        return jsonResponse(500, { detail: "speccheck storage error" });
      return defaultHandler([])(url);
    });
    mount();
    expect(await screen.findByText("Could not load SpecCheck results")).toBeInTheDocument();
    expect(await screen.findByText(/speccheck storage error/)).toBeInTheDocument();
  });

  it("empty-state when no compliance checks exist", async () => {
    installFetch(defaultHandler([]));
    mount();
    expect(await screen.findByText("No compliance findings yet")).toBeInTheDocument();
  });
});
