import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "55555555-5555-5555-5555-555555555555";
const BOQ_ID = "b0000000-0000-0000-0000-00000000bidl";
const SID_A = "aaaaaaaa-0000-0000-0000-000000000001";
const SID_B = "aaaaaaaa-0000-0000-0000-000000000002";
const Q_ID_A = "11111111-0000-0000-0000-000000000001";
const Q_ID_B = "11111111-0000-0000-0000-000000000002";
const DOC_A = "d0000000-0000-0000-0000-000000000001";
const DOC_B = "d0000000-0000-0000-0000-000000000002";

const PROJECT = {
  id: PROJECT_ID, name: "BidLevel", description: null, status: "draft",
  created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z",
};

const DOCS = [
  { id: DOC_A, project_id: PROJECT_ID, type: "quotation", filename: "q_a.pdf", parse_status: "parsed", created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
  { id: DOC_B, project_id: PROJECT_ID, type: "quotation", filename: "q_b.pdf", parse_status: "parsed", created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
];

const QUOTES = [
  { id: Q_ID_A, project_id: PROJECT_ID, source_document_id: DOC_A, supplier_id: SID_A, supplier_name: "Alpha", line_no: 1, quotation_ref: "QA", description: "x", specification: null, quantity: "10", unit: "pcs", unit_price: "100", currency: "USD", line_total: "1000", discount_pct: "0", tax_pct: "0", freight: "0", lead_time_weeks: 4, warranty_months: 12, exclusions: null, source_ref: { page_no: 2 }, warnings: null, created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
  { id: Q_ID_B, project_id: PROJECT_ID, source_document_id: DOC_B, supplier_id: SID_B, supplier_name: "Bravo", line_no: 1, quotation_ref: "QB", description: "x", specification: null, quantity: "10", unit: "pcs", unit_price: "110", currency: "USD", line_total: "1100", discount_pct: null, tax_pct: null, freight: null, lead_time_weeks: 6, warranty_months: 18, exclusions: null, source_ref: { page_no: 3 }, warnings: null, created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z" },
];

const BOQ_ITEM = {
  id: BOQ_ID, project_id: PROJECT_ID, source_document_id: "boq-doc", line_no: 1,
  item_code: "BOQ-001", description: "MCCB", specification: null,
  quantity: "10", unit: "pcs", source_ref: null, warnings: null,
  created_at: "2026-11-23T10:00:00Z", updated_at: "2026-11-23T10:00:00Z",
};

function landedCell(_supplierId: string, quoteId: string) {
  return {
    quote_item_id: quoteId, item_match_id: `m-${quoteId}`, match_status: "confirmed",
    unit_price: "100", currency: "USD", quoted_quantity: "10", quoted_unit: "pcs",
    line_quoted_subtotal: "1000", line_landed_total: "1000",
    cost_basis: "landed", missing_landed_fields: [], uncomparable_reasons: [],
    unit_mismatch: false, quantity_mismatch: false,
    lead_time_weeks: 4, warranty_months: 12, exclusions: null,
    source_ref: { page_no: 2 },
  };
}

function quotedOnlyCell(quoteId: string) {
  return {
    quote_item_id: quoteId, item_match_id: `m-${quoteId}`, match_status: "confirmed",
    unit_price: "110", currency: "USD", quoted_quantity: "10", quoted_unit: "pcs",
    line_quoted_subtotal: "1100", line_landed_total: null,
    cost_basis: "quoted", missing_landed_fields: ["freight"], uncomparable_reasons: [],
    unit_mismatch: false, quantity_mismatch: false,
    lead_time_weeks: 6, warranty_months: 18, exclusions: null,
    source_ref: { page_no: 3 },
  };
}

function uncomparableCell(quoteId: string, reasons: string[]) {
  return {
    quote_item_id: quoteId, item_match_id: `m-${quoteId}`, match_status: "confirmed",
    unit_price: "100", currency: "USD", quoted_quantity: "5", quoted_unit: "coil",
    line_quoted_subtotal: null, line_landed_total: null,
    cost_basis: "uncomputable", missing_landed_fields: [], uncomparable_reasons: reasons,
    unit_mismatch: reasons.includes("unit_mismatch"),
    quantity_mismatch: reasons.includes("quantity_mismatch"),
    lead_time_weeks: 4, warranty_months: 12, exclusions: null,
    source_ref: { page_no: 2 },
  };
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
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

function baseHandler(bidlevel: {
  suppliers: { supplier_id: string; supplier_name: string; eligibility: string; cost_basis_summary: string }[];
  lines: { boq_item_id: string; line_no: number; item_code: string | null; description: string | null; required_quantity: string | null; required_unit: string | null; cells: (unknown | null)[]; warnings: string[] }[];
}): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, DOCS);
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, QUOTES);
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
      return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
      return jsonResponse(200, { project_id: PROJECT_ID, cost_basis: "uncomputable", cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/reviews`))
      return jsonResponse(200, { project_id: PROJECT_ID, reviews: [], identity_warning: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/bidlevel`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        suppliers: bidlevel.suppliers,
        lines: bidlevel.lines,
        warnings: [],
        disclaimer: "BidLevel disclaimer",
      });
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

describe("<ProjectDetail /> BidLevel", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("renders suppliers as columns with eligibility + cost-basis tags and cells per BOQ line", async () => {
    installFetch(baseHandler({
      suppliers: [
        { supplier_id: SID_A, supplier_name: "Alpha", eligibility: "eligible", cost_basis_summary: "landed" },
        { supplier_id: SID_B, supplier_name: "Bravo", eligibility: "pending", cost_basis_summary: "quoted" },
      ],
      lines: [{
        boq_item_id: BOQ_ID, line_no: 1, item_code: "BOQ-001", description: "MCCB",
        required_quantity: "10", required_unit: "pcs",
        cells: [landedCell(SID_A, Q_ID_A), quotedOnlyCell(Q_ID_B)],
        warnings: [],
      }],
    }));
    mount();
    expect(await screen.findByTestId(`bidlevel-col-${SID_A}`)).toBeInTheDocument();
    expect(screen.getByTestId(`bidlevel-col-${SID_B}`)).toBeInTheDocument();
    // Supplier names appear in both the Items section and the BidLevel header.
    expect(screen.getAllByText("Alpha").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Bravo").length).toBeGreaterThanOrEqual(1);
    const cellA = screen.getByTestId(`bidlevel-cell-${BOQ_ID}-${SID_A}`);
    const cellB = screen.getByTestId(`bidlevel-cell-${BOQ_ID}-${SID_B}`);
    expect(cellA.getAttribute("data-cost-basis")).toBe("landed");
    expect(cellB.getAttribute("data-cost-basis")).toBe("quoted");
    expect(cellA.textContent).toMatch(/LANDED 1000/);
    expect(cellB.textContent).toMatch(/QUOTED 1100/);
    expect(cellB.textContent).toMatch(/missing freight/);
  });

  it("renders '— not quoted' when a cell is null (supplier did not quote this line)", async () => {
    installFetch(baseHandler({
      suppliers: [
        { supplier_id: SID_A, supplier_name: "Alpha", eligibility: "eligible", cost_basis_summary: "landed" },
        { supplier_id: SID_B, supplier_name: "Bravo", eligibility: "pending", cost_basis_summary: "uncomputable" },
      ],
      lines: [{
        boq_item_id: BOQ_ID, line_no: 1, item_code: "BOQ-001", description: "MCCB",
        required_quantity: "10", required_unit: "pcs",
        cells: [landedCell(SID_A, Q_ID_A), null],
        warnings: ["no_confirmed_match_for_line"],
      }],
    }));
    mount();
    const cellB = await screen.findByTestId(`bidlevel-cell-${BOQ_ID}-${SID_B}`);
    expect(cellB.textContent).toMatch(/— not quoted/);
    expect(cellB.getAttribute("data-cost-basis")).toBeNull();
  });

  it("renders uncomparable cells with the reason tag and no totals", async () => {
    installFetch(baseHandler({
      suppliers: [
        { supplier_id: SID_A, supplier_name: "Alpha", eligibility: "eligible", cost_basis_summary: "uncomputable" },
      ],
      lines: [{
        boq_item_id: BOQ_ID, line_no: 1, item_code: "BOQ-001", description: "MCCB",
        required_quantity: "10", required_unit: "pcs",
        cells: [uncomparableCell(Q_ID_A, ["unit_mismatch"])],
        warnings: [],
      }],
    }));
    mount();
    const cellA = await screen.findByTestId(`bidlevel-cell-${BOQ_ID}-${SID_A}`);
    expect(cellA.getAttribute("data-cost-basis")).toBe("uncomputable");
    expect(cellA.textContent?.toLowerCase()).toMatch(/uncomparable/);
    expect(cellA.textContent?.toLowerCase()).toMatch(/unit_mismatch/);
    expect(cellA.textContent).not.toMatch(/LANDED/);
    expect(cellA.textContent).not.toMatch(/QUOTED \d/);
  });

  it("surfaces per-line warnings (cross_currency_in_line) in the BOQ row", async () => {
    installFetch(baseHandler({
      suppliers: [
        { supplier_id: SID_A, supplier_name: "Alpha", eligibility: "eligible", cost_basis_summary: "uncomputable" },
      ],
      lines: [{
        boq_item_id: BOQ_ID, line_no: 1, item_code: "BOQ-001", description: "MCCB",
        required_quantity: "10", required_unit: "pcs",
        cells: [uncomparableCell(Q_ID_A, ["currency_mismatch_with_line_group"])],
        warnings: ["cross_currency_in_line:EUR,USD"],
      }],
    }));
    mount();
    const row = await screen.findByTestId(`bidlevel-row-${BOQ_ID}`);
    expect(row.textContent).toMatch(/cross_currency_in_line:EUR,USD/);
  });

  it("shows empty-state when there is nothing to compare", async () => {
    installFetch(baseHandler({ suppliers: [], lines: [] }));
    mount();
    expect(await screen.findByText(/Nothing to compare yet/i)).toBeInTheDocument();
  });
});
