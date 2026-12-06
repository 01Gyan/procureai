import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { ApiError, getAdminProject } from "@/lib/api";

const label = (s: string) => s.replaceAll("_", " ");
const muted = "text-[13px] text-[var(--ink-600)]";
const th = "font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]";
const fmt = (d: string | null) => (d ? new Date(d).toLocaleString() : "—");

function Section({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <Panel>
      <PanelHeader label={title} />
      <PanelBody data-testid={testId}>{children}</PanelBody>
    </Panel>
  );
}

function Counts({ data, empty }: { data: Record<string, number>; empty: string }) {
  const keys = Object.keys(data);
  if (keys.length === 0) return <p className={muted}>{empty}</p>;
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-1 text-[13px]">
      {keys.map((k) => <span key={k} className="capitalize">{label(k)} <strong className="tabular-nums">{data[k]}</strong></span>)}
    </div>
  );
}

/** Super Admin read-only project inspection. Shows what exists and its review
 *  state; supplier prices and document contents are not exposed here. */
export default function AdminProjectDetail() {
  const { projectId = "" } = useParams();
  const q = useQuery({ queryKey: ["admin-project", projectId], queryFn: ({ signal }) => getAdminProject(projectId, signal),
    retry: false });

  const back = <Button asChild size="sm" variant="outline"><Link to="/admin/projects">All projects</Link></Button>;
  if (q.isLoading) return <p className="p-6 text-[13px] text-[var(--ink-600)]">Loading project…</p>;
  if (q.isError || !q.data) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    return (
      <div className="mx-auto max-w-3xl space-y-3 p-6">
        <p role="alert" className="text-[13px] text-[var(--flag-risk)]" data-testid="admin-project-error">
          {notFound ? "Project not found." : "Could not load this project."}
        </p>
        {back}
      </div>
    );
  }
  const p = q.data;

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8" data-testid="admin-project-root">
      <PageHeader kicker={`PROJECT · ${p.organization_name.toUpperCase()}`} title={p.name}
        standfirst={p.description ?? undefined} actions={back} />

      <Section title="SUMMARY">
        <dl className="grid grid-cols-1 gap-x-8 gap-y-2 text-[13px] sm:grid-cols-[10rem_1fr]">
          <dt className="text-[var(--ink-600)]">Project ID</dt><dd className="font-mono text-[12px]">{p.id}</dd>
          <dt className="text-[var(--ink-600)]">Buyer organisation</dt><dd>{p.organization_name}</dd>
          <dt className="text-[var(--ink-600)]">Owner</dt><dd>{p.owner_email ?? "Not recorded (created before audit logging)"}</dd>
          <dt className="text-[var(--ink-600)]">Status</dt><dd className="capitalize">{label(p.status)}</dd>
          <dt className="text-[var(--ink-600)]">Created / updated</dt><dd>{fmt(p.created_at)} · {fmt(p.updated_at)}</dd>
        </dl>
        <div className="mt-4"><Counts data={p.counts} empty="" /></div>
      </Section>

      <Section title={`BILL OF QUANTITIES · ${p.counts.boq_items ?? 0}`} testId="admin-project-boq">
        {p.boq.length === 0 ? <p className={muted}>No BOQ lines.</p> : (
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-left text-[13px]">
              <thead className={th}><tr><th className="py-1.5 pr-3">#</th><th className="pr-3">Code</th><th className="pr-3">Description</th><th className="text-right">Qty</th></tr></thead>
              <tbody>
                {p.boq.map((b) => (
                  <tr key={b.line_no} className="border-t border-[var(--rule)]">
                    <td className="py-1 pr-3 tabular-nums">{b.line_no}</td>
                    <td className="pr-3 font-mono text-[12px]">{b.item_code ?? "—"}</td>
                    <td className="pr-3">{b.description ?? "—"}</td>
                    <td className="text-right tabular-nums">{b.quantity ?? "—"} {b.unit ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {p.boq_truncated && <p className={muted + " mt-2"}>Showing the first {p.boq.length} lines.</p>}
      </Section>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="DOCUMENTS" testId="admin-project-docs">
          {p.documents.length === 0 ? <p className={muted}>No documents.</p> : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]">
              {p.documents.map((d) => (
                <li key={d.id} className="flex justify-between gap-3 py-1.5">
                  <span className="truncate">{d.filename}</span>
                  <span className="shrink-0 text-[var(--ink-600)]">{label(d.type)} · {label(d.parse_status)}
                    {d.uploader_organization_name ? ` · ${d.uploader_organization_name}` : ""}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-[12px] text-[var(--ink-600)]">File contents stay with the buyer; only metadata is shown.</p>
        </Section>
        <Section title="QUOTATIONS" testId="admin-project-quotes">
          {p.quotations.length === 0 ? <p className={muted}>No quotation lines.</p> : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]">
              {p.quotations.map((qq, i) => (
                <li key={i} className="py-1.5">
                  <div className="flex justify-between"><span>{qq.supplier_name ?? "Supplier not linked"}</span>
                    <span className="tabular-nums text-[var(--ink-600)]">{qq.lines} lines</span></div>
                  {qq.documents.length > 0 && <div className="text-[12px] text-[var(--ink-600)]">{qq.documents.join(", ")}</div>}
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-[12px] text-[var(--ink-600)]">Supplier prices are not shown in the platform view.</p>
        </Section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="COMPLIANCE (SPECCHECK)" testId="admin-project-compliance">
          <Counts data={p.compliance_by_result} empty="No compliance checks run." />
          {p.compliance_overrides.length > 0 && (
            <table className="mt-3 w-full text-left text-[13px]">
              <thead className={th}><tr><th className="py-1.5 pr-3">Attribute</th><th className="pr-3">Change</th><th className="pr-3">Reason</th><th>By</th></tr></thead>
              <tbody>
                {p.compliance_overrides.map((o, i) => (
                  <tr key={i} className="border-t border-[var(--rule)] align-top">
                    <td className="py-1 pr-3">{o.attribute}</td>
                    <td className="pr-3">{label(o.result)} → {label(o.override_result ?? "")}</td>
                    <td className="pr-3">{o.override_reason ?? "—"}</td>
                    <td>{o.reviewed_by ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
        <Section title="PRICE ANOMALY FLAGS" testId="admin-project-flags">
          <Counts data={p.anomaly_by_status} empty="No anomaly flags." />
          {p.anomaly_flags.length > 0 && (
            <ul className="mt-3 divide-y divide-[var(--rule)] text-[13px]">
              {p.anomaly_flags.map((f, i) => (
                <li key={i} className="py-1.5">
                  <span className="capitalize">{label(f.status)}</span> · {f.method}
                  {f.score !== null && <span className="tabular-nums"> · score {f.score.toFixed(2)}</span>}
                  {f.reason && <div className="text-[12px] text-[var(--ink-600)]">{f.reason}</div>}
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="REVIEW DECISIONS" testId="admin-project-reviews">
          {p.reviews.length === 0 ? <p className={muted}>No supplier decisions recorded.</p> : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]">
              {p.reviews.map((r, i) => (
                <li key={i} className="py-1.5">
                  <div className="flex justify-between"><span>{r.supplier_name ?? "—"}</span>
                    <span className="capitalize">{label(r.decision)}</span></div>
                  <div className="text-[12px] text-[var(--ink-600)]">{r.reviewer ?? "—"} · {fmt(r.created_at)}{r.notes ? ` · ${r.notes}` : ""}</div>
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="SPECIALIST RESULTS" testId="admin-project-runs">
          {!p.specialist_runs.available ? <p className={muted}>{p.specialist_runs.reason}</p>
            : (p.specialist_runs.runs ?? []).length === 0 ? <p className={muted}>No specialist runs recorded.</p>
            : (
              <ul className="divide-y divide-[var(--rule)] text-[13px]">
                {p.specialist_runs.runs!.map((r, i) => (
                  <li key={i} className="flex justify-between py-1.5">
                    <span>{label(r.agent)}</span>
                    <span className="text-[var(--ink-600)]">{r.status}{r.confidence !== null ? ` · ${r.confidence.toFixed(2)}` : ""}
                      {r.human_review_required ? " · review" : ""}</span>
                  </li>
                ))}
              </ul>
            )}
        </Section>
      </div>

      <Section title="AUDIT HISTORY" testId="admin-project-audit">
        {p.audit.length === 0 ? <p className={muted}>No audit events recorded for this project.</p> : (
          <table className="w-full text-left text-[13px]">
            <thead className={th}><tr><th className="py-1.5 pr-3">When</th><th className="pr-3">Action</th><th className="pr-3">Record</th><th>Actor</th></tr></thead>
            <tbody>
              {p.audit.map((e, i) => (
                <tr key={i} className="border-t border-[var(--rule)]">
                  <td className="py-1 pr-3 tabular-nums">{fmt(e.occurred_at)}</td>
                  <td className="pr-3 font-mono text-[12px]">{e.action}</td>
                  <td className="pr-3">{label(e.entity_type)}</td>
                  <td>{e.actor_email ?? "system"}{e.actor_role ? ` (${label(e.actor_role)})` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}
