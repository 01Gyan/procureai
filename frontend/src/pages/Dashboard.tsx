import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { Inbox, Plus, ShieldCheck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Figure, FigureRow } from "@/components/ui/figure";
import EmptyState from "@/components/common/EmptyState";
import StatusPill from "@/components/ui/status-pill";
import { Td, Th } from "@/pages/Projects";
import {
  getDashboardSummary,
  listAnomalyFlags,
  listAuditEvents,
  listComplianceChecks,
  listSuppliers,
} from "@/lib/api";
import { usePerProject } from "@/lib/usePerProject";
import { formatDateTime, humanize, projectStatusToKind, shortId } from "@/lib/format";

const linkClass =
  "font-medium text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]";

/**
 * Buyer dashboard. Every figure and row is read from organisation-scoped
 * APIs: GET /projects, /suppliers, /dashboard/summary, /audit-events, and the
 * per-project SpecCheck and anomaly results. Nothing is estimated.
 */
export default function Dashboard() {
  const suppliersQuery = useQuery({
    queryKey: ["suppliers"],
    queryFn: ({ signal }) => listSuppliers(signal),
  });
  const summaryQuery = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: ({ signal }) => getDashboardSummary(signal),
  });
  const activityQuery = useQuery({
    queryKey: ["audit-events", "dashboard"],
    queryFn: ({ signal }) => listAuditEvents({ limit: 8 }, signal),
    retry: false,
  });
  const flags = usePerProject("project-anomaly-flags", listAnomalyFlags);
  const checks = usePerProject("project-compliance-checks", listComplianceChecks);

  const { projectsQuery } = flags;
  const projects = projectsQuery.data ?? [];
  const summary = summaryQuery.isError ? undefined : summaryQuery.data;
  const supplierCount = suppliersQuery.isError ? undefined : suppliersQuery.data?.length;
  const projectCount = projectsQuery.isError ? undefined : projectsQuery.data?.length;
  const activeCount = projectsQuery.isError
    ? undefined
    : projectsQuery.data?.filter((p) => p.status === "draft" || p.status === "in_review").length;

  const recent = [...projects]
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
    .slice(0, 6);

  // One row per project that has something for a human to look at.
  const attention = projects
    .map((project, i) => {
      const f = flags.rows[i]?.query.data?.flags;
      const c = checks.rows[i]?.query.data?.checks;
      return {
        project,
        loaded: f !== undefined && c !== undefined,
        openFlags: f?.filter((x) => x.status === "open").length ?? 0,
        failed: c?.filter((x) => x.effective_result === "non_compliant").length ?? 0,
        unverified: c?.filter((x) => x.effective_result === "unknown").length ?? 0,
        checked: (c?.length ?? 0) > 0,
      };
    })
    .filter((r) => r.loaded && r.openFlags + r.failed + r.unverified > 0);
  const attentionFailed = flags.failed.length + checks.failed.length > 0;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Dashboard"
        standfirst="What needs your attention across this organisation's procurement projects. Every number links back to its source; suppliers are never approved without your review."
        actions={
          <Link
            to="/projects#create"
            className="inline-flex items-center gap-1.5 rounded-[2px] bg-[var(--accent)] px-3 py-2 text-[13px] font-medium text-[var(--accent-contrast)] hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:ring-offset-2"
          >
            <Plus className="h-4 w-4" aria-hidden="true" /> New project
          </Link>
        }
      />

      <section aria-label="Key figures">
        <FigureRow cols={5}>
          <Figure label="Projects" value={projectCount} caption={activeCount !== undefined ? `${activeCount} in draft or review` : undefined} />
          <Figure label="Documents" value={summary?.documents} caption="Uploaded across all projects" />
          <Figure label="Suppliers" value={supplierCount} caption="Supplier records" />
          <Figure label="Open price flags" value={summary?.open_flags} caption="Awaiting a reviewer" />
          <Figure label="Compliance issues" value={checks.isLoading || checks.failed.length ? undefined : attention.reduce((n, r) => n + r.failed, 0)} caption="Non-compliant after review" />
        </FigureRow>
      </section>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="space-y-6">
          <Panel>
            <PanelHeader label="Needs attention" meta={flags.isLoading || checks.isLoading ? "Checking…" : `${attention.length} project${attention.length === 1 ? "" : "s"}`} />
            <PanelBody className="p-0">
              {attentionFailed && (
                <p role="alert" className="border-b border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
                  Some project results could not be loaded; this list may be incomplete.
                </p>
              )}
              {flags.isLoading || checks.isLoading ? (
                <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Reading SpecCheck and price-anomaly results…</p>
              ) : attention.length === 0 ? (
                <div className="px-5">
                  <EmptyState
                    icon={ShieldCheck}
                    title="Nothing needs attention"
                    description="No open price flags, failed compliance checks or unverified attributes in projects that have been checked. Projects that were never checked do not appear here."
                  />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-[13px]" data-testid="dashboard-attention">
                    <thead>
                      <tr className="border-b border-[var(--rule)] text-left">
                        <Th>Project</Th>
                        <Th className="text-right">Open price flags</Th>
                        <Th className="text-right">Non-compliant</Th>
                        <Th className="text-right">Unverified</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {attention.map((r) => (
                        <tr key={r.project.id} className="border-b border-[var(--rule)] last:border-b-0">
                          <Td><Link to={`/projects/${r.project.id}`} className={linkClass}>{r.project.name}</Link></Td>
                          <Td className="text-right font-mono tabular-nums">
                            {r.openFlags ? <Link to={`/projects/${r.project.id}#sec-anomaly`} className={linkClass}>{r.openFlags}</Link> : "0"}
                          </Td>
                          <Td className="text-right font-mono tabular-nums">
                            {r.failed ? <Link to={`/projects/${r.project.id}#sec-speccheck`} className={linkClass}>{r.failed}</Link> : "0"}
                          </Td>
                          <Td className="text-right font-mono tabular-nums">
                            {r.unverified ? <Link to={`/projects/${r.project.id}#sec-speccheck`} className={linkClass}>{r.unverified}</Link> : "0"}
                          </Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="border-t border-[var(--rule)] px-5 py-2.5 text-[12px] text-[var(--ink-400)]">
                Findings come from SpecCheck and price-anomaly runs. Unverified means the evidence was missing, which is never treated as compliant.
              </p>
            </PanelBody>
          </Panel>

          <Panel>
            <PanelHeader
              label="Recent projects"
              actions={<Link to="/projects" className="text-[12px] text-[var(--ink-600)] underline-offset-4 hover:underline">All projects</Link>}
            />
            <PanelBody className="p-0">
              {projectsQuery.isError ? (
                <div className="px-5">
                  <EmptyState icon={Inbox} title="Could not load projects" description="The projects service did not respond. Reload the page to try again." />
                </div>
              ) : projectsQuery.isLoading ? (
                <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading projects…</p>
              ) : recent.length === 0 ? (
                <div className="px-5">
                  <EmptyState
                    icon={Inbox}
                    title="No projects yet"
                    description="Create a project to anchor its BOQ, supplier quotations and decisions."
                  />
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-[var(--rule)] text-left">
                        <Th>Project</Th>
                        <Th className="w-[18%]">Status</Th>
                        <Th className="w-[28%] text-right">Last updated</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {recent.map((p) => (
                        <tr key={p.id} className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]">
                          <Td>
                            <Link to={`/projects/${p.id}`} className={linkClass}>{p.name}</Link>
                            <div className="mt-0.5 font-mono text-[11px] tabular-nums text-[var(--ink-400)]">{shortId(p.id)}</div>
                          </Td>
                          <Td><StatusPill kind={projectStatusToKind(p.status)}>{humanize(p.status)}</StatusPill></Td>
                          <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{formatDateTime(p.updated_at)}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </PanelBody>
          </Panel>
        </div>

        <div className="space-y-6">
          <Panel>
            <PanelHeader label="Human review queue" />
            <PanelBody>
              {summary && summary.open_flags > 0 ? (
                <div className="space-y-3">
                  <p className="text-[13px] leading-relaxed" data-testid="dashboard-review-queue">
                    <strong className="font-mono tabular-nums">{summary.open_flags}</strong> price-anomaly flag
                    {summary.open_flags === 1 ? "" : "s"} waiting for review.
                  </p>
                  <Link to="/exceptions" className="text-[13px] text-[var(--ink-900)] underline decoration-[var(--accent)] underline-offset-4">
                    Open risk & compliance
                  </Link>
                </div>
              ) : summary ? (
                <EmptyState
                  icon={ShieldCheck}
                  title="Nothing waiting for review"
                  description="No open price-anomaly flags in this organisation."
                />
              ) : (
                <p className="text-[13px] text-[var(--ink-600)]">
                  {summaryQuery.isError ? "Review queue unavailable." : "Loading…"}
                </p>
              )}
            </PanelBody>
          </Panel>

          <Panel>
            <PanelHeader
              label="Recent activity"
              actions={<Link to="/audit" className="text-[12px] text-[var(--ink-600)] underline-offset-4 hover:underline">Audit history</Link>}
            />
            <PanelBody className="p-0">
              {activityQuery.isError ? (
                <p className="px-5 py-4 text-[13px] text-[var(--ink-600)]">Activity is unavailable right now.</p>
              ) : activityQuery.isLoading ? (
                <p className="px-5 py-4 text-[13px] text-[var(--ink-600)]">Loading…</p>
              ) : (activityQuery.data ?? []).length === 0 ? (
                <p className="px-5 py-4 text-[13px] text-[var(--ink-600)]">No recorded activity yet.</p>
              ) : (
                <ul className="divide-y divide-[var(--rule)]" data-testid="dashboard-activity">
                  {activityQuery.data!.map((e) => (
                    <li key={e.id} className="px-5 py-2.5">
                      <p className="text-[13px] text-[var(--ink-900)]">{humanize(e.action)}</p>
                      <p className="font-mono text-[11px] tabular-nums text-[var(--ink-400)]">
                        {formatDateTime(e.occurred_at)}{e.actor_role ? ` · ${humanize(e.actor_role)}` : ""}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </PanelBody>
          </Panel>
        </div>
      </div>
    </div>
  );
}
