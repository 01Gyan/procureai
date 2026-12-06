import { useState } from "react";
import { Link } from "react-router";
import { Receipt } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import { Td, Th } from "@/pages/Projects";
import { listProjectDocuments, listQuoteItems, type QuoteItemRead } from "@/lib/api";
import { usePerProject } from "@/lib/usePerProject";
import { formatDateTime } from "@/lib/format";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

export interface QuotationRow {
  documentId: string;
  projectId: string;
  projectName: string;
  filename: string | null;
  uploadedAt: string | null;
  supplier: string | null;
  lines: number;
  /** Sum of quoted line totals; null unless every line is priced in one currency. */
  total: { amount: number; currency: string } | null;
  pricedLines: number;
  leadWeeks: { min: number; max: number } | null;
  warnings: number;
}

/** Group a project's quote lines by their source quotation document. Totals
 *  are the supplier's own line totals added up — never estimated or filled. */
export function summariseQuotations(items: QuoteItemRead[]): Map<string, Omit<QuotationRow, "projectName" | "filename" | "uploadedAt">> {
  const byDoc = new Map<string, QuoteItemRead[]>();
  for (const it of items) byDoc.set(it.source_document_id, [...(byDoc.get(it.source_document_id) ?? []), it]);
  const out = new Map<string, Omit<QuotationRow, "projectName" | "filename" | "uploadedAt">>();
  for (const [documentId, lines] of byDoc) {
    const priced = lines.filter((l) => l.line_total !== null && l.line_total !== "" && Number.isFinite(Number(l.line_total)));
    const currencies = new Set(lines.map((l) => l.currency ?? ""));
    const cents = priced.reduce((n, l) => n + Math.round(Number(l.line_total) * 100), 0);
    const leads = lines.map((l) => l.lead_time_weeks).filter((w): w is number => w !== null);
    out.set(documentId, {
      documentId,
      projectId: lines[0].project_id,
      supplier: lines.find((l) => l.supplier_name)?.supplier_name ?? null,
      lines: lines.length,
      pricedLines: priced.length,
      total: priced.length === lines.length && currencies.size === 1 && !currencies.has("")
        ? { amount: cents / 100, currency: [...currencies][0] }
        : null,
      leadWeeks: leads.length ? { min: Math.min(...leads), max: Math.max(...leads) } : null,
      warnings: lines.reduce((n, l) => n + (l.warnings?.length ?? 0), 0),
    });
  }
  return out;
}

function money({ amount, currency }: { amount: number; currency: string }) {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency }).format(amount);
  } catch {
    return `${amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${currency}`;
  }
}

/**
 * Quotation register: every supplier quotation across the organisation's
 * projects, built from parsed quote lines (GET /projects/{id}/quote-items)
 * and the quotation documents themselves. No ranking: comparison lives in
 * each project's BidLevel section.
 */
export default function Quotations() {
  const quotes = usePerProject("project-quote-items", listQuoteItems);
  const docs = usePerProject("project-documents", listProjectDocuments);
  const [q, setQ] = useState("");
  const [projectFilter, setProjectFilter] = useState("");

  const projects = quotes.projectsQuery.data ?? [];
  const rows: QuotationRow[] = projects.flatMap((project, i) => {
    const summary = summariseQuotations(quotes.rows[i]?.query.data ?? []);
    const quotationDocs = (docs.rows[i]?.query.data ?? []).filter((d) => d.type === "quotation");
    const docIds = new Set([...summary.keys(), ...quotationDocs.map((d) => d.id)]);
    return [...docIds].map((documentId) => {
      const doc = quotationDocs.find((d) => d.id === documentId);
      const s = summary.get(documentId);
      return {
        documentId, projectId: project.id, projectName: project.name,
        filename: doc?.filename ?? null, uploadedAt: doc?.created_at ?? null,
        supplier: s?.supplier ?? null, lines: s?.lines ?? 0, pricedLines: s?.pricedLines ?? 0,
        total: s?.total ?? null, leadWeeks: s?.leadWeeks ?? null, warnings: s?.warnings ?? 0,
      };
    });
  });
  const needle = q.trim().toLowerCase();
  const shown = rows
    .filter((r) => !projectFilter || r.projectId === projectFilter)
    .filter((r) => !needle || [r.supplier, r.filename, r.projectName].some((v) => v?.toLowerCase().includes(needle)))
    .sort((a, b) => (b.uploadedAt ?? "").localeCompare(a.uploadedAt ?? ""));
  const loading = quotes.isLoading || docs.isLoading;
  const failed = [...new Set([...quotes.failed, ...docs.failed].map((p) => p.name))];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Quotations"
        standfirst="Every supplier quotation received across your projects. Totals are the supplier's own line totals added up, shown only when every line is priced in one currency. Compare quotations line by line inside each project."
        meta={loading ? "LOADING…" : `${rows.length} QUOTATION${rows.length === 1 ? "" : "S"}`}
      />
      <Panel>
        <PanelHeader label="QUOTATION REGISTER" meta={`${shown.length} shown`} />
        <PanelBody className="p-0">
          <div className="flex flex-wrap items-end gap-3 border-b border-[var(--rule)] px-5 py-3">
            <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-[12px] text-[var(--ink-600)]">
              Search
              <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Supplier, file or project"
                className={fieldClass} data-testid="quotations-search" />
            </label>
            <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">
              Project
              <select value={projectFilter} onChange={(e) => setProjectFilter(e.target.value)} className={fieldClass}>
                <option value="">All projects</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
          </div>
          {failed.length > 0 && (
            <p role="alert" className="border-b border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
              Quotations for {failed.join(", ")} could not be loaded.
            </p>
          )}
          {quotes.projectsQuery.isError ? (
            <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load projects.</p>
          ) : loading ? (
            <p className="px-5 py-8 text-[13px] text-[var(--ink-600)]">Loading quotations…</p>
          ) : shown.length === 0 ? (
            <div className="px-5">
              <EmptyState
                icon={Receipt}
                title={rows.length === 0 ? "No quotations yet" : "No quotation matches these filters"}
                description={rows.length === 0
                  ? "Upload a supplier quotation to a project and parse it; it will appear here with its lines and total."
                  : "Change the search or project filter."}
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] border-collapse text-[13px]" data-testid="quotations-table">
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left">
                    <Th>SUPPLIER / FILE</Th>
                    <Th>PROJECT</Th>
                    <Th className="text-right">LINES</Th>
                    <Th className="text-right">QUOTED TOTAL</Th>
                    <Th className="text-right">LEAD TIME</Th>
                    <Th>STATUS</Th>
                    <Th className="text-right">RECEIVED</Th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r) => (
                    <tr key={r.documentId} className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]">
                      <Td>
                        <div className="font-medium text-[var(--ink-900)]">
                          {r.supplier ?? <span className="text-[var(--ink-400)]">Supplier not linked</span>}
                        </div>
                        <div className="mt-0.5 text-[12px] text-[var(--ink-400)]">{r.filename ?? "—"}</div>
                      </Td>
                      <Td>
                        <Link to={`/projects/${r.projectId}#sec-bidlevel`} className="text-[var(--ink-900)] underline-offset-4 hover:underline">
                          {r.projectName}
                        </Link>
                      </Td>
                      <Td className="text-right font-mono tabular-nums">{r.lines || "—"}</Td>
                      <Td className="text-right font-mono tabular-nums">
                        {r.total ? money(r.total) : r.lines ? (
                          <span className="text-[12px] text-[var(--ink-400)]">{r.pricedLines} of {r.lines} priced</span>
                        ) : "—"}
                      </Td>
                      <Td className="text-right font-mono tabular-nums">
                        {r.leadWeeks ? (r.leadWeeks.min === r.leadWeeks.max ? `${r.leadWeeks.min} wk` : `${r.leadWeeks.min}–${r.leadWeeks.max} wk`) : "—"}
                      </Td>
                      <Td>
                        {r.lines === 0 ? <StatusPill kind="unknown">Not parsed</StatusPill>
                          : r.warnings > 0 ? <StatusPill kind="review">{r.warnings} warning{r.warnings === 1 ? "" : "s"}</StatusPill>
                          : <StatusPill kind="neutral">Parsed</StatusPill>}
                      </Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                        {r.uploadedAt ? formatDateTime(r.uploadedAt) : "—"}
                      </Td>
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
