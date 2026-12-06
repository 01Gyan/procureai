import { describe, it, expect, afterEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";

import Account from "./Account";
import * as api from "@/lib/api";
import type { AccountProfile } from "@/lib/api";

const OWNER: AccountProfile = {
  email: "owner@acme.test",
  role: "buyer_owner_admin",
  status: "active",
  organization: {
    name: "Acme Buyer Co",
    kind: "buyer",
    status: "active",
    created_at: "2026-01-15T09:00:00Z",
    member_count: 4,
    can_edit: true,
  },
};

const OFFICER: AccountProfile = {
  ...OWNER,
  email: "po@acme.test",
  role: "procurement_officer",
  organization: { ...OWNER.organization, can_edit: false },
};

const mount = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Account />
      </MemoryRouter>
    </QueryClientProvider>,
  );

describe("<Account />", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the authenticated buyer's profile and organization", async () => {
    vi.spyOn(api, "getAccountProfile").mockResolvedValue(OWNER);
    mount();
    expect(await screen.findByText("owner@acme.test")).toBeInTheDocument();
    expect(screen.getByText("Owner / admin")).toBeInTheDocument();
    expect(screen.getByText("Acme Buyer Co")).toBeInTheDocument();
    expect(screen.getByText("Buyer organization")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument(); // member count
  });

  it("shows the global display IDs for the user and organization", async () => {
    vi.spyOn(api, "getAccountProfile").mockResolvedValue({
      ...OWNER,
      display_id: "USR-0001",
      organization: { ...OWNER.organization, display_id: "ORG-0007" },
    });
    mount();
    expect(await screen.findByText("USR-0001")).toBeInTheDocument();
    expect(screen.getByText("ORG-0007")).toBeInTheDocument();
  });

  it("omits the ID row for a legacy record without a display ID", async () => {
    vi.spyOn(api, "getAccountProfile").mockResolvedValue(OWNER); // no display_id
    mount();
    await screen.findByText("owner@acme.test");
    expect(screen.queryByText(/^USR-/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^ORG-/)).not.toBeInTheDocument();
  });

  it("hides the rename form for a non-owner role", async () => {
    vi.spyOn(api, "getAccountProfile").mockResolvedValue(OFFICER);
    mount();
    expect(await screen.findByText("po@acme.test")).toBeInTheDocument();
    expect(screen.queryByTestId("org-rename-save")).not.toBeInTheDocument();
    expect(
      screen.getByText(/Only your organization's owner \/ admin can change/i),
    ).toBeInTheDocument();
  });

  it("renames the organization for an owner-admin", async () => {
    vi.spyOn(api, "getAccountProfile").mockResolvedValue(OWNER);
    const rename = vi
      .spyOn(api, "renameOrganization")
      .mockResolvedValue({ ...OWNER.organization, name: "Acme Procurement" });
    mount();
    const input = await screen.findByTestId("org-name-input");
    await userEvent.clear(input);
    await userEvent.type(input, "Acme Procurement");
    await userEvent.click(screen.getByTestId("org-rename-save"));
    await waitFor(() => expect(rename).toHaveBeenCalledWith("Acme Procurement"));
    expect(await screen.findByText(/renamed to "Acme Procurement"/)).toBeInTheDocument();
  });

  it("surfaces a load error", async () => {
    vi.spyOn(api, "getAccountProfile").mockRejectedValue(new Error("boom"));
    mount();
    expect(await screen.findByText("Could not load your account")).toBeInTheDocument();
  });
});
