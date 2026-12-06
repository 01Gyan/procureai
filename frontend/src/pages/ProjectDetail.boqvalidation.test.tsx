import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { BoqValidationPanel } from "./ProjectDetail";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function wire(report: unknown) {
  vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    if (path.startsWith("/projects/p1/boq-validation")) return Promise.resolve(json(200, report));
    return Promise.resolve(json(404, {}));
  });
}

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BoqValidationPanel projectId="p1" enabled />
    </QueryClientProvider>,
  );

describe("<BoqValidationPanel />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows only flagged lines with their finding and source evidence", async () => {
    wire({
      project_id: "p1", total_items: 2, auto_accepted: 1, needs_review: 1,
      project_findings: [], disclaimer: "x",
      items: [
        { boq_item_id: "a", line_no: 1, item_code: "C-1", description: "MCB 63A",
          status: "ok", confidence: "high", auto_accept: true, has_source_evidence: true,
          source_page: 1, source_line: 3, findings: [] },
        { boq_item_id: "b", line_no: 2, item_code: "C-2", description: "Cable",
          status: "review", confidence: "low", auto_accept: false, has_source_evidence: false,
          source_page: null, source_line: null,
          findings: [{ code: "missing_quantity", severity: "blocking", message: "Quantity is missing" }] },
      ],
    });
    mount();
    // flagged line and its finding are shown; the clean auto-accepted line is not listed
    expect(await screen.findByTestId("boq-review-2")).toBeInTheDocument();
    expect(screen.getByText("Quantity is missing")).toBeInTheDocument();
    expect(screen.getByText("no evidence")).toBeInTheDocument();
    expect(screen.queryByTestId("boq-review-1")).toBeNull();
  });

  it("confirms a clean BOQ when nothing needs review", async () => {
    wire({
      project_id: "p1", total_items: 3, auto_accepted: 3, needs_review: 0,
      project_findings: [], disclaimer: "x",
      items: [
        { boq_item_id: "a", line_no: 1, item_code: "C-1", description: "x",
          status: "ok", confidence: "high", auto_accept: true, has_source_evidence: true,
          source_page: 1, source_line: 1, findings: [] },
      ],
    });
    mount();
    expect(await screen.findByText(/passed automated checks and were auto-accepted/i)).toBeInTheDocument();
  });

  it("renders an empty state when there are no BOQ lines", async () => {
    wire({
      project_id: "p1", total_items: 0, auto_accepted: 0, needs_review: 0,
      project_findings: [{ code: "no_boq_lines", severity: "warning", message: "No BOQ lines" }],
      items: [], disclaimer: "x",
    });
    mount();
    expect(await screen.findByText("No BOQ lines to validate")).toBeInTheDocument();
  });
});
