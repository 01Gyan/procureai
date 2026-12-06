import { describe, it, expect, afterEach, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";

import SupplierOpportunity from "./SupplierOpportunity";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const line = { id: "b1", line_no: 1, item_code: "C1", description: "Cable 4C x 16", specification: "XLPE",
  quantity: "100", unit: "m", requirements: {}, mandatory: ["voltage"] };

function wire(routes: Record<string, () => Response>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    const path = String(input).replace(/^https?:\/\/[^/]+/, "");
    const key = `${init?.method ?? "GET"} ${path}`;
    calls.push({ key, body: init?.body });
    if (path.startsWith("/auth/csrf")) return Promise.resolve(json(200, { csrf_token: "t" }));
    return Promise.resolve(routes[key]?.() ?? json(200, []));
  });
  return calls;
}

const mount = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter initialEntries={["/supplier/opportunities/a1"]}>
      <Routes><Route path="/supplier/opportunities/:accessId" element={<SupplierOpportunity />} /></Routes>
    </MemoryRouter>
  </QueryClientProvider>,
);

describe("<SupplierOpportunity />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the BOQ, uploads a quotation as multipart, and only calls supplier-scoped endpoints", async () => {
    const calls = wire({
      "GET /supplier/opportunities/a1/boq": () => json(200, [line]),
      "GET /supplier/opportunities/a1/compliance-feedback": () => json(403, { detail: "feedback_not_shared" }),
      "POST /supplier/opportunities/a1/submissions": () =>
        json(201, { id: "d1", filename: "quote.pdf", parse_status: "pending", created_at: "2026-12-05T00:00:00Z" }),
    });
    mount();
    expect(await screen.findByText("Cable 4C x 16")).toBeInTheDocument();
    expect(await screen.findByTestId("feedback-not-shared")).toBeInTheDocument();

    const file = new File(["%PDF"], "quote.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByTestId("supplier-upload-file"), { target: { files: [file] } });
    // The selected filename surfaces in the new document-upload field.
    expect(screen.getByTestId("supplier-upload-selected")).toHaveTextContent("quote.pdf");
    fireEvent.click(screen.getByTestId("supplier-upload-submit"));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /supplier/opportunities/a1/submissions"
      && c.body instanceof FormData)).toBe(true));
    expect(calls.every((c) => c.key.includes("/supplier/") || c.key.includes("/auth/"))).toBe(true);
  });

  it("refuses an unsupported file type on the client and does not call the server", async () => {
    const calls = wire({
      "GET /supplier/opportunities/a1/boq": () => json(200, [line]),
      "GET /supplier/opportunities/a1/compliance-feedback": () => json(403, { detail: "feedback_not_shared" }),
    });
    mount();
    await screen.findByText("Cable 4C x 16");

    // .docx is blocked by the supplier quotation allowlist.
    const docx = new File(["x"], "quote.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    fireEvent.change(screen.getByTestId("supplier-upload-file"), { target: { files: [docx] } });
    expect(await screen.findByTestId("supplier-upload-type-error")).toHaveTextContent(
      /not a supported quotation format/i,
    );
    // Submit button stays disabled; even forcing a click uploads nothing.
    expect(screen.getByTestId("supplier-upload-submit")).toBeDisabled();
    expect(calls.some((c) => c.key === "POST /supplier/opportunities/a1/submissions")).toBe(false);
  });

  it("sends a clarification and a delivery commitment", async () => {
    const calls = wire({ "GET /supplier/opportunities/a1/boq": () => json(200, [line]) });
    mount();
    await screen.findByText("Cable 4C x 16");
    fireEvent.change(screen.getByTestId("ask-subject"), { target: { value: "Armour type?" } });
    fireEvent.change(screen.getByTestId("ask-body"), { target: { value: "Steel wire or strip?" } });
    fireEvent.click(screen.getByTestId("ask-send"));
    fireEvent.change(screen.getByTestId("commit-line"), { target: { value: "b1" } });
    fireEvent.change(screen.getByTestId("commit-date"), { target: { value: "2027-02-01" } });
    fireEvent.click(screen.getByTestId("commit-save"));
    await waitFor(() => {
      expect(calls.map((c) => c.key)).toContain("POST /supplier/opportunities/a1/clarifications");
      expect(calls.map((c) => c.key)).toContain("PUT /supplier/opportunities/a1/commitments");
    });
  });

  it("explains the pending migration instead of showing empty data", async () => {
    wire({ "GET /supplier/opportunities/a1/boq": () => json(503, { detail: "feature_pending_migration" }) });
    mount();
    expect(await screen.findByText(/migration 20261207_0013/)).toBeInTheDocument();
  });
});
