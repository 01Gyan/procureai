import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "44444444-4444-4444-4444-444444444444";
const BOQ_ID = "b0000000-0000-0000-0000-000000000044";
const SUP_A = "ssssssss-0000-0000-0000-00000000000a";
const SUP_B = "ssssssss-0000-0000-0000-00000000000b";
const FLAG_OPEN = "ffffffff-0000-0000-0000-000000000001";
const FLAG_OK = "ffffffff-0000-0000-0000-000000000002";

const PROJECT = {
  id: PROJECT_ID, name: "Slice 4", description: null, status: "draft",
  created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
};
const BOQ_ITEM = {
  id: BOQ_ID, project_id: PROJECT_ID, source_document_id: "d",
  line_no: 1, item_code: "BOQ-001", description: "MCCB 100A",
  specification: null, quantity: "10.0000", unit: "pcs",
  source_ref: null, warnings: null,
  created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
};

const ELIGIBLE = {
  supplier_id: SUP_A, supplier_name: "Volteq",
  eligibility: { status: "eligible", gate_reasons: [], pending_reasons: [] },
  risks: {
    mandatory_non_compliance: [], non_mandatory_non_compliance: [],
    unknown_attributes: [], open_anomalies: [], data_gaps: [], single_source_items: [],
  },
};
const INELIGIBLE = {
  supplier_id: SUP_B, supplier_name: "Northstar",
  eligibility: {
    status: "ineligible",
    gate_reasons: [{
      attribute: "poles", line_no: 1,
      required_source_ref: { page_no: 2, line_no: 7 },
      quoted_source_ref: { page_no: 1, line_no: 3 },
      reason: "value_mismatch",
    }],
    pending_reasons: [],
  },
  risks: {
    mandatory_non_compliance: [{
      attribute: "poles", line_no: 1, quoted_value: "3",
      required_source_ref: { page_no: 2, line_no: 7 },
      quoted_source_ref: { page_no: 1, line_no: 3 },
      reason: "value_mismatch",
    }],
    non_mandatory_non_compliance: [],
    unknown_attributes: [], open_anomalies: [], data_gaps: [], single_source_items: [],
  },
};

const SCORE_ELIGIBLE = {
  supplier_id: SUP_A, supplier_name: "Volteq",
  eligibility: ELIGIBLE.eligibility,
  scoreable: true,
  cost: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
  compliance: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
  delivery: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
  warranty: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
  risk: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
  weighted_score: "100.00",
  incomputable_reasons: [],
};
const SCORE_INELIGIBLE = {
  supplier_id: SUP_B, supplier_name: "Northstar",
  eligibility: INELIGIBLE.eligibility,
  scoreable: false,
  cost: { value: null, uncomputable_reason: "supplier_ineligible", uncomputable_detail: null },
  compliance: { value: null, uncomputable_reason: "supplier_ineligible", uncomputable_detail: null },
  delivery: { value: null, uncomputable_reason: "supplier_ineligible", uncomputable_detail: null },
  warranty: { value: null, uncomputable_reason: "supplier_ineligible", uncomputable_detail: null },
  risk: { value: null, uncomputable_reason: "supplier_ineligible", uncomputable_detail: null },
  weighted_score: null,
  incomputable_reasons: ["supplier_ineligible"],
};

const FLAG_OPEN_ROW = {
  id: FLAG_OPEN, project_id: PROJECT_ID, boq_item_id: BOQ_ID, quote_item_id: "q1",
  method: "mad", score: "-3.100", reason: "low_outlier_vs_peers",
  status: "open", provisional: false, peer_group_size: 3,
  reviewed_by: null, reviewed_at: null, notes: null,
  created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
  unit_price: "100.00", currency: "USD",
  peer_median_price: "300.00", peer_price_count: 2,
};
const FLAG_OK_ROW = { ...FLAG_OPEN_ROW, id: FLAG_OK, status: "reviewed_ok", reviewed_by: "Gyan" };
const FLAG_INSUFFICIENT = {
  ...FLAG_OPEN_ROW, id: "ffffffff-0000-0000-0000-000000000003",
  peer_median_price: null, peer_price_count: 1,
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" },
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

function fullHandler(overrides: {
  suppliers?: unknown[];
  scores?: unknown[];
  flags?: unknown[];
} = {}): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, []);
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "d" });
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "d" });
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        flags: overrides.flags ?? [],
        disclaimer: "Anomaly disclaimer.",
      });
    if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        suppliers: overrides.suppliers ?? [],
        project_warnings: [],
        disclaimer: "RiskGraph disclaimer.",
      });
    if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        cost_basis: "landed_cost",
        cost_basis_detail: null,
        suppliers: overrides.scores ?? [],
        weights: {
          cost: "0.35", compliance: "0.30", delivery: "0.15",
          warranty: "0.10", risk: "0.10",
        },
        disclaimer: "DT disclaimer.",
      });
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

function rowFor(attr: string, id: string): HTMLElement {
  const rows = screen.getAllByRole("row") as HTMLElement[];
  const found = rows.find((r) => r.getAttribute(attr) === id);
  if (!found) throw new Error(`no row ${attr}=${id}`);
  return found;
}

describe("<ProjectDetail /> slice 4 — RiskGraph, DecisionTrace, Anomaly", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    try { localStorage.removeItem("procureai.reviewerName"); } catch { /* ignore */ }
  });
  afterEach(() => vi.restoreAllMocks());

  // --- RiskGraph ---

  it("renders RiskGraph with eligibility + gate reasons + evidence labels", async () => {
    installFetch(fullHandler({ suppliers: [ELIGIBLE, INELIGIBLE] }));
    mount();
    expect(await screen.findByText("Volteq")).toBeInTheDocument();
    expect(await screen.findByText("Northstar")).toBeInTheDocument();
    // ineligible pill exists in Northstar's panel.
    expect(screen.getByText("ineligible")).toBeInTheDocument();
    // The gate reason surfaces attribute + evidence labels.
    expect(screen.getByText(/gate reasons/i)).toBeInTheDocument();
    expect(screen.getAllByText("BOQ p.2 L7").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("QUOTE p.1 L3").length).toBeGreaterThanOrEqual(1);
  });

  it("surfaces an error from the RiskGraph endpoint without crashing", async () => {
    installFetch((url) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
        return jsonResponse(503, { detail: "riskgraph offline" });
      return fullHandler()(url);
    });
    mount();
    expect(await screen.findByText("Could not load RiskGraph")).toBeInTheDocument();
    expect(await screen.findByText(/riskgraph offline/)).toBeInTheDocument();
  });

  // --- DecisionTrace ---

  it("DecisionTrace shows weights, scoreable row, and uncomputable fallbacks", async () => {
    installFetch(fullHandler({
      suppliers: [ELIGIBLE, INELIGIBLE],
      scores: [SCORE_ELIGIBLE, SCORE_INELIGIBLE],
    }));
    mount();
    await screen.findByTestId("weights");
    const weights = screen.getByTestId("weights").textContent ?? "";
    expect(weights).toContain("cost 0.35");
    expect(weights).toContain("compliance 0.30");
    expect(weights).toContain("delivery 0.15");
    expect(weights).toContain("warranty 0.10");
    expect(weights).toContain("risk 0.10");
    // Cost basis surfaced.
    expect(screen.getByTestId("cost-basis").textContent).toBe("landed_cost");
    // Scoreable row has 100.00 everywhere; ineligible row has em-dashes.
    const scoreable = rowFor("data-scoreable", "true");
    expect(within(scoreable).getAllByText("100.00").length).toBeGreaterThanOrEqual(5);
    const nonScoreable = rowFor("data-scoreable", "false");
    expect(within(nonScoreable).getByText("not scoreable")).toBeInTheDocument();
    // Ineligible row's weighted score is dashed.
    expect(nonScoreable.querySelectorAll("td")[6].textContent).toContain("—");
  });

  // --- Anomaly ---

  it("Anomaly surface shows flagged price + peer median + insufficient-peers honesty", async () => {
    installFetch(fullHandler({
      flags: [FLAG_OPEN_ROW, FLAG_INSUFFICIENT],
    }));
    mount();
    // Two rows share the reason text, so use findAllByText.
    await waitFor(() =>
      expect(screen.getAllByText(/low_outlier_vs_peers/i).length).toBe(2),
    );
    // flagged price + currency
    expect(screen.getAllByText("100.00 USD").length).toBeGreaterThanOrEqual(1);
    // peer median text with count
    expect(screen.getByText("300.00 USD · n=2")).toBeInTheDocument();
    // insufficient peers honesty
    expect(screen.getByText(/— · n=1 \(insufficient peers\)/)).toBeInTheDocument();
  });

  it("Anomaly disposition to reviewed_ok sends review and keeps original finding", async () => {
    let listCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`)) {
        listCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          flags: [listCall === 1 ? FLAG_OPEN_ROW : FLAG_OK_ROW],
          disclaimer: "d",
        });
      }
      if (url.endsWith(`/anomalies/${FLAG_OPEN}/review`) && init?.method === "POST")
        return jsonResponse(200, FLAG_OK_ROW);
      return fullHandler()(url, init);
    });
    try { localStorage.setItem("procureai.reviewerName", "Gyan"); } catch { /* ignore */ }

    mount();
    await screen.findByText(/low_outlier_vs_peers/i);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /mark ok/i }));
    await waitFor(() => {
      expect(screen.getByText("reviewed_ok")).toBeInTheDocument();
    });
    // The flagged price, method, reason are still shown — original finding preserved.
    expect(screen.getByText(/low_outlier_vs_peers/i)).toBeInTheDocument();
    expect(screen.getByText(/mad · z/)).toBeInTheDocument();
    const posts = spy.mock.calls.filter(
      ([u, init]) =>
        (init as RequestInit | undefined)?.method === "POST" &&
        String(u).endsWith(`/anomalies/${FLAG_OPEN}/review`),
    );
    expect(posts).toHaveLength(1);
    try { localStorage.removeItem("procureai.reviewerName"); } catch { /* ignore */ }
  });

  it("Anomaly disposition requires a reviewer name", async () => {
    const spy = installFetch(fullHandler({ flags: [FLAG_OPEN_ROW] }));
    mount();
    await screen.findByText(/low_outlier_vs_peers/i);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /mark ok/i }));
    expect(
      await screen.findByText(/enter a reviewer name/i),
    ).toBeInTheDocument();
    const posts = spy.mock.calls.filter(
      ([u, init]) =>
        (init as RequestInit | undefined)?.method === "POST" &&
        String(u).includes("/review"),
    );
    expect(posts).toHaveLength(0);
  });
});
