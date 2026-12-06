import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import Review from "./Review";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "55555555-5555-5555-5555-555555555555";
const SUP_OK = "aaaaaaaa-0000-0000-0000-00000000000a";
const SUP_BAD = "aaaaaaaa-0000-0000-0000-00000000000b";
const SUP_PENDING = "aaaaaaaa-0000-0000-0000-00000000000c";

const PROJECT = {
  id: PROJECT_ID, name: "Review slice", description: null, status: "draft",
  created_at: "2026-11-02T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
};

const RISK = {
  project_id: PROJECT_ID,
  project_warnings: [],
  disclaimer: "RiskGraph disclaimer.",
  suppliers: [
    {
      supplier_id: SUP_OK, supplier_name: "Volteq",
      eligibility: { status: "eligible", gate_reasons: [], pending_reasons: [] },
      risks: { mandatory_non_compliance: [], non_mandatory_non_compliance: [], unknown_attributes: [], open_anomalies: [], data_gaps: [], single_source_items: [] },
    },
    {
      supplier_id: SUP_BAD, supplier_name: "Northstar",
      eligibility: {
        status: "ineligible",
        gate_reasons: [{ attribute: "poles", line_no: 1, reason: "value_mismatch" }],
        pending_reasons: [],
      },
      risks: {
        mandatory_non_compliance: [{ attribute: "poles", line_no: 1 }],
        non_mandatory_non_compliance: [], unknown_attributes: [], open_anomalies: [], data_gaps: [], single_source_items: [],
      },
    },
    {
      supplier_id: SUP_PENDING, supplier_name: "Meridian",
      eligibility: {
        status: "pending",
        gate_reasons: [],
        pending_reasons: [{ attribute: "ip_rating", line_no: 1, reason: "authoritative_unknown" }],
      },
      risks: { mandatory_non_compliance: [], non_mandatory_non_compliance: [], unknown_attributes: [{ attribute: "ip_rating" }], open_anomalies: [], data_gaps: [], single_source_items: [] },
    },
  ],
};

const SCORES = {
  project_id: PROJECT_ID,
  cost_basis: "landed_cost", cost_basis_detail: null,
  disclaimer: "DT.", weights: { cost: "0.35", compliance: "0.30", delivery: "0.15", warranty: "0.10", risk: "0.10" },
  suppliers: [
    {
      supplier_id: SUP_OK, supplier_name: "Volteq",
      eligibility: RISK.suppliers[0].eligibility, scoreable: true,
      cost: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
      compliance: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
      delivery: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
      warranty: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
      risk: { value: "100.00", uncomputable_reason: null, uncomputable_detail: null },
      weighted_score: "100.00", incomputable_reasons: [],
    },
  ],
};

const EXISTING_REVIEW_WITH_HISTORY = {
  id: "rrrrrrrr-0000-0000-0000-000000000001",
  project_id: PROJECT_ID, supplier_id: SUP_OK,
  decision: "approved", reviewer: "Gyan",
  rationale: "Looks good after SpecCheck.",
  notes: null, identity_verified: false,
  eligibility_snapshot: {}, score_snapshot: {}, risks_snapshot: {},
  superseded_snapshots: [
    {
      decision: "needs_more_info", reviewer: "Gyan",
      rationale: "Waiting on vendor response",
      superseded_at: "2026-11-02T09:00:00Z",
    },
  ],
  created_at: "2026-11-02T08:00:00Z", updated_at: "2026-11-02T10:00:00Z",
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}
function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Routes>
          <Route path="*" element={<Review />} />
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

function baseHandler(reviews: unknown[] = []): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/riskgraph`)) return jsonResponse(200, RISK);
    if (url.endsWith(`/projects/${PROJECT_ID}/decisions/scores`)) return jsonResponse(200, SCORES);
    if (url.endsWith(`/projects/${PROJECT_ID}/reviews`))
      return jsonResponse(200, {
        project_id: PROJECT_ID, reviews,
        identity_warning: "The 'reviewer' field is a label.",
      });
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

describe("<Review />", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    try { localStorage.removeItem("procureai.reviewerName"); } catch { /* ignore */ }
  });
  afterEach(() => vi.restoreAllMocks());

  it("shows empty-state when there are no projects", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, []);
      return jsonResponse(404, {});
    });
    mount();
    expect(await screen.findByText("No projects yet")).toBeInTheDocument();
  });

  it("surfaces an API error when projects fail to load", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects"))
        return jsonResponse(503, { detail: "projects db offline" });
      return jsonResponse(404, {});
    });
    mount();
    expect(await screen.findByText(/projects db offline/)).toBeInTheDocument();
  });

  it("renders eligibility pill and score strip when a supplier is selected", async () => {
    installFetch(baseHandler([]));
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_OK);
    const summary = await screen.findByTestId("score-strip");
    // 5 component score tiles + 1 weighted tile — all "100.00".
    expect(within(summary).getAllByText("100.00")).toHaveLength(6);
    // Eligibility pill present.
    expect(screen.getAllByText("eligible").length).toBeGreaterThanOrEqual(1);
  });

  it("records an approved decision for an eligible supplier (201)", async () => {
    let reviewsCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/reviews`)) {
        reviewsCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          reviews: reviewsCall === 1 ? [] : [EXISTING_REVIEW_WITH_HISTORY],
          identity_warning: "label-only",
        });
      }
      if (url.endsWith(`/projects/${PROJECT_ID}/suppliers/${SUP_OK}/review`) && init?.method === "POST") {
        return jsonResponse(201, {
          review: EXISTING_REVIEW_WITH_HISTORY,
          supersedes_previous_decision: false,
          identity_warning: "label-only",
        });
      }
      return baseHandler()(url, init);
    });
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_OK);
    await user.type(await screen.findByLabelText("REVIEWER"), "Gyan");
    await user.type(screen.getByLabelText("RATIONALE"), "SpecCheck clean");
    await user.click(screen.getByRole("button", { name: /record decision/i }));
    await waitFor(() =>
      expect(screen.getByText(/Recorded — approved/)).toBeInTheDocument(),
    );
    const posts = spy.mock.calls.filter(
      ([u, init]) =>
        (init as RequestInit | undefined)?.method === "POST" &&
        String(u).endsWith(`/suppliers/${SUP_OK}/review`),
    );
    expect(posts).toHaveLength(1);
  });

  it("blocks approving an ineligible supplier with the 409 gate detail visible", async () => {
    installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/suppliers/${SUP_BAD}/review`) && init?.method === "POST") {
        return jsonResponse(409, {
          detail: {
            code: "ineligible_supplier",
            supplier_eligibility: RISK.suppliers[1].eligibility,
            message: "Cannot approve supplier in 'ineligible' state.",
          },
        });
      }
      return baseHandler()(url, init);
    });
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_BAD);
    await user.selectOptions(screen.getByLabelText("DECISION"), "approved");
    await user.type(await screen.findByLabelText("REVIEWER"), "Gyan");
    await user.type(screen.getByLabelText("RATIONALE"), "attempting approval");
    await user.click(screen.getByRole("button", { name: /record decision/i }));
    const detail = await screen.findByTestId("gate-detail");
    expect(detail).toHaveTextContent(/ineligible_supplier/);
    expect(detail).toHaveTextContent(/poles/);
    expect(detail).toHaveTextContent(/value_mismatch/);
  });

  it("blocks approving a pending supplier with 409 pending_eligibility", async () => {
    installFetch((url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/suppliers/${SUP_PENDING}/review`) && init?.method === "POST") {
        return jsonResponse(409, {
          detail: {
            code: "pending_eligibility",
            supplier_eligibility: RISK.suppliers[2].eligibility,
            message: "Cannot approve supplier in 'pending' state.",
          },
        });
      }
      return baseHandler()(url, init);
    });
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_PENDING);
    await user.selectOptions(screen.getByLabelText("DECISION"), "approved");
    await user.type(await screen.findByLabelText("REVIEWER"), "Gyan");
    await user.type(screen.getByLabelText("RATIONALE"), "attempting approval");
    await user.click(screen.getByRole("button", { name: /record decision/i }));
    const detail = await screen.findByTestId("gate-detail");
    expect(detail).toHaveTextContent(/pending_eligibility/);
    expect(detail).toHaveTextContent(/ip_rating/);
    expect(detail).toHaveTextContent(/authoritative_unknown/);
  });

  it("shows the current decision and superseded history for a reviewed supplier", async () => {
    installFetch(baseHandler([EXISTING_REVIEW_WITH_HISTORY]));
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_OK);
    // Current decision banner
    expect(await screen.findByText("CURRENT DECISION")).toBeInTheDocument();
    expect(screen.getByText(/Looks good after SpecCheck/)).toBeInTheDocument();
    // Supersession history details present (collapsed by default).
    expect(screen.getByText(/Superseded \(1\)/)).toBeInTheDocument();
  });

  it("refuses submit without reviewer or rationale (no POST issued)", async () => {
    const spy = installFetch(baseHandler());
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_OK);
    await user.click(await screen.findByRole("button", { name: /record decision/i }));
    expect(screen.getByText(/enter a reviewer name/i)).toBeInTheDocument();
    const posts = spy.mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(posts).toHaveLength(0);
  });

  it("defaults an eligible supplier to 'approved' with no blocked warning", async () => {
    installFetch(baseHandler());
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_OK);
    const sel = (await screen.findByLabelText("DECISION")) as HTMLSelectElement;
    await waitFor(() => expect(sel.value).toBe("approved"));
    expect(screen.queryByTestId("approval-eligibility-warning")).toBeNull();
  });

  it("defaults a PENDING supplier to 'needs_more_info', never silently 'approved'", async () => {
    installFetch(baseHandler());
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_PENDING);
    const sel = (await screen.findByLabelText("DECISION")) as HTMLSelectElement;
    await waitFor(() => expect(sel.value).toBe("needs_more_info"));
    expect(screen.queryByTestId("approval-eligibility-warning")).toBeNull();
  });

  it("warns that approval is blocked when 'approved' is selected for a pending supplier", async () => {
    installFetch(baseHandler());
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_PENDING);
    await user.selectOptions(await screen.findByLabelText("DECISION"), "approved");
    expect(await screen.findByTestId("approval-eligibility-warning")).toHaveTextContent(/pending/);
  });

  // A POST handler that captures the JSON body and echoes the chosen decision.
  function recordingHandler(supplierId: string, captured: { body: Record<string, unknown> | null }): FetchHandler {
    return (url, init) => {
      if (url.endsWith(`/projects/${PROJECT_ID}/suppliers/${supplierId}/review`) && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        captured.body = body;
        return jsonResponse(201, {
          review: { ...EXISTING_REVIEW_WITH_HISTORY, supplier_id: supplierId, decision: body.decision, superseded_snapshots: [] },
          supersedes_previous_decision: false, identity_warning: "label-only",
        });
      }
      return baseHandler()(url, init);
    };
  }

  it("records a 'rejected' decision for a pending supplier (no 409) and submits the selected value", async () => {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    installFetch(recordingHandler(SUP_PENDING, captured));
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_PENDING);
    await user.selectOptions(await screen.findByLabelText("DECISION"), "rejected");
    await user.type(await screen.findByLabelText("REVIEWER"), "Gyan");
    await user.type(screen.getByLabelText("RATIONALE"), "not suitable");
    await user.click(screen.getByRole("button", { name: /record decision/i }));
    await waitFor(() => expect(screen.getByText(/Recorded — rejected/)).toBeInTheDocument());
    expect(captured.body?.decision).toBe("rejected");
    expect(screen.queryByTestId("gate-detail")).toBeNull();
  });

  it("records a 'needs_more_info' decision for a pending supplier (no 409)", async () => {
    const captured: { body: Record<string, unknown> | null } = { body: null };
    installFetch(recordingHandler(SUP_PENDING, captured));
    mount();
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("PROJECT"), PROJECT_ID);
    await user.selectOptions(await screen.findByLabelText("SUPPLIER"), SUP_PENDING);
    // default is already needs_more_info; submit without changing the selector.
    await user.type(await screen.findByLabelText("REVIEWER"), "Gyan");
    await user.type(screen.getByLabelText("RATIONALE"), "need the datasheet");
    await user.click(screen.getByRole("button", { name: /record decision/i }));
    await waitFor(() => expect(screen.getByText(/Recorded — needs_more_info/)).toBeInTheDocument());
    expect(captured.body?.decision).toBe("needs_more_info");
  });
});
