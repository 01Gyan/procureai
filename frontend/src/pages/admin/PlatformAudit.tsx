import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { InlineError } from "@/pages/Projects";
import { listOrganizations, listPlatformAudit } from "@/lib/api";

const inputClass =
  "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

// Every entity_type the backend emits (grep of emit_audit callers).
const ENTITY_TYPES = ["", "agent_run", "anomaly_flag", "compliance_check", "delivery_commitment", "delivery_record",
  "document", "invitation", "match", "milestone", "organization", "project", "registration", "supplier",
  "supplier_access", "supplier_message", "supplier_record", "user"];

/** Cross-tenant audit trail — Super Admin only (route + API). Read-only. */
export default function PlatformAudit() {
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [orgId, setOrgId] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [page, setPage] = useState(1);

  const orgs = useQuery({
    queryKey: ["admin-orgs-all"],
    queryFn: ({ signal }) => listOrganizations({ page_size: 100 }, signal),
    staleTime: 60_000,
  });

  const params = {
    action: action.trim(),
    entity_type: entityType,
    organization_id: orgId,
    // date inputs are local calendar days; send whole-day bounds in UTC
    since: since ? `${since}T00:00:00Z` : undefined,
    until: until ? `${until}T23:59:59Z` : undefined,
    page,
    page_size: 50,
  };
  const audit = useQuery({
    queryKey: ["admin-audit", params],
    queryFn: ({ signal }) => listPlatformAudit(params, signal),
  });

  const reset = (fn: (v: string) => void) => (v: string) => { fn(v); setPage(1); };

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8" data-testid="admin-audit-root">
      <PageHeader
        kicker="PLATFORM ADMIN · SUPER ADMIN"
        title="Audit history"
        standfirst="Every recorded state change across all organisations: who did what, to which record, and when."
      />
      <Panel>
        <PanelHeader label="FILTERS" />
        <PanelBody className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-[12px]">
            Action contains
            <input className={inputClass} value={action} onChange={(e) => reset(setAction)(e.target.value)}
              placeholder="e.g. invitation" data-testid="audit-filter-action" />
          </label>
          <label className="flex flex-col gap-1 text-[12px]">
            Record type
            <select className={inputClass} value={entityType} onChange={(e) => reset(setEntityType)(e.target.value)}
              data-testid="audit-filter-entity">
              {ENTITY_TYPES.map((t) => <option key={t} value={t}>{t || "any"}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[12px]">
            Organisation
            <select className={inputClass} value={orgId} onChange={(e) => reset(setOrgId)(e.target.value)}
              data-testid="audit-filter-org">
              <option value="">any</option>
              {orgs.data?.items.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[12px]">
            From
            <input type="date" className={inputClass} value={since} onChange={(e) => reset(setSince)(e.target.value)} />
          </label>
          <label className="flex flex-col gap-1 text-[12px]">
            To
            <input type="date" className={inputClass} value={until} onChange={(e) => reset(setUntil)(e.target.value)} />
          </label>
        </PanelBody>
      </Panel>
      <Panel>
        <PanelHeader label={audit.data ? `EVENTS · ${audit.data.total}` : "EVENTS"} />
        <PanelBody className="space-y-3">
          {audit.isLoading ? (
            <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
          ) : audit.isError || !audit.data ? (
            <InlineError>Could not load audit events.</InlineError>
          ) : audit.data.items.length === 0 ? (
            <p className="text-[13px] text-[var(--ink-600)]" data-testid="audit-empty">No events match these filters.</p>
          ) : (
            <table className="w-full text-left text-[13px]" data-testid="audit-table">
              <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
                <tr>
                  <th className="py-1.5 pr-4">When</th><th className="pr-4">Actor</th><th className="pr-4">Action</th>
                  <th className="pr-4">Record</th><th>Organisation</th>
                </tr>
              </thead>
              <tbody>
                {audit.data.items.map((e) => (
                  <tr key={e.id} className="border-t border-[var(--rule)] align-top">
                    <td className="py-1.5 pr-4 tabular-nums">{new Date(e.occurred_at).toLocaleString()}</td>
                    <td className="pr-4">
                      {e.actor_email ?? "system"}
                      {e.actor_role && <div className="text-[11px] text-[var(--ink-600)]">{e.actor_role}</div>}
                    </td>
                    <td className="pr-4 font-mono text-[12px]">{e.action}</td>
                    <td className="pr-4">
                      {e.entity_type}
                      {e.entity_id && <div className="font-mono text-[11px] text-[var(--ink-600)]">{e.entity_id.slice(0, 8)}</div>}
                    </td>
                    <td>{e.organization_name ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {audit.data && audit.data.total_pages > 1 && (
            <div className="flex items-center gap-3 text-[13px]">
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <span className="tabular-nums">Page {page} of {audit.data.total_pages}</span>
              <Button size="sm" variant="outline" disabled={page >= audit.data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
