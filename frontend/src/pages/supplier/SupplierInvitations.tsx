import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { Td, Th } from "@/pages/Projects";
import { respondSupplierOpportunity, whoami } from "@/lib/api";
import { useSupplierOpportunities } from "@/lib/useSupplier";
import { opportunityStatusKind } from "./status";
import { formatDateTime, humanize } from "@/lib/format";

const RESPONDABLE = ["invited"];

/** Project invitations for this supplier organisation. Only the owner may
 *  accept or decline (the server enforces this too); a quotation user sees
 *  the list read-only. */
export default function SupplierInvitations() {
  const me = useQuery({ queryKey: ["whoami"], queryFn: ({ signal }) => whoami(signal), retry: false, staleTime: 5 * 60 * 1000 });
  const canRespond = me.data?.role === "supplier_owner_admin";
  const qc = useQueryClient();
  const { query, opportunities, pending } = useSupplierOpportunities();
  const [filter, setFilter] = useState<"all" | "invited" | "accepted" | "declined">("all");

  const respond = useMutation({
    mutationFn: ({ id, accept }: { id: string; accept: boolean }) => respondSupplierOpportunity(id, accept),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["supplier-opportunities"] }),
  });

  const match = (s: string) => filter === "all" ? true
    : filter === "accepted" ? (s === "accepted" || s === "submitted")
    : filter === "declined" ? (s === "declined" || s === "withdrawn")
    : s === "invited";
  const shown = opportunities.filter((o) => match(o.status));
  const countOf = (f: typeof filter) => opportunities.filter((o) => f === "all" ? true
    : f === "accepted" ? (o.status === "accepted" || o.status === "submitted")
    : f === "declined" ? (o.status === "declined" || o.status === "withdrawn") : o.status === "invited").length;

  return (
    <div className="space-y-6">
      <PageHeader title="Project invitations" standfirst="Projects a buyer has invited your organisation to quote. Accept to open the project workspace, or decline. Only the organisation owner can respond." />
      <Panel>
        <PanelHeader label="INVITATIONS" meta={pending ? undefined : `${shown.length} shown`} />
        <PanelBody className="p-0">
          {!pending && !query.isError && opportunities.length > 0 && (
            <div className="flex flex-wrap gap-1.5 border-b border-[var(--rule)] px-5 py-3" role="group" aria-label="Filter invitations">
              {(["all", "invited", "accepted", "declined"] as const).map((f) => (
                <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}
                  className={"rounded-[2px] border px-2.5 py-1 text-[12px] " + (filter === f
                    ? "border-[var(--ink-900)] bg-[var(--ink-900)] text-[var(--surface-panel)]"
                    : "border-[var(--rule)] text-[var(--ink-600)] hover:bg-[var(--surface-sunk)]")}>
                  {f === "all" ? "All" : humanize(f)} <span className="font-mono tabular-nums">{countOf(f)}</span>
                </button>
              ))}
            </div>
          )}
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending ? <PendingMigration feature="Project invitations" testId="supplier-pending-migration" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load invitations.</p>
            : opportunities.length === 0 ? (
              <div className="px-5"><EmptyState title="No invitations yet" description="No buyer has invited your organisation to quote. Nothing is shown until one does." /></div>
            ) : shown.length === 0 ? (
              <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]" data-testid="supplier-no-opportunities">No invitation matches this filter.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]" data-testid="supplier-opportunities">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th>Project</Th><Th>Buyer</Th><Th className="w-[14%]">Status</Th>
                      <Th className="w-[16%] text-right">Respond by</Th><Th className="w-[18%] text-right">Action</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((o) => {
                      // Accepted / submitted invitations open the supplier's
                      // project workspace. Declined / withdrawn have no
                      // workspace to open, so render as plain text. Invited
                      // rows keep their existing link to the opportunity
                      // page for review before responding.
                      const engaged = o.status === "accepted" || o.status === "submitted";
                      const linkable = engaged || o.status === "invited";
                      const linkClass = engaged
                        // Persistent underline + pointer so an accepted row
                        // reads as clickable at a glance; hover brightens.
                        ? "cursor-pointer font-medium text-[var(--ink-900)] underline decoration-[var(--rule)] decoration-1 underline-offset-4 hover:decoration-[var(--accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                        : "cursor-pointer text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]";
                      return (
                      <tr key={o.access_id} className="border-b border-[var(--rule)] last:border-b-0">
                        <Td>
                          {linkable
                            ? <Link
                                to={`/supplier/opportunities/${o.access_id}`}
                                className={linkClass}
                                data-testid={`supplier-open-${o.access_id}`}
                                aria-label={engaged ? `Open ${o.project_name} workspace` : `Review ${o.project_name} invitation`}
                              >{o.project_name}</Link>
                            : <span className="text-[var(--ink-900)]">{o.project_name}</span>}
                        </Td>
                        <Td className="text-[var(--ink-600)]">{o.buyer_name}</Td>
                        <Td><StatusPill kind={opportunityStatusKind(o.status)}>{humanize(o.status)}</StatusPill></Td>
                        <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{o.response_due_at ? formatDateTime(o.response_due_at) : "—"}</Td>
                        <Td className="text-right">
                          {canRespond && RESPONDABLE.includes(o.status) && (
                            <span className="inline-flex gap-2">
                              <Button size="sm" disabled={respond.isPending} onClick={() => respond.mutate({ id: o.access_id, accept: true })} data-testid={`supplier-accept-${o.access_id}`}>Accept</Button>
                              <Button size="sm" variant="outline" disabled={respond.isPending} onClick={() => respond.mutate({ id: o.access_id, accept: false })} data-testid={`supplier-decline-${o.access_id}`}>Decline</Button>
                            </span>
                          )}
                        </Td>
                      </tr>
                    );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          {respond.isError && <p role="alert" className="border-t border-[var(--rule)] px-5 py-2 text-[13px] text-[var(--flag-risk)]">Could not record your response.</p>}
        </PanelBody>
      </Panel>
    </div>
  );
}
