import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import ProjectSpecialists from "./ProjectSpecialists";
import EvidenceDialog from "@/components/ui/evidence-dialog";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const spec = (name: string, writes = false) => ({
  name, task: name.replaceAll("_", " "), version: "1.0", description: `${name} description`, method: "rules",
  model_kind: "rules", local: true, requires_project: true, writes, mcp_tool: null, disclaimer: "Decision support only.",
});

const envelope = (over: Record<string, unknown>) => ({
  specialist: "lead_time_prediction", specialist_version: "1.0", status: "ok", confidence: "0.7", confidence_note: null,
  evidence: [], warnings: [], unknowns: [], human_escalation_required: false, error: null,
  disclaimer: "Decision support only.", payload: null, ...over,
});

function wire(routes: Record<string, () => Response>) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const url = typeof input === "string" ? input : String(input);
    const path = url.replace(/^https?:\/\/[^/]+/, "").split("?")[0];
    const key = `${init?.method ?? "GET"} ${path}`;
    calls.push(key);
    if (path === "/auth/csrf") return Promise.resolve(json(200, { csrf_token: "t" }));
    const hit = routes[key];
    return Promise.resolve(hit ? hit() : json(404, { detail: "not_found" }));
  });
  return calls;
}

const mount = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

describe("<ProjectSpecialists />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("offers only read-only project specialists and shows a pending-migration failure honestly", async () => {
    const calls = wire({
      "GET /specialists": () => json(200, [spec("lead_time_prediction"), spec("document_ocr", true),
        spec("supplier_prequalification")]),
      "GET /projects/p1/boq-items": () => json(200, []),
      "POST /projects/p1/specialists/lead_time_prediction/preview": () => json(200, envelope({
        status: "failed", confidence: null,
        error: { code: "internal_error", message: "lead_time_prediction needs data from database migration 20261207_0013, which is not applied yet" },
      })),
    });
    mount(<ProjectSpecialists projectId="p1" enabled />);
    expect(await screen.findByTestId("specialist-lead_time_prediction")).toBeInTheDocument();
    expect(screen.queryByTestId("specialist-document_ocr")).toBeNull();
    expect(screen.queryByTestId("specialist-supplier_prequalification")).toBeNull();

    fireEvent.click(screen.getByTestId("specialist-run-lead_time_prediction"));
    expect(await screen.findByText(/migration 20261207_0013/)).toBeInTheDocument();
    expect(calls).toContain("POST /projects/p1/specialists/lead_time_prediction/preview");
    expect(calls.some((c) => c.includes("/run"))).toBe(false);
  });

  it("renders review reasons and unknowns from an ok envelope", async () => {
    wire({
      "GET /specialists": () => json(200, [spec("semantic_speccheck")]),
      "GET /projects/p1/boq-items": () => json(200, []),
      "POST /projects/p1/specialists/semantic_speccheck/preview": () => json(200, envelope({
        specialist: "semantic_speccheck", status: "partial", human_escalation_required: true,
        unknowns: [{ field_name: "make", reason: "not stated in quote" }],
        payload: { human_review_reasons: ["Open requirement 'Any reputed make'"], assumptions: [], limitations: [] },
      })),
    });
    mount(<ProjectSpecialists projectId="p1" enabled />);
    fireEvent.click(await screen.findByTestId("specialist-run-semantic_speccheck"));
    expect(await screen.findByText("Open requirement 'Any reputed make'")).toBeInTheDocument();
    expect(screen.getByText("make: not stated in quote")).toBeInTheDocument();
    expect(screen.getByText("Human review required")).toBeInTheDocument();
  });

  it("requires a BOQ line before running alternatives", async () => {
    wire({
      "GET /specialists": () => json(200, [spec("alternative_finder")]),
      "GET /projects/p1/boq-items": () => json(200, [{ id: "b1", line_no: 1, item_code: "C1", description: "Cable 4C" }]),
    });
    mount(<ProjectSpecialists projectId="p1" enabled />);
    expect(await screen.findByTestId("specialist-run-alternative_finder")).toBeDisabled();
  });
});

describe("<EvidenceDialog /> T26 text check", () => {
  afterEach(() => vi.restoreAllMocks());
  const target = { projectId: "p1", documentId: "d1", filename: "q.pdf", page: 1, label: "QUOTE p.1", quote: "Cable 4C" };

  it.each([
    ["located", 3, /Text found in the document on page 3/],
    ["not_located", null, /Text NOT found/],
  ])("shows %s", async (verification, page_no, text) => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("/locate")) {
        return Promise.resolve(json(200, { document_id: "d1", filename: "q.pdf", verification, page_no,
          excerpt: verification === "located" ? "Cable 4C x 16" : null, note: null }));
      }
      return Promise.resolve(new Response(new Blob(["%PDF"]), { status: 200 }));
    });
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    globalThis.URL.revokeObjectURL = vi.fn();
    render(<EvidenceDialog target={target} onClose={() => {}} />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    if (verification === "located") {
      await waitFor(() => expect(screen.getByTestId("evidence-dialog-iframe")).toHaveAttribute("src", "blob:x#page=3"));
    }
  });
});
