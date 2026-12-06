import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { InlineError } from "@/pages/Projects";
import { listAdminProjects, listOrganizations, type ProjectStatusValue } from "@/lib/api";

const inputClass =
  "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

const STATUSES: ProjectStatusValue[] = ["draft", "in_review", "approved", "archived"];
const label = (s: string) => s.replaceAll("_", " ");

/** Super Admin: every project across Buyer organisations (read-only).
 *  Route and API are both Super Admin only. */
export default function AdminProjects() {
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");
  const [orgId, setOrgId] = useState("");
  const [status, setStatus] = useState<ProjectStatusValue | "">("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => { setDebouncedQ(q.trim()); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const orgs = useQuery({
    queryKey: ["admin-orgs-buyer"],
    queryFn: ({ signal }) => listOrganizations({ kind: "buyer", page_size: 100 }, signal),
    staleTime: 60_000,
  });
  const params = { q: debouncedQ, organization_id: orgId, status, page, page_size: 25 };
  const list = useQuery({ queryKey: ["admin-projects", params], queryFn: ({ signal }) => listAdminProjects(params, signal) });
  const byStatus = list.data?.by_status ?? {};
  const allCount = Object.values(byStatus).reduce((a, b) => a + b, 0);

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8" data-testid="admin-projects-root">
      <PageHeader
        kicker="PLATFORM ADMIN · SUPER ADMIN"
        title="Projects"
        standfirst="Every procurement project across Buyer organisations. Read-only: changes stay with each buyer."
      />
      <Panel>
        <PanelHeader label="STATUS" />
        <PanelBody>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by status" data-testid="admin-projects-status">
            {(["", ...STATUSES] as (ProjectStatusValue | "")[]).map((s) => {
              const n = s ? byStatus[s] ?? 0 : allCount;
              const active = status === s;
              return (
                <button
                  key={s || "all"}
                  type="button"
                  aria-pressed={active}
                  onClick={() => { setStatus(s); setPage(1); }}
                  className={`rounded-[2px] border px-3 py-1.5 text-[13px] capitalize ${active
                    ? "border-[var(--ink-900)] bg-[var(--ink-900)] text-[var(--surface-paper)]"
                    : "border-[var(--rule)] text-[var(--ink-900)] hover:bg-[var(--surface-sunk)]"}`}
                >
                  {s ? label(s) : "All"} <span className="tabular-nums opacity-70">{list.data ? n : "–"}</span>
                </button>
              );
            })}
          </div>
        </PanelBody>
      </Panel>
      <Panel>
        <PanelHeader label={list.data ? `PROJECTS · ${list.data.total}` : "PROJECTS"} />
        <PanelBody className="space-y-3">
          <div className="flex flex-wrap gap-3">
            <input type="search" className={inputClass + " min-w-64"} placeholder="Search project or organisation"
              aria-label="Search projects" value={q} onChange={(e) => setQ(e.target.value)} data-testid="admin-projects-q" />
            <select className={inputClass} aria-label="Buyer organisation" value={orgId}
              onChange={(e) => { setOrgId(e.target.value); setPage(1); }} data-testid="admin-projects-org">
              <option value="">All buyer organisations</option>
              {orgs.data?.items.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </div>
          {list.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
            : list.isError || !list.data ? <InlineError>Could not load projects.</InlineError>
            : list.data.items.length === 0 ? (
              <p className="text-[13px] text-[var(--ink-600)]" data-testid="admin-projects-empty">No projects match these filters.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]" data-testid="admin-projects-table">
                  <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
                    <tr>
                      <th className="py-1.5 pr-4">Project</th><th className="pr-4">Buyer organisation</th>
                      <th className="pr-4">Owner</th><th className="pr-4">Status</th>
                      <th className="pr-4 text-right">BOQ lines</th><th className="pr-4 text-right">Docs</th>
                      <th className="pr-4">Created</th><th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.data.items.map((p) => (
                      <tr key={p.id} className="border-t border-[var(--rule)] align-top">
                        <td className="py-1.5 pr-4">
                          <Link to={`/admin/projects/${p.id}`} className="font-medium underline-offset-2 hover:underline"
                            data-testid={`admin-project-link-${p.id}`}>{p.name}</Link>
                          <div className="font-mono text-[11px] text-[var(--ink-600)]">{p.id.slice(0, 8)}</div>
                        </td>
                        <td className="pr-4">{p.organization_name}</td>
                        <td className="pr-4">{p.owner_email ?? <span className="text-[var(--ink-600)]">Not recorded</span>}</td>
                        <td className="pr-4 capitalize">{label(p.status)}</td>
                        <td className="pr-4 text-right tabular-nums">{p.boq_items}</td>
                        <td className="pr-4 text-right tabular-nums">{p.documents}</td>
                        <td className="pr-4 tabular-nums">{new Date(p.created_at).toLocaleDateString()}</td>
                        <td className="tabular-nums">{new Date(p.updated_at).toLocaleDateString()}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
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
    </div>
  );
}
