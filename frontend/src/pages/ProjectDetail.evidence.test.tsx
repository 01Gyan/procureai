import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "44444444-4444-4444-4444-444444444444";
const BOQ_DOC = "b0cccccc-0000-0000-0000-00000000bdoc";
const QUO_DOC_A = "a0000000-0000-0000-0000-0000000000aa";
const QUO_DOC_B = "b0000000-0000-0000-0000-0000000000bb";
const BOQ_ITEM_ID = "b1111111-0000-0000-0000-000000000001";
const QUO_ITEM_A = "q1111111-0000-0000-0000-00000000000a";
const QUO_ITEM_B = "q1111111-0000-0000-0000-00000000000b";
const CHECK_A = "cccccccc-0000-0000-0000-00000000000a";
const CHECK_B = "cccccccc-0000-0000-0000-00000000000b";

const PROJECT = {
  id: PROJECT_ID,
  name: "Evidence viewer",
  description: null,
  status: "draft",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const DOCS = [
  { id: BOQ_DOC, project_id: PROJECT_ID, type: "boq", filename: "boq.pdf", parse_status: "parsed", created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z" },
  { id: QUO_DOC_A, project_id: PROJECT_ID, type: "quotation", filename: "quotation_meridian.pdf", parse_status: "parsed", created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z" },
  { id: QUO_DOC_B, project_id: PROJECT_ID, type: "quotation", filename: "quotation_volteq.pdf", parse_status: "parsed", created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z" },
];

const BOQ_ITEM = {
  id: BOQ_ITEM_ID, project_id: PROJECT_ID, source_document_id: BOQ_DOC,
  line_no: 1, item_code: "BOQ-001", description: "MCCB", specification: null,
  quantity: "1.0000", unit: "pcs", source_ref: null, warnings: null,
  created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
};

const QUOTE_ITEMS = [
  { id: QUO_ITEM_A, project_id: PROJECT_ID, source_document_id: QUO_DOC_A, supplier_id: "s-a", supplier_name: "Meridian", line_no: 1, quotation_ref: "QA", description: "MCCB", specification: null, quantity: "1", unit: "pcs", unit_price: "100", currency: "USD", line_total: "100", discount_pct: null, tax_pct: null, freight: null, lead_time_weeks: 4, warranty_months: 12, exclusions: null, source_ref: null, warnings: null, created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z" },
  { id: QUO_ITEM_B, project_id: PROJECT_ID, source_document_id: QUO_DOC_B, supplier_id: "s-b", supplier_name: "Volteq", line_no: 1, quotation_ref: "QB", description: "MCCB", specification: null, quantity: "1", unit: "pcs", unit_price: "110", currency: "USD", line_total: "110", discount_pct: null, tax_pct: null, freight: null, lead_time_weeks: 4, warranty_months: 12, exclusions: null, source_ref: null, warnings: null, created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z" },
];

function mkCheck(id: string, quoteId: string, quoPage: number) {
  return {
    id, project_id: PROJECT_ID,
    boq_item_id: BOQ_ITEM_ID,
    quote_item_id: quoteId,
    item_match_id: `m-${id}`,
    attribute: "voltage", required_value: "415V", quoted_value: "415V",
    result: "compliant", override_result: null, override_reason: null,
    effective_result: "compliant", reason: "exact_match",
    mandatory: true, provisional: false, rule_applied: null,
    required_source_ref: { page_no: 2, line_no: 7, dataset: "boq_attributes.json" },
    quoted_source_ref: { page_no: quoPage, line_no: 3, dataset: "datasheets.json" },
    reviewed_by: null, reviewed_at: null, notes: null,
    created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
  };
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function pdfResponse(): Response {
  return new Response(new Blob([new Uint8Array([0x25, 0x50, 0x44, 0x46])], { type: "application/pdf" }), {
    status: 200, headers: { "Content-Type": "application/pdf" },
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

function baseHandler(
  checks: Array<ReturnType<typeof mkCheck>>,
  contentOverride?: (url: string) => Response | null,
): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, DOCS);
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, QUOTE_ITEMS);
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return jsonResponse(200, { project_id: PROJECT_ID, checks, disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
      return jsonResponse(200, { project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
      return jsonResponse(200, { project_id: PROJECT_ID, cost_basis: "uncomputable", cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "" });
    if (contentOverride) {
      const r = contentOverride(url);
      if (r) return r;
    }
    if (url.includes("/content")) return pdfResponse();
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

// jsdom lacks URL.createObjectURL by default — install deterministic stubs
// for the whole file. Kept at module scope so React Testing Library's
// unmount cleanup (fired via afterEach by @testing-library/react) can still
// find the functions when a test's dialog tears down.
const revokeMock = vi.fn(() => undefined);
(URL as unknown as { createObjectURL: (b: Blob) => string }).createObjectURL = vi.fn(
  () => `blob:test://${Math.random().toString(16).slice(2)}`,
);
(URL as unknown as { revokeObjectURL: (u: string) => void }).revokeObjectURL = revokeMock;

describe("<ProjectDetail /> evidence viewer", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    revokeMock.mockClear();
  });
  afterEach(() => vi.restoreAllMocks());

  it("resolves the BOQ document from the check's boq_item_id and opens the viewer", async () => {
    const checks = [mkCheck(CHECK_A, QUO_ITEM_A, 1)];
    const spy = installFetch(baseHandler(checks));
    mount();

    const link = await screen.findByTestId(`check-evidence-req-${CHECK_A}`);
    const user = userEvent.setup();
    await user.click(link);

    await screen.findByTestId("evidence-dialog");
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith(`/projects/${PROJECT_ID}/documents/${BOQ_DOC}/content`))).toBe(true),
    );
    const iframe = await screen.findByTestId("evidence-dialog-iframe");
    expect(iframe.getAttribute("src")).toMatch(/^blob:.*#page=2$/);
    expect(screen.getByTestId("evidence-dialog-source").textContent).toContain("boq.pdf");
    expect(screen.getByTestId("evidence-dialog-source").textContent).toMatch(/PAGE 2/);
  });

  it("resolves the correct datasheet document per-check when multiple quotations exist", async () => {
    const checks = [
      mkCheck(CHECK_A, QUO_ITEM_A, 1),  // → Meridian doc
      mkCheck(CHECK_B, QUO_ITEM_B, 4),  // → Volteq doc
    ];
    const spy = installFetch(baseHandler(checks));
    mount();

    const quoLinkB = await screen.findByTestId(`check-evidence-quo-${CHECK_B}`);
    const user = userEvent.setup();
    await user.click(quoLinkB);
    await screen.findByTestId("evidence-dialog");
    await waitFor(() =>
      expect(spy.mock.calls.some(([u]) => String(u).endsWith(`/projects/${PROJECT_ID}/documents/${QUO_DOC_B}/content`))).toBe(true),
    );
    // Importantly, the Meridian doc was NOT fetched for this click.
    expect(spy.mock.calls.filter(([u]) => String(u).endsWith(`/projects/${PROJECT_ID}/documents/${QUO_DOC_A}/content`)).length).toBe(0);
    expect(screen.getByTestId("evidence-dialog-source").textContent).toContain("quotation_volteq.pdf");
    expect(screen.getByTestId("evidence-dialog-source").textContent).toMatch(/PAGE 4/);
  });

  it("renders an inert span when the document can't be resolved (e.g. unknown source_document_id)", async () => {
    const orphanCheck = {
      ...mkCheck(CHECK_A, QUO_ITEM_A, 1),
      boq_item_id: "no-such-boq-id",  // boqById cannot resolve → document unknown
    };
    installFetch(baseHandler([orphanCheck]));
    mount();

    // Req side is inert; quote side still resolves normally.
    const inert = await screen.findByTestId(`check-evidence-req-${CHECK_A}`);
    expect(inert.tagName.toLowerCase()).toBe("span");
    expect(inert.getAttribute("title")).toMatch(/no preview available/i);
    // Clicking does nothing (no dialog opens).
    const user = userEvent.setup();
    await user.click(inert);
    expect(screen.queryByTestId("evidence-dialog")).toBeNull();
  });

  it("closes the dialog on the close button and revokes the blob URL", async () => {
    const checks = [mkCheck(CHECK_A, QUO_ITEM_A, 1)];
    installFetch(baseHandler(checks));
    mount();

    const link = await screen.findByTestId(`check-evidence-req-${CHECK_A}`);
    const user = userEvent.setup();
    await user.click(link);
    await screen.findByTestId("evidence-dialog-iframe");

    await user.click(screen.getByTestId("evidence-dialog-close"));
    await waitFor(() => expect(screen.queryByTestId("evidence-dialog")).toBeNull());
    expect(revokeMock).toHaveBeenCalled();
  });

  it("shows a 404 error state without pretending the document opened", async () => {
    const checks = [mkCheck(CHECK_A, QUO_ITEM_A, 1)];
    installFetch(
      baseHandler(checks, (url) => {
        if (url.includes("/content")) return jsonResponse(404, { detail: "missing" });
        return null;
      }),
    );
    mount();

    const link = await screen.findByTestId(`check-evidence-req-${CHECK_A}`);
    const user = userEvent.setup();
    await user.click(link);

    const err = await screen.findByTestId("evidence-dialog-error");
    expect(err.textContent).toMatch(/not found/i);
    expect(screen.queryByTestId("evidence-dialog-iframe")).toBeNull();
  });

  it("surfaces the re-upload message when /content returns 410 file_missing_after_restart", async () => {
    const checks = [mkCheck(CHECK_A, QUO_ITEM_A, 1)];
    installFetch(
      baseHandler(checks, (url) => {
        if (url.includes("/content"))
          return jsonResponse(410, { detail: "file_missing_after_restart" });
        return null;
      }),
    );
    mount();

    const link = await screen.findByTestId(`check-evidence-req-${CHECK_A}`);
    const user = userEvent.setup();
    await user.click(link);

    const err = await screen.findByTestId("evidence-dialog-error");
    expect(err.textContent).toMatch(/re-upload/i);
    expect(err.textContent).toMatch(/ephemeral storage/i);
    expect(screen.queryByTestId("evidence-dialog-iframe")).toBeNull();
  });
});
