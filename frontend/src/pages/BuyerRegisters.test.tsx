import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Quotations, { summariseQuotations } from "./Quotations";
import Exceptions, { checkToException, flagToException } from "./Exceptions";
import Documents from "./Documents";
import type { AnomalyFlagRead, ComplianceCheckRead, QuoteItemRead } from "@/lib/api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const P1 = { id: "p1", name: "Substation 4", description: null, status: "draft", created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-02T00:00:00Z" };
const P2 = { id: "p2", name: "Feeder upgrade", description: null, status: "in_review", created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-03T00:00:00Z" };

const line = (over: Partial<QuoteItemRead>): QuoteItemRead => ({
  id: "q", project_id: "p1", source_document_id: "d1", supplier_id: "s1", supplier_name: "Volt Co", line_no: 1,
  quotation_ref: null, description: "Cable", specification: null, quantity: "1", unit: "m", unit_price: "1",
  currency: "INR", line_total: "10.10", discount_pct: null, tax_pct: null, freight: null, lead_time_weeks: 4,
  warranty_months: null, exclusions: null, source_ref: null, warnings: null, ...over,
} as QuoteItemRead);

const check = (over: Partial<ComplianceCheckRead>): ComplianceCheckRead => ({
  id: "c1", project_id: "p1", boq_item_id: "b1", quote_item_id: "q1", item_match_id: "m1", attribute: "voltage",
  required_value: "1.1 kV", quoted_value: "0.6 kV", result: "non_compliant", override_result: null, override_reason: null,
  effective_result: "non_compliant", reason: "Quoted rating below requirement", mandatory: true, provisional: false,
  rule_applied: null, required_source_ref: null, quoted_source_ref: null, reviewed_by: null, reviewed_at: null,
  notes: null, created_at: "2026-12-01T00:00:00Z", ...over,
} as ComplianceCheckRead);

function wire(routes: Record<string, unknown>) {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    return Promise.resolve(path in routes ? json(200, routes[path]) : json(200, []));
  });
}
const mount = (ui: React.ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter>{ui}</MemoryRouter>
  </QueryClientProvider>,
);

describe("summariseQuotations", () => {
  it("adds the supplier's own line totals in minor units", () => {
    const s = summariseQuotations([line({ id: "a" }), line({ id: "b", line_total: "20.20", lead_time_weeks: 8 })]).get("d1")!;
    expect(s.total).toEqual({ amount: 30.3, currency: "INR" });
    expect(s.leadWeeks).toEqual({ min: 4, max: 8 });
    expect(s.lines).toBe(2);
  });

  it("refuses a total when a line is unpriced or currencies differ", () => {
    expect(summariseQuotations([line({ id: "a" }), line({ id: "b", line_total: null })]).get("d1")!.total).toBeNull();
    expect(summariseQuotations([line({ id: "a" }), line({ id: "b", currency: "USD" })]).get("d1")!.total).toBeNull();
  });
});

describe("exception mapping", () => {
  it("maps failed, unverified and compliant checks honestly", () => {
    expect(checkToException(check({}))!.severity.label).toBe("Mandatory");
    const unknown = checkToException(check({ effective_result: "unknown", result: "unknown" }))!;
    expect(unknown.kind).toBe("unverified");
    expect(unknown.severity.kind).toBe("unknown");
    expect(checkToException(check({ effective_result: "compliant" }))).toBeNull();
    expect(checkToException(check({ reviewed_by: "rev@a.test", override_result: "compliant", effective_result: "compliant" }))).toBeNull();
    expect(checkToException(check({ reviewed_by: "rev@a.test" }))!.open).toBe(false);
  });

  it("treats only open anomaly flags as open", () => {
    const f = { id: "f1", status: "open", reason: "3.2x peer median", unit_price: "900", currency: "INR",
      peer_median_price: "280", provisional: false } as AnomalyFlagRead;
    expect(flagToException(f).open).toBe(true);
    expect(flagToException({ ...f, status: "reviewed_ok" }).open).toBe(false);
  });
});

describe("buyer registers", () => {
  afterEach(() => vi.restoreAllMocks());

  it("Quotations lists one row per quotation document, including unparsed ones", async () => {
    wire({
      "/projects": [P1, P2],
      "/projects/p1/quote-items": [line({ id: "a" }), line({ id: "b", line_total: "20.20" })],
      "/projects/p1/documents": [
        { id: "d1", project_id: "p1", type: "quotation", filename: "volt.pdf", parse_status: "parsed", created_at: "2026-12-02T00:00:00Z", updated_at: "" },
        { id: "d2", project_id: "p1", type: "quotation", filename: "amp.xlsx", parse_status: "pending", created_at: "2026-12-01T00:00:00Z", updated_at: "" },
      ],
    });
    mount(<Quotations />);
    const table = await screen.findByTestId("quotations-table");
    expect(within(table).getByText("Volt Co")).toBeInTheDocument();
    expect(within(table).getByText("amp.xlsx")).toBeInTheDocument();
    expect(within(table).getByText("Not parsed")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("quotations-search"), { target: { value: "amp" } });
    expect(within(screen.getByTestId("quotations-table")).queryByText("Volt Co")).toBeNull();
  });

  it("Exceptions shows open findings with supplier and hides reviewed ones until asked", async () => {
    wire({
      "/projects": [P1],
      "/projects/p1/compliance-checks": { project_id: "p1", disclaimer: "", checks: [
        check({}), check({ id: "c2", attribute: "cores", reviewed_by: "rev@a.test" }),
      ] },
      "/projects/p1/quote-items": [line({ id: "q1" })],
    });
    mount(<Exceptions />);
    const table = await screen.findByTestId("exceptions-table");
    expect(within(table).getByText(/voltage: required 1.1 kV/)).toBeInTheDocument();
    expect(within(table).getByText("Volt Co")).toBeInTheDocument();
    expect(within(table).queryByText(/cores:/)).toBeNull();
    fireEvent.click(screen.getByTestId("exceptions-include-resolved"));
    expect(within(screen.getByTestId("exceptions-table")).getByText(/cores:/)).toBeInTheDocument();
  });

  it("Exceptions does not claim compliance when nothing was checked", async () => {
    wire({ "/projects": [P1] });
    mount(<Exceptions />);
    expect(await screen.findByText(/does not mean they comply/)).toBeInTheDocument();
  });

  it("Documents lists every project's documents and filters by type", async () => {
    wire({
      "/projects": [P1, P2],
      "/projects/p1/documents": [{ id: "d1", project_id: "p1", type: "boq", filename: "boq.xlsx", parse_status: "parsed", created_at: "2026-12-02T00:00:00Z", updated_at: "" }],
      "/projects/p2/documents": [{ id: "d2", project_id: "p2", type: "quotation", filename: "q.pdf", parse_status: "pending", created_at: "2026-12-03T00:00:00Z", updated_at: "" }],
    });
    mount(<Documents />);
    const table = await screen.findByTestId("documents-table");
    expect(await within(table).findByText("q.pdf")).toBeInTheDocument();
    expect(within(table).getByText("boq.xlsx")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("documents-type"), { target: { value: "quotation" } });
    expect(within(screen.getByTestId("documents-table")).queryByText("boq.xlsx")).toBeNull();
  });
});
