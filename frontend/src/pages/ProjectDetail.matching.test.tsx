import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import ProjectDetail from "./ProjectDetail";

type FetchHandler = (url: string, init?: RequestInit) => Response | Promise<Response>;

const PROJECT_ID = "22222222-2222-2222-2222-222222222222";
const BOQ_ID = "b0000000-0000-0000-0000-000000000001";
const QUOTE_ID = "90000000-0000-0000-0000-000000000001";
const MATCH_ID = "mmmmmmmm-0000-0000-0000-000000000001";

const PROJECT = {
  id: PROJECT_ID,
  name: "Matching slice",
  description: null,
  status: "draft",
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const BOQ_ITEM = {
  id: BOQ_ID,
  project_id: PROJECT_ID,
  source_document_id: "doc-boq",
  line_no: 1,
  item_code: "BOQ-001",
  description: "MCCB 100A 4P",
  specification: null,
  quantity: "10.0000",
  unit: "pcs",
  source_ref: null,
  warnings: null,
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const QUOTE_ITEM = {
  id: QUOTE_ID,
  project_id: PROJECT_ID,
  source_document_id: "doc-q",
  supplier_id: "s1",
  supplier_name: "Volteq Pvt Ltd",
  line_no: 1,
  quotation_ref: "Q-001",
  description: "MCCB 100A",
  specification: null,
  quantity: "10.0000",
  unit: "pcs",
  unit_price: "120.0000",
  currency: "USD",
  line_total: "1200.0000",
  discount_pct: null,
  tax_pct: null,
  freight: null,
  lead_time_weeks: 4,
  warranty_months: 12,
  exclusions: null,
  source_ref: null,
  warnings: null,
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
};

const SUGGESTED_MATCH = {
  id: MATCH_ID,
  project_id: PROJECT_ID,
  boq_item_id: BOQ_ID,
  quote_item_id: QUOTE_ID,
  similarity_score: 0.8421,
  confidence_band: "high",
  status: "suggested",
  quantity_mismatch: false,
  unit_mismatch: false,
  confirmed_by: null,
  confirmed_at: null,
  rejected_by: null,
  rejected_at: null,
  notes: null,
  created_at: "2026-11-02T10:00:00Z",
  updated_at: "2026-11-02T10:00:00Z",
  disclaimer: "Similarity measures text overlap only — it is NOT proof of technical compliance.",
};

const CONFIRMED_MATCH = {
  ...SUGGESTED_MATCH,
  id: "mmmmmmmm-0000-0000-0000-000000000002",
  status: "confirmed",
  confirmed_by: "Gyan",
};
const REJECTED_MATCH = {
  ...SUGGESTED_MATCH,
  id: "mmmmmmmm-0000-0000-0000-000000000003",
  status: "rejected",
  rejected_by: "Gyan",
};
const UNIT_MISMATCH_MATCH = {
  ...SUGGESTED_MATCH,
  id: "mmmmmmmm-0000-0000-0000-000000000099",
  unit_mismatch: true,
  quantity_mismatch: true,
};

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

function baseHandler(overrides: Partial<Record<string, unknown>> = {}): FetchHandler {
  return (url) => {
    if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
    if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
    if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`))
      return jsonResponse(200, (overrides.boqItems as unknown[]) ?? [BOQ_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`))
      return jsonResponse(200, (overrides.quoteItems as unknown[]) ?? [QUOTE_ITEM]);
    if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
      return jsonResponse(200, {
        project_id: PROJECT_ID,
        matches: (overrides.matches as unknown[]) ?? [SUGGESTED_MATCH],
        disclaimer: "Similarity measures text overlap only — it is NOT proof of technical compliance.",
      });
    return jsonResponse(404, { detail: `unexpected ${url}` });
  };
}

describe("<ProjectDetail /> items + matching", () => {
  beforeEach(() => vi.restoreAllMocks());
  afterEach(() => vi.restoreAllMocks());

  it("renders BOQ and quotation items grouped by supplier", async () => {
    installFetch(baseHandler());
    mount();
    expect(await screen.findByText("BOQ-001")).toBeInTheDocument();
    // "MCCB 100A 4P" appears in both the BOQ items table AND as the BOQ header
    // in the matches section; assert it is present at least once.
    expect(screen.getAllByText("MCCB 100A 4P").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("Volteq Pvt Ltd").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("MCCB 100A").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("120.0000")).toBeInTheDocument();
  });

  it("shows the similarity disclaimer and 3-decimal score on a suggested match", async () => {
    installFetch(baseHandler());
    mount();
    expect(
      await screen.findByText(/similarity measures text overlap only/i),
    ).toBeInTheDocument();
    expect(await screen.findByText("suggested")).toBeInTheDocument();
    expect(screen.getByText("0.842")).toBeInTheDocument();
    expect(screen.getByText("high")).toBeInTheDocument();
  });

  it("distinguishes suggested, confirmed and rejected status pills and disables the current action", async () => {
    installFetch(
      baseHandler({ matches: [SUGGESTED_MATCH, CONFIRMED_MATCH, REJECTED_MATCH] }),
    );
    mount();
    await screen.findByText("suggested");
    expect(screen.getByText("confirmed")).toBeInTheDocument();
    expect(screen.getByText("rejected")).toBeInTheDocument();

    // Every match row gets its own Confirm/Reject button pair. For the
    // confirmed row Confirm is disabled, for the rejected row Reject is.
    const rows = screen.getAllByRole("row");
    const matchRows = rows.filter((r) => r.getAttribute("data-match-status"));
    expect(matchRows).toHaveLength(3);
    for (const row of matchRows) {
      const status = row.getAttribute("data-match-status");
      const confirmBtn = within(row).getByRole("button", { name: /confirm/i });
      const rejectBtn = within(row).getByRole("button", { name: /reject/i });
      if (status === "confirmed") expect(confirmBtn).toBeDisabled();
      if (status === "rejected") expect(rejectBtn).toBeDisabled();
    }
  });

  it("shows mismatch flags on a match with unit/quantity mismatch", async () => {
    installFetch(baseHandler({ matches: [UNIT_MISMATCH_MATCH] }));
    mount();
    expect(await screen.findByText("unit mismatch")).toBeInTheDocument();
    expect(screen.getByText("quantity mismatch")).toBeInTheDocument();
  });

  it("requires a reviewer name before confirming or rejecting", async () => {
    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
    const spy = installFetch(baseHandler());
    mount();
    await screen.findByText("suggested");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^confirm$/i }));
    expect(
      await screen.findByText(/enter a reviewer name/i),
    ).toBeInTheDocument();
    // No POST issued.
    const posts = spy.mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(posts).toHaveLength(0);
  });

  it("confirms a suggested match and invalidates the matches list", async () => {
    let matchesCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) {
        matchesCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [matchesCall === 1 ? SUGGESTED_MATCH : CONFIRMED_MATCH],
          disclaimer: "Similarity disclaimer text.",
        });
      }
      if (url.endsWith(`/matches/${MATCH_ID}/confirm`) && init?.method === "POST") {
        return jsonResponse(200, CONFIRMED_MATCH);
      }
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }
    mount();
    await screen.findByText("suggested");

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^confirm$/i }));

    await waitFor(() => expect(screen.getByText("confirmed")).toBeInTheDocument());
    const posts = spy.mock.calls.filter(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    expect(posts).toHaveLength(1);
    expect(String(posts[0][0])).toContain(`/matches/${MATCH_ID}/confirm`);
    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });

  it("rejects a suggested match", async () => {
    let matchesCall = 0;
    installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) {
        matchesCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [matchesCall === 1 ? SUGGESTED_MATCH : REJECTED_MATCH],
          disclaimer: "Similarity disclaimer text.",
        });
      }
      if (url.endsWith(`/matches/${MATCH_ID}/reject`) && init?.method === "POST") {
        return jsonResponse(200, REJECTED_MATCH);
      }
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }
    mount();
    await screen.findByText("suggested");

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^reject$/i }));
    await waitFor(() => expect(screen.getByText("rejected")).toBeInTheDocument());
    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });

  it("surfaces a backend error from the matches endpoint", async () => {
    installFetch((url) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
        return jsonResponse(503, { detail: "matcher offline" });
      return jsonResponse(404, {});
    });
    mount();
    expect(await screen.findByText("Could not load matches")).toBeInTheDocument();
    expect(await screen.findByText(/matcher offline/)).toBeInTheDocument();
  });

  it("shows empty-state when no matches exist", async () => {
    installFetch(baseHandler({ matches: [] }));
    mount();
    expect(await screen.findByText("No matches yet")).toBeInTheDocument();
  });

  // ---- Unit-mismatch confirmation acknowledgement -------------------------

  it("gates Confirm behind the ack checkbox for a unit-mismatch match and sends acknowledge_unit_mismatch:true", async () => {
    let matchesCall = 0;
    const CONFIRMED_AFTER_ACK = {
      ...UNIT_MISMATCH_MATCH,
      status: "confirmed",
      confirmed_by: "Gyan",
    };
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) {
        matchesCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [matchesCall === 1 ? UNIT_MISMATCH_MATCH : CONFIRMED_AFTER_ACK],
          disclaimer: "Similarity disclaimer text.",
        });
      }
      if (url.endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`) && init?.method === "POST") {
        return jsonResponse(200, CONFIRMED_AFTER_ACK);
      }
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }

    mount();
    await screen.findByText("unit mismatch");

    const user = userEvent.setup();
    const confirmBtn = screen.getByRole("button", { name: /^confirm$/i });
    const checkbox = screen.getByTestId(`match-ack-${UNIT_MISMATCH_MATCH.id}`) as HTMLInputElement;

    // Initial state — checkbox unchecked, Confirm disabled, no POST.
    expect(checkbox.checked).toBe(false);
    expect(confirmBtn).toBeDisabled();

    // Tick the ack → Confirm enables → click → POST carries the flag.
    await user.click(checkbox);
    expect(checkbox.checked).toBe(true);
    expect(confirmBtn).not.toBeDisabled();
    await user.click(confirmBtn);

    await waitFor(() => expect(screen.getByText("confirmed")).toBeInTheDocument());
    const confirmPosts = spy.mock.calls.filter(
      ([u, init]) =>
        String(u).endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`)
        && (init as RequestInit | undefined)?.method === "POST",
    );
    expect(confirmPosts).toHaveLength(1);
    const body = JSON.parse(String(confirmPosts[0][1]?.body));
    expect(body.acknowledge_unit_mismatch).toBe(true);
    expect(body.reviewer).toBe("Gyan");

    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });

  it("surfaces a backend 409 if the gate is somehow bypassed and does not silently retry", async () => {
    // Simulate the backend saying 409 even though we sent the flag — proves
    // the UI surfaces the error rather than retrying or ignoring it.
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`))
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [UNIT_MISMATCH_MATCH],
          disclaimer: "Similarity disclaimer text.",
        });
      if (url.endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`) && init?.method === "POST")
        return jsonResponse(409, {
          detail: {
            code: "unit_mismatch_requires_acknowledgement",
            message: "ack missing",
            unit_mismatch: true,
          },
        });
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }

    mount();
    await screen.findByText("unit mismatch");

    const user = userEvent.setup();
    const checkbox = screen.getByTestId(`match-ack-${UNIT_MISMATCH_MATCH.id}`) as HTMLInputElement;
    await user.click(checkbox);
    await user.click(screen.getByRole("button", { name: /^confirm$/i }));

    // Exactly one POST — no silent retry.
    const confirmPosts = spy.mock.calls.filter(
      ([u, init]) =>
        String(u).endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`)
        && (init as RequestInit | undefined)?.method === "POST",
    );
    expect(confirmPosts).toHaveLength(1);
    // Row stays 'suggested' and error is surfaced.
    expect(screen.queryByText("confirmed")).toBeNull();
    expect(
      await screen.findByText(/unit_mismatch_requires_acknowledgement|ack missing/),
    ).toBeInTheDocument();

    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });

  it("shows 'Add acknowledgement' + checkbox on a confirmed unit-mismatch row without ack and completes the ack flow", async () => {
    const CONFIRMED_NO_ACK = {
      ...UNIT_MISMATCH_MATCH,
      status: "confirmed",
      confirmed_by: "OriginalReviewer",
      notes: "Pre-existing user note",
    };
    const CONFIRMED_WITH_ACK = {
      ...CONFIRMED_NO_ACK,
      notes: "[ack:unit_mismatch by Gyan at 2026-11-22T12:00:00+00:00]\nPre-existing user note",
    };
    let matchesCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) {
        matchesCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [matchesCall === 1 ? CONFIRMED_NO_ACK : CONFIRMED_WITH_ACK],
          disclaimer: "Similarity disclaimer text.",
        });
      }
      if (url.endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`) && init?.method === "POST")
        return jsonResponse(200, CONFIRMED_WITH_ACK);
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }

    mount();
    // Button label switches to "Add acknowledgement" for confirmed-no-ack.
    const ackButton = await screen.findByRole("button", { name: /add acknowledgement/i });
    const checkbox = screen.getByTestId(`match-ack-${UNIT_MISMATCH_MATCH.id}`) as HTMLInputElement;
    expect(checkbox.checked).toBe(false);
    expect(ackButton).toBeDisabled();

    const user = userEvent.setup();
    await user.click(checkbox);
    expect(ackButton).not.toBeDisabled();
    await user.click(ackButton);

    // After refresh the row has the ack prefix → checkbox/action disappear,
    // button label returns to "Confirm" and is disabled.
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /add acknowledgement/i })).toBeNull(),
    );
    expect(screen.queryByTestId(`match-ack-${UNIT_MISMATCH_MATCH.id}`)).toBeNull();

    const confirmPosts = spy.mock.calls.filter(
      ([u, init]) =>
        String(u).endsWith(`/matches/${UNIT_MISMATCH_MATCH.id}/confirm`)
        && (init as RequestInit | undefined)?.method === "POST",
    );
    expect(confirmPosts).toHaveLength(1);
    const body = JSON.parse(String(confirmPosts[0][1]?.body));
    expect(body.acknowledge_unit_mismatch).toBe(true);
    expect(body.reviewer).toBe("Gyan");

    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });

  it("confirms a normal match without a checkbox and does not send the ack flag", async () => {
    let matchesCall = 0;
    const spy = installFetch((url, init) => {
      if (url.endsWith("/projects")) return jsonResponse(200, [PROJECT]);
      if (url.endsWith(`/projects/${PROJECT_ID}/documents`)) return jsonResponse(200, []);
      if (url.endsWith(`/projects/${PROJECT_ID}/boq-items`)) return jsonResponse(200, [BOQ_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/quote-items`)) return jsonResponse(200, [QUOTE_ITEM]);
      if (url.endsWith(`/projects/${PROJECT_ID}/matches`)) {
        matchesCall += 1;
        return jsonResponse(200, {
          project_id: PROJECT_ID,
          matches: [matchesCall === 1 ? SUGGESTED_MATCH : CONFIRMED_MATCH],
          disclaimer: "Similarity disclaimer text.",
        });
      }
      if (url.endsWith(`/matches/${MATCH_ID}/confirm`) && init?.method === "POST")
        return jsonResponse(200, CONFIRMED_MATCH);
      return jsonResponse(404, { detail: `unexpected ${url}` });
    });
    try {
      localStorage.setItem("procureai.reviewerName", "Gyan");
    } catch {
      /* ignore */
    }

    mount();
    await screen.findByText("suggested");

    // No ack checkbox rendered for a clean match.
    expect(screen.queryByTestId(`match-ack-${MATCH_ID}`)).toBeNull();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^confirm$/i }));

    await waitFor(() => expect(screen.getByText("confirmed")).toBeInTheDocument());
    const confirmPosts = spy.mock.calls.filter(
      ([u, init]) =>
        String(u).endsWith(`/matches/${MATCH_ID}/confirm`)
        && (init as RequestInit | undefined)?.method === "POST",
    );
    expect(confirmPosts).toHaveLength(1);
    const body = JSON.parse(String(confirmPosts[0][1]?.body));
    expect(body.acknowledge_unit_mismatch).toBeUndefined();
    expect(body.reviewer).toBe("Gyan");

    try {
      localStorage.removeItem("procureai.reviewerName");
    } catch {
      /* ignore */
    }
  });
});
