import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import {
  ApiError,
  approveRegistration,
  listRegistrations,
  rejectRegistration,
  type AdminRegistration,
  type AdminRegistrationList,
} from "@/lib/api";

const inputClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

function friendlyError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 409) return "Request already processed.";
    if (err.status === 400) return "Rejection reason not accepted (avoid flagged words).";
    if (err.status === 404) return "Registration not found.";
  }
  return "Action failed.";
}

export default function Registrations() {
  const qc = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<"pending" | "approved" | "rejected" | "">("pending");
  const [kindFilter, setKindFilter] = useState<"buyer" | "supplier" | "">("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState<string | null>(null);
  const [rejectTarget, setRejectTarget] = useState<AdminRegistration | null>(null);
  const [rejectReason, setRejectReason] = useState("");

  const params = {
    status: statusFilter || undefined,
    kind: kindFilter || undefined,
    q: q.trim() || undefined,
    page,
    page_size: 20,
  };

  const query = useQuery<AdminRegistrationList>({
    queryKey: ["admin-registrations", params],
    queryFn: ({ signal }) => listRegistrations(params, signal),
    staleTime: 15_000,
  });

  const approveM = useMutation({
    mutationFn: (id: string) => approveRegistration(id),
    onSuccess: () => {
      setActionError(null);
      qc.invalidateQueries({ queryKey: ["admin-registrations"] });
    },
    onError: (err) => setActionError(friendlyError(err)),
  });

  const rejectM = useMutation({
    mutationFn: (args: { id: string; reason: string }) =>
      rejectRegistration(args.id, args.reason),
    onSuccess: () => {
      setActionError(null);
      setRejectTarget(null);
      setRejectReason("");
      qc.invalidateQueries({ queryKey: ["admin-registrations"] });
    },
    onError: (err) => setActionError(friendlyError(err)),
  });

  function startReject(r: AdminRegistration) {
    setRejectTarget(r);
    setRejectReason("");
    setActionError(null);
  }

  function submitReject(e: FormEvent) {
    e.preventDefault();
    if (!rejectTarget || !rejectReason.trim()) return;
    rejectM.mutate({ id: rejectTarget.id, reason: rejectReason.trim() });
  }

  function confirmApprove(r: AdminRegistration) {
    if (window.confirm(
      `Approve ${r.kind} registration "${r.organization_name}" for ${r.applicant_email}?\n\nThis creates an active organisation, user, and owner membership.`
    )) {
      approveM.mutate(r.id);
    }
  }

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8"
      data-testid="admin-registrations-root"
    >
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Registration requests"
        standfirst="Review and action pending buyer and supplier self-registration requests."
      />
      <Panel>
        <PanelHeader label="REQUESTS" />
        <PanelBody>
          <div className="flex flex-wrap gap-3 pb-4">
            <Field label="STATUS" htmlFor="reg-filter-status">
              <select
                id="reg-filter-status"
                value={statusFilter}
                onChange={(e) => { setStatusFilter(e.target.value as any); setPage(1); }}
                className={inputClass}
                data-testid="reg-filter-status"
              >
                <option value="pending">Pending</option>
                <option value="approved">Approved</option>
                <option value="rejected">Rejected</option>
                <option value="">All</option>
              </select>
            </Field>
            <Field label="KIND" htmlFor="reg-filter-kind">
              <select
                id="reg-filter-kind"
                value={kindFilter}
                onChange={(e) => { setKindFilter(e.target.value as any); setPage(1); }}
                className={inputClass}
                data-testid="reg-filter-kind"
              >
                <option value="">All</option>
                <option value="buyer">Buyer</option>
                <option value="supplier">Supplier</option>
              </select>
            </Field>
            <Field label="SEARCH" htmlFor="reg-filter-q">
              <input
                id="reg-filter-q"
                type="text"
                placeholder="Organisation name or email"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") setPage(1); }}
                className={inputClass}
                data-testid="reg-filter-q"
              />
            </Field>
          </div>

          {actionError && <InlineError>{actionError}</InlineError>}

          {query.isLoading ? (
            <p className="text-[13px] text-[var(--ink-500)]">Loading…</p>
          ) : query.isError ? (
            <InlineError>Failed to load registrations.</InlineError>
          ) : !query.data || query.data.items.length === 0 ? (
            <p className="text-[13px] text-[var(--ink-500)]" data-testid="reg-empty">
              No registrations match the filters.
            </p>
          ) : (
            <table className="w-full border-collapse text-[13px]" data-testid="reg-table">
              <thead>
                <tr className="border-b border-[var(--rule)] text-left text-[11px] uppercase text-[var(--ink-500)]">
                  <th className="py-2 pr-4">Submitted</th>
                  <th className="py-2 pr-4">Kind</th>
                  <th className="py-2 pr-4">Organisation</th>
                  <th className="py-2 pr-4">Applicant</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Actions</th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((r) => (
                  <tr key={r.id} className="border-b border-[var(--rule)]" data-testid={`reg-row-${r.id}`}>
                    <td className="py-2 pr-4">{new Date(r.submitted_at).toLocaleString()}</td>
                    <td className="py-2 pr-4 uppercase">{r.kind}</td>
                    <td className="py-2 pr-4">{r.organization_name}</td>
                    <td className="py-2 pr-4">
                      {r.applicant_full_name} <span className="text-[11px] text-[var(--ink-500)]">({r.applicant_email})</span>
                    </td>
                    <td className="py-2 pr-4">
                      <span className="rounded-[2px] bg-[var(--surface-paper)] px-2 py-0.5 text-[11px] uppercase">
                        {r.status}
                      </span>
                      {r.rejection_reason && (
                        <div className="text-[11px] text-[var(--ink-500)]">{r.rejection_reason}</div>
                      )}
                    </td>
                    <td className="py-2 pr-4">
                      {r.status === "pending" ? (
                        <div className="flex gap-2">
                          <Button
                            size="sm"
                            onClick={() => confirmApprove(r)}
                            disabled={approveM.isPending}
                            data-testid={`reg-approve-${r.id}`}
                          >
                            Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => startReject(r)}
                            disabled={rejectM.isPending}
                            data-testid={`reg-reject-${r.id}`}
                          >
                            Reject
                          </Button>
                        </div>
                      ) : (
                        <span className="text-[11px] text-[var(--ink-500)]">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {query.data && query.data.total_pages > 1 && (
            <div className="flex items-center justify-between pt-4 text-[12px] text-[var(--ink-500)]">
              <span>
                Page {query.data.page} of {query.data.total_pages} ({query.data.total} total)
              </span>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}>
                  Previous
                </Button>
                <Button size="sm" variant="outline"
                  disabled={!query.data || page >= query.data.total_pages}
                  onClick={() => setPage((p) => p + 1)}>
                  Next
                </Button>
              </div>
            </div>
          )}

          {rejectTarget && (
            <form
              onSubmit={submitReject}
              className="mt-6 space-y-3 rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] p-4"
              data-testid="reg-reject-form"
            >
              <p className="text-[13px] text-[var(--ink-700)]">
                Reject <strong>{rejectTarget.organization_name}</strong>?
              </p>
              <Field label="REASON" htmlFor="reg-reject-reason" required>
                <input
                  id="reg-reject-reason"
                  type="text"
                  maxLength={500}
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  className={inputClass}
                  data-testid="reg-reject-reason"
                />
              </Field>
              <div className="flex gap-2">
                <Button type="submit" size="sm" disabled={rejectM.isPending}
                  data-testid="reg-reject-submit">
                  {rejectM.isPending ? "Rejecting…" : "Confirm reject"}
                </Button>
                <Button type="button" size="sm" variant="outline"
                  onClick={() => setRejectTarget(null)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
