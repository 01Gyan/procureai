import { useState } from "react";
import { Link } from "react-router";
import { ShieldCheck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import StatusPill, { type StatusKind } from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import { Td, Th } from "@/pages/Projects";
import {
  listAnomalyFlags,
  listComplianceChecks,
  listQuoteItems,
  type AnomalyFlagRead,
  type ComplianceCheckRead,
} from "@/lib/api";
import { usePerProject } from "@/lib/usePerProject";
import { humanize } from "@/lib/format";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

type Kind = "non_compliant" | "unverified" | "price";

export interface ExceptionRow {
  id: string;
  kind: Kind;
  projectId: string;
  projectName: string;
  supplier: string | null;
  subject: string;
  explanation: string;
  severity: { kind: StatusKind; label: string };
  status: string;
  open: boolean;
  section: "speccheck" | "anomaly";
  next: string;
}

const KIND_LABEL: Record<Kind, string> = {
  non_compliant: "Non-compliant",
  unverified: "Unverified",
  price: "Price anomaly",
};

/** Severity is read from fields the backend already returns (result,
 *  mandatory, flag status). No new thresholds are introduced here. */
export function checkToException(c: ComplianceCheckRead): Omit<ExceptionRow, "projectId" | "projectName" | "supplier"> | null {
  const r = c.effective_result;
  if (r !== "non_compliant" && r !== "unknown") return null;
  const failed = r === "non_compliant";
  return {
    id: c.id,
    kind: failed ? "non_compliant" : "unverified",
    subject: `${c.attribute}: required ${c.required_value}, quoted ${c.quoted_value ?? "—"}`,
    explanation: c.reason,
    severity: failed
      ? c.mandatory ? { kind: "risk", label: "Mandatory" } : { kind: "review", label: "Optional" }
      : { kind: "unknown", label: "Missing evidence" },
    status: c.override_result ? `Overridden by ${c.reviewed_by ?? "reviewer"}` : c.reviewed_by ? "Reviewed" : "Open",
    open: !c.reviewed_by,
    section: "speccheck",
    next: failed
      ? "Confirm against the datasheet, then accept the deviation with a reason or ask the supplier to correct it."
      : "Ask the supplier for the missing value or find it in their datasheet; it is not counted as compliant.",
  };
}

export function flagToException(f: AnomalyFlagRead): Omit<ExceptionRow, "projectId" | "projectName" | "supplier"> {
  const open = f.status === "open";
  return {
    id: f.id,
    kind: "price",
    subject: f.unit_price
      ? `Unit price ${f.unit_price}${f.currency ? ` ${f.currency}` : ""}${f.peer_median_price ? ` vs peer median ${f.peer_median_price}` : ""}`
      : "Unit price",
    explanation: f.reason,
    severity: f.provisional ? { kind: "unknown", label: "Provisional" } : { kind: "review", label: "Flagged" },
    status: open ? "Open" : humanize(f.status),
    open,
    section: "anomaly",
    next: "Compare the price with the other quotations for this line and record whether it is acceptable.",
  };
}

/**
 * Risk & compliance: every unresolved SpecCheck failure, unverified
 * attribute and price-anomaly flag across the organisation's projects,
 * each linked to the project section that holds its evidence and actions.
 */
export default function Exceptions() {
  const checks = usePerProject("project-compliance-checks", listComplianceChecks);
  const flags = usePerProject("project-anomaly-flags", listAnomalyFlags);
  const quotes = usePerProject("project-quote-items", listQuoteItems);
  const [kind, setKind] = useState<Kind | "">("");
  const [projectFilter, setProjectFilter] = useState("");
  const [includeResolved, setIncludeResolved] = useState(false);

  const projects = checks.projectsQuery.data ?? [];
  const rows: ExceptionRow[] = projects.flatMap((project, i) => {
    const supplierOf = new Map((quotes.rows[i]?.query.data ?? []).map((q) => [q.id, q.supplier_name]));
    const base = { projectId: project.id, projectName: project.name };
    const fromChecks = (checks.rows[i]?.query.data?.checks ?? []).flatMap((c) => {
      const e = checkToException(c);
      return e ? [{ ...e, ...base, supplier: supplierOf.get(c.quote_item_id) ?? null }] : [];
    });
    const fromFlags = (flags.rows[i]?.query.data?.flags ?? []).map((f) => ({
      ...flagToException(f), ...base, supplier: supplierOf.get(f.quote_item_id) ?? null,
    }));
    return [...fromChecks, ...fromFlags];
  });
  const shown = rows
    .filter((r) => includeResolved || r.open)
    .filter((r) => !kind || r.kind === kind)
    .filter((r) => !projectFilter || r.projectId === projectFilter);
  const loading = checks.isLoading || flags.isLoading || quotes.isLoading;
  const failed = [...new Set([...checks.failed, ...flags.failed].map((p) => p.name))];
  const openCount = (k: Kind) => rows.filter((r) => r.open && r.kind === k).length;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Risk & compliance"
        standfirst="Every compliance failure, missing specification and price anomaly that still needs a human decision, across all projects. Open a row's project to see the evidence and record the decision."
        meta={loading ? "LOADING…" : `${rows.filter((r) => r.open).length} OPEN`}
      />

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by exception type">
        {(["", "non_compliant", "unverified", "price"] as const).map((k) => (
          <button
            key={k || "all"}
            type="button"
            aria-pressed={kind === k}
            onClick={() => setKind(k)}
            data-testid={`exceptions-filter-${k || "all"}`}
            className={
              "rounded-[2px] border px-2.5 py-1 text-[12px] " +
              (kind === k
                ? "border-[var(--ink-900)] bg-[var(--ink-900)] text-[var(--surface-panel)]"
                : "border-[var(--rule)] text-[var(--ink-600)] hover:bg-[var(--surface-sunk)]")
            }
          >
            {k ? KIND_LABEL[k] : "All open"}{" "}
            <span className="font-mono tabular-nums">{k ? openCount(k) : rows.filter((r) => r.open).length}</span>
          </button>
        ))}
      </div>

      <Panel>
        <PanelHeader label="EXCEPTIONS" meta={`${shown.length} shown`} />
        <PanelBody className="p-0">
          <div className="flex flex-wrap items-end gap-4 border-b border-[var(--rule)] px-5 py-3">
            <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">
              Project
              <select value={projectFilter} onChange={(e) => setProjectFilter(e.target.value)} className={fieldClass}>
                <option value="">All projects</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2 pb-2 text-[13px] text-[var(--ink-600)]">
              <input type="checkbox" checked={includeResolved} onChange={(e) => setIncludeResolved(e.target.checked)}
                className="h-4 w-4 accent-[var(--ink-900)]" data-testid="exceptions-include-resolved" />
              Include reviewed items
            </label>
          </div>
          {failed.length > 0 && (
            <p role="alert" className="border-b border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
              Results for {failed.join(", ")} could not be loaded; this list may be incomplete.
            </p>
          )}
          {checks.projectsQuery.isError ? (
            <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load projects.</p>
          ) : loading ? (
            <p className="px-5 py-8 text-[13px] text-[var(--ink-600)]">Reading SpecCheck and price-anomaly results…</p>
          ) : shown.length === 0 ? (
            <div className="px-5">
              <EmptyState
                icon={ShieldCheck}
                title={rows.length === 0 ? "No checks have produced exceptions" : "Nothing matches these filters"}
                description={rows.length === 0
                  ? "Run SpecCheck and the price-anomaly scan inside a project. Projects that were never checked have no exceptions to show, which does not mean they comply."
                  : "Change the type or project filter, or include reviewed items."}
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] border-collapse text-[13px]" data-testid="exceptions-table">
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left">
                    <Th className="w-[13%]">TYPE</Th>
                    <Th>FINDING</Th>
                    <Th className="w-[16%]">PROJECT / SUPPLIER</Th>
                    <Th className="w-[12%]">STATUS</Th>
                    <Th className="w-[24%]">NEXT STEP</Th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r) => (
                    <tr key={r.id} className="border-b border-[var(--rule)] align-top last:border-b-0">
                      <Td>
                        <div className="text-[var(--ink-900)]">{KIND_LABEL[r.kind]}</div>
                        <div className="mt-1"><StatusPill kind={r.severity.kind}>{r.severity.label}</StatusPill></div>
                      </Td>
                      <Td>
                        <div className="font-mono text-[12px] tabular-nums text-[var(--ink-900)]">{r.subject}</div>
                        <div className="mt-1 text-[12px] leading-relaxed text-[var(--ink-600)]">{r.explanation}</div>
                      </Td>
                      <Td>
                        <Link to={`/projects/${r.projectId}#sec-${r.section}`} className="text-[var(--ink-900)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--ink-900)]">
                          {r.projectName}
                        </Link>
                        <div className="mt-0.5 text-[12px] text-[var(--ink-400)]">{r.supplier ?? "Supplier not linked"}</div>
                      </Td>
                      <Td className="text-[12px] text-[var(--ink-600)]">{r.status}</Td>
                      <Td className="text-[12px] leading-relaxed text-[var(--ink-600)]">{r.next}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
