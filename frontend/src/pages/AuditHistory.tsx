import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { listAuditEvents, type AuditEventRead } from "@/lib/api";

const PAGE_SIZE = 50;

/** Audit History — reads GET /audit-events for the signed-in tenant.
 *
 * The backend scopes results to the caller's organization: a buyer's
 * session sees their tenant's events; a Platform Admin sees Platform
 * events. No tenant / organization_id ever flows from the client.
 */
export default function AuditHistory() {
  const [entityType, setEntityType] = useState<string>("");
  const [action, setAction] = useState<string>("");
  const [page, setPage] = useState(0);

  const query = useQuery<AuditEventRead[]>({
    queryKey: ["audit-events", { entityType, action, page }],
    queryFn: ({ signal }) =>
      listAuditEvents(
        {
          limit: PAGE_SIZE,
          offset: page * PAGE_SIZE,
          entity_type: entityType || undefined,
          action: action || undefined,
        },
        signal,
      ),
    staleTime: 15_000,
  });

  const rows = query.data ?? [];

  return (
    <div className="space-y-6" data-testid="audit-history-root">
      <PageHeader
        kicker="AUDIT HISTORY"
        title="Audit history"
        standfirst="Every state change in your tenant: who did what, when, with the request id."
      />
      <Panel>
        <PanelHeader
          label="FILTERS"
          actions={
            <div className="flex gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={page === 0 || query.isFetching}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                data-testid="audit-prev"
              >
                Prev
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={rows.length < PAGE_SIZE || query.isFetching}
                onClick={() => setPage((p) => p + 1)}
                data-testid="audit-next"
              >
                Next
              </Button>
            </div>
          }
        />
        <PanelBody>
          <div className="flex flex-wrap items-center gap-3 pb-4">
            <label className="flex items-center gap-2 text-[12px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
              Entity type
              <select
                value={entityType}
                onChange={(e) => {
                  setEntityType(e.target.value);
                  setPage(0);
                }}
                data-testid="audit-filter-entity"
                className="rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2 py-1 text-[12px] text-[var(--ink-900)]"
              >
                <option value="">All</option>
                <option value="project">project</option>
                <option value="document">document</option>
                <option value="supplier">supplier</option>
                <option value="match">match</option>
                <option value="compliance_check">compliance_check</option>
                <option value="anomaly_flag">anomaly_flag</option>
                <option value="organization">organization</option>
                <option value="user">user</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-[12px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
              Action
              <input
                type="text"
                value={action}
                onChange={(e) => {
                  setAction(e.target.value);
                  setPage(0);
                }}
                placeholder="noun.verb"
                data-testid="audit-filter-action"
                className="rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2 py-1 text-[12px] text-[var(--ink-900)]"
              />
            </label>
          </div>

          {query.isLoading && (
            <div
              data-testid="audit-loading"
              className="py-6 text-center font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
            >
              Loading…
            </div>
          )}
          {query.isError && (
            <div
              data-testid="audit-error"
              role="alert"
              className="py-6 text-center font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--flag-risk,#9b2a2a)]"
            >
              Could not load audit history.
            </div>
          )}
          {!query.isLoading && !query.isError && rows.length === 0 && (
            <div
              data-testid="audit-empty"
              className="py-6 text-center text-[13px] text-[var(--ink-600)]"
            >
              No events match the current filters.
            </div>
          )}
          {rows.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-[12px]">
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left uppercase tracking-[0.1em] text-[var(--ink-600)]">
                    <th className="py-2 pr-4 font-normal">When</th>
                    <th className="py-2 pr-4 font-normal">Action</th>
                    <th className="py-2 pr-4 font-normal">Entity</th>
                    <th className="py-2 pr-4 font-normal">Actor</th>
                    <th className="py-2 pr-4 font-normal">Metadata</th>
                    <th className="py-2 pr-4 font-normal">Request id</th>
                  </tr>
                </thead>
                <tbody data-testid="audit-rows">
                  {rows.map((r) => (
                    <tr
                      key={r.id}
                      data-testid={`audit-row-${r.id}`}
                      className="border-b border-[var(--rule)] align-top"
                    >
                      <td className="py-2 pr-4 whitespace-nowrap font-mono">
                        {new Date(r.occurred_at).toISOString().replace("T", " ").slice(0, 19)}
                      </td>
                      <td className="py-2 pr-4 font-mono">{r.action}</td>
                      <td className="py-2 pr-4 font-mono">
                        {r.entity_type}
                        {r.entity_id ? ` · ${r.entity_id.slice(0, 8)}` : ""}
                      </td>
                      <td className="py-2 pr-4 font-mono">
                        {r.actor_role ?? "—"}
                        {r.actor_user_id ? ` · ${r.actor_user_id.slice(0, 8)}` : ""}
                      </td>
                      <td className="py-2 pr-4 font-mono text-[11px] text-[var(--ink-600)]">
                        {Object.keys(r.event_metadata ?? {}).length === 0
                          ? "—"
                          : JSON.stringify(r.event_metadata)}
                      </td>
                      <td className="py-2 pr-4 font-mono text-[11px] text-[var(--ink-600)]">
                        {r.request_id ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="pt-3 text-[11px] text-[var(--ink-600)]">
            Page {page + 1}
            {rows.length === PAGE_SIZE ? " (more may be available)" : ""}
          </p>
        </PanelBody>
      </Panel>
    </div>
  );
}
