import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (
  url: string,
  init?: RequestInit,
) => Response | Promise<Response>;

const PROJECT_ID = "11111111-1111-1111-1111-111111111111";
const DOC_ID = "aaaaaaaa-0000-0000-0000-000000000001";
const SUPPLIER_A = "bbbbbbbb-0000-0000-0000-00000000000a";
const SUPPLIER_B = "bbbbbbbb-0000-0000-0000-00000000000b";
const QUOTE_ITEM_ID = "cccccccc-0000-0000-0000-000000000001";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mountAt(path: string) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects/:id" element={<ProjectDetail />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function installFetch(handler: FetchHandler) {
  return vi
    .spyOn(globalThis, "fetch")
    .mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      return Promise.resolve(handler(url, init));
    });
}

const BASE_PROJECT = {
  id: PROJECT_ID,
  name: "Supplier-link fixture project",
  description: null,
  status: "draft",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const QUOTATION_DOC = {
  id: DOC_ID,
  project_id: PROJECT_ID,
  type: "quotation",
  filename: "sample_quotation.pdf",
  parse_status: "parsed",
  created_at: "2026-11-02T11:00:00Z",
  updated_at: "2026-11-02T11:00:00Z",
};

const BOQ_DOC = {
  id: "aaaaaaaa-0000-0000-0000-000000000099",
  project_id: PROJECT_ID,
  type: "boq",
  filename: "sample_boq.pdf",
  parse_status: "parsed",
  created_at: "2026-11-02T10:30:00Z",
  updated_at: "2026-11-02T10:30:00Z",
};

const UNLINKED_QUOTE_ITEM = {
  id: QUOTE_ITEM_ID,
  project_id: PROJECT_ID,
  source_document_id: DOC_ID,
  supplier_id: null as string | null,
  supplier_name: null as string | null,
  line_no: 1,
  quotation_ref: "QT-FIXTURE",
  description: "Sample quote line",
  specification: null,
  quantity: "10",
  unit: "Nos",
  unit_price: "100",
  currency: "INR",
  line_total: "1000",
  discount_pct: null,
  tax_pct: null,
  freight: null,
  lead_time_weeks: 4,
  warranty_months: 12,
  exclusions: null,
  source_ref: null,
  warnings: null,
  created_at: "2026-11-02T11:00:00Z",
  updated_at: "2026-11-02T11:00:00Z",
};

const SUPPLIER_A_ROW = {
  id: SUPPLIER_A,
  name: "Vendor Alpha",
  contact: null,
  created_at: "2026-11-01T09:00:00Z",
  updated_at: "2026-11-01T09:00:00Z",
};

const SUPPLIER_B_ROW = {
  id: SUPPLIER_B,
  name: "Vendor Beta",
  contact: null,
  created_at: "2026-11-01T09:00:00Z",
  updated_at: "2026-11-01T09:00:00Z",
};

function envelopeHandlersFor(
  calls: string[],
  state: {
    quoteItems: typeof UNLINKED_QUOTE_ITEM;
    documents: Array<typeof QUOTATION_DOC | typeof BOQ_DOC>;
    suppliers: Array<typeof SUPPLIER_A_ROW>;
  },
): FetchHandler {
  return (url, init) => {
    const method = init?.method ?? "GET";
    calls.push(`${method} ${url}`);
    if (url.endsWith("/projects")) return jsonResponse(200, [BASE_PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`))
      return jsonResponse(200, state.documents);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`))
      return jsonResponse(200, [state.quoteItems]);
    if (url.endsWith("/suppliers") && method === "GET")
      return jsonResponse(200, state.suppliers);
    // Shaped envelopes for subsection renderers.
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, { project_id: PROJECT_ID, matches: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/compliance-checks`))
      return jsonResponse(200, { project_id: PROJECT_ID, checks: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/anomaly-flags`))
      return jsonResponse(200, { project_id: PROJECT_ID, flags: [], disclaimer: "" });
    if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`))
      return jsonResponse(200, {
        project_id: PROJECT_ID, suppliers: [], project_warnings: [], disclaimer: "",
      });
    if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`))
      return jsonResponse(200, {
        project_id: PROJECT_ID, cost_basis: "uncomputable",
        cost_basis_detail: null, suppliers: [], weights: {}, disclaimer: "",
      });
    if (url.endsWith(`/projects/${PROJECT_ID}/bidlevel`))
      return jsonResponse(200, {
        project_id: PROJECT_ID, suppliers: [], lines: [], warnings: [], disclaimer: "",
      });
    // Fall-through for simple listings iterated with `?? []`.
    return jsonResponse(200, []);
  };
}

describe("<ProjectDetail /> — supplier link control", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("links a quotation document to a supplier and refreshes downstream data", async () => {
    const state = {
      quoteItems: { ...UNLINKED_QUOTE_ITEM },
      documents: [BOQ_DOC, QUOTATION_DOC],
      suppliers: [SUPPLIER_A_ROW, SUPPLIER_B_ROW],
    };
    const calls: string[] = [];
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url}`);
      if (url.endsWith(`/documents/${DOC_ID}/supplier`) && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        expect(body.supplier_id).toBe(SUPPLIER_A);
        state.quoteItems = {
          ...state.quoteItems,
          supplier_id: SUPPLIER_A,
          supplier_name: SUPPLIER_A_ROW.name,
        };
        return jsonResponse(200, {
          document_id: DOC_ID,
          supplier_id: SUPPLIER_A,
          supplier_name: SUPPLIER_A_ROW.name,
          quote_items_updated: 1,
        });
      }
      return envelopeHandlersFor(calls.slice(0, -1), state)(url, init);
    });

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const picker = await screen.findByTestId(`supplier-select-${DOC_ID}`);
    // Only the quotation row has a supplier picker (the BOQ row does not).
    expect(
      screen.queryByTestId(`supplier-select-${BOQ_DOC.id}`),
    ).toBeNull();

    // Wait for the suppliers list to load into the <select> options.
    await within(picker).findByRole("option", { name: "Vendor Alpha" });
    await user.selectOptions(picker, SUPPLIER_A);
    await user.click(screen.getByTestId(`supplier-link-submit-${DOC_ID}`));

    await waitFor(() =>
      expect(
        calls.some((c) => c.startsWith(`POST http`) && c.endsWith(`/documents/${DOC_ID}/supplier`)),
      ).toBe(true),
    );
    await screen.findByTestId(`supplier-link-success-${DOC_ID}`);
    expect(
      screen.getByTestId(`supplier-link-success-${DOC_ID}`).textContent,
    ).toContain("Vendor Alpha");

    // After success, the current-supplier label flips.
    await waitFor(() => {
      const current = screen.getByTestId(`supplier-current-${DOC_ID}`);
      expect(current.textContent).toContain("Vendor Alpha");
    });

    // quote-items query was refreshed (fetched again after the POST).
    const quoteFetchCount = calls.filter(
      (c) => c.endsWith(`/projects/${PROJECT_ID}/quote-items`),
    ).length;
    expect(quoteFetchCount).toBeGreaterThanOrEqual(2);
  });

  it("surfaces an API failure without mutating UI state", async () => {
    const state = {
      quoteItems: { ...UNLINKED_QUOTE_ITEM },
      documents: [QUOTATION_DOC],
      suppliers: [SUPPLIER_A_ROW],
    };
    const calls: string[] = [];
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url}`);
      if (url.endsWith(`/documents/${DOC_ID}/supplier`) && method === "POST") {
        return jsonResponse(400, {
          detail: {
            code: "unknown_supplier",
            message: "Supplier does not exist.",
          },
        });
      }
      return envelopeHandlersFor(calls.slice(0, -1), state)(url, init);
    });

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const picker = await screen.findByTestId(`supplier-select-${DOC_ID}`);
    await within(picker).findByRole("option", { name: "Vendor Alpha" });
    await user.selectOptions(picker, SUPPLIER_A);
    await user.click(screen.getByTestId(`supplier-link-submit-${DOC_ID}`));

    const errBlock = await screen.findByTestId(`supplier-link-error-${DOC_ID}`);
    expect(errBlock.textContent).toMatch(/400/);
    // No current-supplier label rendered; nothing claims success.
    expect(screen.queryByTestId(`supplier-current-${DOC_ID}`)).toBeNull();
    expect(
      screen.queryByTestId(`supplier-link-success-${DOC_ID}`),
    ).toBeNull();
  });

  it("blocks submission when no supplier is selected", async () => {
    const state = {
      quoteItems: { ...UNLINKED_QUOTE_ITEM },
      documents: [QUOTATION_DOC],
      suppliers: [SUPPLIER_A_ROW],
    };
    const calls: string[] = [];
    installFetch(envelopeHandlersFor(calls, state));

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    await screen.findByTestId(`supplier-select-${DOC_ID}`);
    const submit = screen.getByTestId(`supplier-link-submit-${DOC_ID}`);
    // With no selection, the submit button is disabled and a click is a no-op.
    expect(submit).toBeDisabled();
    await user.click(submit);

    // No POST was ever issued.
    expect(
      calls.some((c) =>
        c.startsWith("POST") && c.endsWith(`/documents/${DOC_ID}/supplier`),
      ),
    ).toBe(false);
    // Neither success nor error is shown for a disabled click.
    expect(screen.queryByTestId(`supplier-link-success-${DOC_ID}`)).toBeNull();
    expect(screen.queryByTestId(`supplier-link-error-${DOC_ID}`)).toBeNull();
  });

  it("reassigns a quotation from one supplier to another", async () => {
    const state = {
      quoteItems: {
        ...UNLINKED_QUOTE_ITEM,
        supplier_id: SUPPLIER_A,
        supplier_name: SUPPLIER_A_ROW.name,
      },
      documents: [QUOTATION_DOC],
      suppliers: [SUPPLIER_A_ROW, SUPPLIER_B_ROW],
    };
    const calls: string[] = [];
    installFetch((url, init) => {
      const method = init?.method ?? "GET";
      calls.push(`${method} ${url}`);
      if (url.endsWith(`/documents/${DOC_ID}/supplier`) && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        expect(body.supplier_id).toBe(SUPPLIER_B);
        state.quoteItems = {
          ...state.quoteItems,
          supplier_id: SUPPLIER_B,
          supplier_name: SUPPLIER_B_ROW.name,
        };
        return jsonResponse(200, {
          document_id: DOC_ID,
          supplier_id: SUPPLIER_B,
          supplier_name: SUPPLIER_B_ROW.name,
          quote_items_updated: 1,
        });
      }
      return envelopeHandlersFor(calls.slice(0, -1), state)(url, init);
    });

    const user = userEvent.setup();
    mountAt(`/projects/${PROJECT_ID}`);

    const picker = await screen.findByTestId(
      `supplier-select-${DOC_ID}`,
    ) as HTMLSelectElement;

    // Wait for both suppliers to populate the dropdown options.
    await within(picker).findByRole("option", { name: "Vendor Alpha" });
    await within(picker).findByRole("option", { name: "Vendor Beta" });
    // Pre-state: the picker already reflects Vendor Alpha as current.
    await waitFor(() => expect(picker.value).toBe(SUPPLIER_A));
    expect(
      screen.getByTestId(`supplier-current-${DOC_ID}`).textContent,
    ).toContain("Vendor Alpha");
    // "Change" label when there is already a linked supplier.
    const submit = screen.getByTestId(`supplier-link-submit-${DOC_ID}`);
    expect(submit.textContent).toMatch(/Change/);
    // Submit is disabled while the draft equals the current supplier.
    expect(submit).toBeDisabled();

    await user.selectOptions(picker, SUPPLIER_B);
    expect(submit).not.toBeDisabled();
    await user.click(submit);

    await screen.findByTestId(`supplier-link-success-${DOC_ID}`);
    await waitFor(() =>
      expect(
        screen.getByTestId(`supplier-current-${DOC_ID}`).textContent,
      ).toContain("Vendor Beta"),
    );

    // The POST body on the reassignment carried the NEW supplier id.
    const postCall = calls.find(
      (c) => c.startsWith("POST") && c.endsWith(`/documents/${DOC_ID}/supplier`),
    );
    expect(postCall).toBeTruthy();
  });
});
