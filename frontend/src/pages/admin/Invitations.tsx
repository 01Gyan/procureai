import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import {
  ApiError,
  createInvitation,
  listInvitations,
  listOrganizations,
  revokeInvitation,
  type CreateInvitationResult,
  type InvitationStatus,
  type OrganizationSummary,
} from "@/lib/api";

const inputClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

const BUYER_ROLES = [
  "buyer_owner_admin",
  "procurement_officer",
  "buyer_approver",
];
const SUPPLIER_ROLES = [
  "supplier_owner_admin",
  "supplier_quotation_user",
];

function friendlyError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 404) return "Organisation not found.";
    if (err.status === 400) return "Selected role does not match the organisation type.";
    if (err.status === 422) return "Check the form values.";
  }
  return "Failed to create the invitation.";
}

export default function Invitations() {
  const queryClient = useQueryClient();
  const orgsQuery = useQuery({
    queryKey: ["admin-orgs-all"],
    queryFn: ({ signal }) => listOrganizations({ page_size: 100 }, signal),
    staleTime: 60_000,
  });

  const [orgId, setOrgId] = useState<string>("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<string>("");
  const [result, setResult] = useState<CreateInvitationResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectedOrg: OrganizationSummary | undefined =
    orgsQuery.data?.items.find((o) => o.id === orgId);

  const availableRoles =
    selectedOrg?.kind === "buyer" ? BUYER_ROLES
    : selectedOrg?.kind === "supplier" ? SUPPLIER_ROLES
    : [];

  // Clear role if it no longer matches the selected org kind.
  useEffect(() => {
    if (role && !availableRoles.includes(role)) setRole("");
  }, [role, availableRoles]);

  const mutation = useMutation({
    mutationFn: () => createInvitation({ organization_id: orgId, email, role }),
    onSuccess: (r) => {
      setResult(r);
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-invitations"] });
    },
    onError: (err) => setError(friendlyError(err)),
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!orgId || !email.trim() || !role) {
      setError("All fields are required.");
      return;
    }
    setError(null);
    mutation.mutate();
  }

  function resetForm() {
    setResult(null);
    setEmail("");
    setRole("");
  }

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 px-4 py-6 md:px-6"
      data-testid="admin-invitations-root"
    >
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Invitations"
        standfirst="Invite a user into an existing buyer or supplier organisation at a specific role, and track or revoke pending invitations."
      />
      <Panel>
        <PanelHeader label="NEW INVITATION" />
        <PanelBody>
          {result ? (
            <div className="space-y-4" data-testid="invite-result">
              <p className="text-[13px] text-[var(--ink-700)]">
                Invitation created. Share this URL with the invitee — the token
                is shown <strong>once</strong> and cannot be recovered:
              </p>
              <pre
                className="overflow-auto rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] p-3 text-[12px]"
                data-testid="invite-url"
              >
                {window.location.origin}/invitations/{result.token}
              </pre>
              <div className="text-[12px] text-[var(--ink-500)]">
                Expires {new Date(result.expires_at).toLocaleString()}.
              </div>
              <Button onClick={resetForm}>Create another</Button>
            </div>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Field label="ORGANISATION" htmlFor="inv-org" required>
                <select
                  id="inv-org"
                  value={orgId}
                  onChange={(e) => setOrgId(e.target.value)}
                  className={inputClass}
                  disabled={orgsQuery.isLoading || mutation.isPending}
                  data-testid="invite-org"
                >
                  <option value="">Select…</option>
                  {orgsQuery.data?.items.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name} ({o.kind})
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="EMAIL" htmlFor="inv-email" required>
                <input
                  id="inv-email"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={inputClass}
                  disabled={mutation.isPending}
                  data-testid="invite-email"
                />
              </Field>
              <Field label="ROLE" htmlFor="inv-role" required>
                <select
                  id="inv-role"
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  className={inputClass}
                  disabled={!selectedOrg || mutation.isPending}
                  data-testid="invite-role"
                >
                  <option value="">Select…</option>
                  {availableRoles.map((r) => (
                    <option key={r} value={r}>{r.replaceAll("_", " ")}</option>
                  ))}
                </select>
              </Field>
              {error && <InlineError>{error}</InlineError>}
              <Button type="submit" disabled={mutation.isPending} data-testid="invite-submit">
                {mutation.isPending ? "Creating…" : "Create invitation"}
              </Button>
            </form>
          )}
        </PanelBody>
      </Panel>
      <InvitationList />
    </div>
  );
}

const STATUSES: (InvitationStatus | "")[] = ["", "pending", "accepted", "expired", "revoked"];

function InvitationList() {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<InvitationStatus | "">("pending");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["admin-invitations", status, q, page],
    queryFn: ({ signal }) => listInvitations({ status, q: q.trim(), page, page_size: 25 }, signal),
  });

  const revoke = useMutation({
    mutationFn: (id: string) => revokeInvitation(id),
    onSuccess: () => {
      setRevokeError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin-invitations"] });
      void queryClient.invalidateQueries({ queryKey: ["admin-overview"] });
    },
    onError: (err) =>
      setRevokeError(err instanceof ApiError && err.status === 409
        ? "This invitation is no longer pending."
        : "Failed to revoke the invitation."),
  });

  return (
    <Panel>
      <PanelHeader label="ALL INVITATIONS" />
      <PanelBody className="space-y-3">
        <div className="flex flex-wrap gap-3">
          <label className="flex items-center gap-2 text-[13px]">
            Status
            <select
              value={status}
              onChange={(e) => { setStatus(e.target.value as InvitationStatus | ""); setPage(1); }}
              className={inputClass + " w-auto"}
              data-testid="invite-filter-status"
            >
              {STATUSES.map((st) => <option key={st} value={st}>{st || "all"}</option>)}
            </select>
          </label>
          <input
            type="search"
            placeholder="Search email or organisation"
            aria-label="Search invitations"
            value={q}
            onChange={(e) => { setQ(e.target.value); setPage(1); }}
            className={inputClass + " max-w-xs"}
            data-testid="invite-filter-q"
          />
        </div>
        {revokeError && <InlineError>{revokeError}</InlineError>}
        {list.isLoading ? (
          <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
        ) : list.isError || !list.data ? (
          <InlineError>Could not load invitations.</InlineError>
        ) : list.data.items.length === 0 ? (
          <p className="text-[13px] text-[var(--ink-600)]" data-testid="invite-list-empty">No invitations match.</p>
        ) : (
          <table className="w-full text-left text-[13px]" data-testid="invite-list">
            <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
              <tr>
                <th className="py-1.5 pr-4">Email</th><th className="pr-4">Organisation</th><th className="pr-4">Role</th>
                <th className="pr-4">Status</th><th className="pr-4">Expires</th><th><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((inv) => (
                <tr key={inv.id} className="border-t border-[var(--rule)]">
                  <td className="py-1.5 pr-4">{inv.email}</td>
                  <td className="pr-4">{inv.organization_name ?? "—"}</td>
                  <td className="pr-4">{inv.role.replaceAll("_", " ")}</td>
                  <td className="pr-4 capitalize" data-testid={`invite-status-${inv.id}`}>{inv.status}</td>
                  <td className="pr-4 tabular-nums">{new Date(inv.expires_at).toLocaleDateString()}</td>
                  <td className="text-right">
                    {inv.status === "pending" && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={revoke.isPending}
                        onClick={() => {
                          if (window.confirm(`Revoke the invitation for ${inv.email}? The link stops working.`)) {
                            revoke.mutate(inv.id);
                          }
                        }}
                        data-testid={`invite-revoke-${inv.id}`}
                      >
                        Revoke
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {list.data && list.data.total_pages > 1 && (
          <div className="flex items-center gap-3 text-[13px]">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <span className="tabular-nums">Page {page} of {list.data.total_pages}</span>
            <Button size="sm" variant="outline" disabled={page >= list.data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}
