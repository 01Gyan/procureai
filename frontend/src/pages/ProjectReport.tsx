import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { ArrowLeft, Printer } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Figure, FigureRow } from "@/components/ui/figure";
import StatusPill, { type StatusKind } from "@/components/ui/status-pill";
import { Button } from "@/components/ui/button";
import { Td, Th } from "@/pages/Projects";
import {
  getProjectReport,
  type ProcurementReport,
  type SupplierScore,
  type ScoreComponent,
  type BidLevelCell,
} from "@/lib/api";
import { formatDateTime, humanize, shortId } from "@/lib/format";

function eligibilityKind(status: string): StatusKind {
  return status === "eligible" ? "ok" : status === "pending" ? "review" : "risk";
}
function complianceKind(result: string): StatusKind {
  return result === "compliant" ? "ok" : result === "non_compliant" ? "risk" : "unknown";
}
function component(c: ScoreComponent): string {
  return c.value != null ? c.value : `— (${humanize(c.uncomputable_reason ?? "uncomputable")})`;
}
function cellTotal(c: BidLevelCell): string {
  const v = c.cost_basis === "landed" ? c.line_landed_total : c.line_quoted_subtotal;
  if (v == null) return "—";
  return `${v}${c.currency ? ` ${c.currency}` : ""}`;
}

/** §13 Procurement Report — a printable, self-contained view composed entirely
 *  from the server's /report payload. It recomputes nothing: every total,
 *  score and ranking is the value the evaluation services already persisted,
 *  so the page reconciles with the workspace by construction. */
export default function ProjectReport() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["project-report", id], queryFn: ({ signal }) => getProjectReport(id, signal), retry: false });

  if (q.isLoading) return <Centered>Loading the procurement report…</Centered>;
  if (q.isError || !q.data) return <Centered alert>Could not generate the report. The project may not exist in your organisation, or the evaluation data could not be read.</Centered>;

  const r = q.data;
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-6 md:px-8">
      <div className="mb-6 flex items-center justify-between gap-3 print:hidden">
        <Link to={`/projects/${id}`} className="inline-flex items-center gap-1.5 text-[13px] text-[var(--ink-600)] underline-offset-4 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to project
        </Link>
        <Button size="sm" onClick={() => window.print()}><Printer className="mr-1.5 h-4 w-4" aria-hidden="true" />Print / Save as PDF</Button>
      </div>

      <PageHeader
        title="Procurement evaluation report"
        standfirst={r.meta.disclaimer}
        meta={`${r.meta.project_name} · ${humanize(r.overview.status)} · GENERATED ${formatDateTime(r.meta.generated_at)} · VERSION ${r.meta.source_version}`}
      />

      <div className="space-y-6">
        {/* §1 Overview */}
        <section aria-label="Overview">
          <FigureRow cols={4}>
            <Figure label="BOQ lines" value={r.overview.boq_item_count} caption="Buyer requirements" />
            <Figure label="Suppliers" value={r.overview.supplier_count} caption="Participating" />
            <Figure label="Compliance checks" value={r.overview.compliance_check_count} caption="SpecCheck rows" />
            <Figure label="Open anomalies" value={r.overview.open_anomaly_count} caption="Price flags unresolved" />
          </FigureRow>
        </section>

        {/* §14 Final summary (executive) */}
        <Panel>
          <PanelHeader label="FINAL EVALUATION SUMMARY" />
          <PanelBody className="space-y-3 text-[13px]">
            <dl className="grid grid-cols-[max-content_1fr] gap-x-8 gap-y-1.5">
              <dt className="text-[var(--ink-400)]">Cost basis</dt><dd className="text-[var(--ink-900)]">{humanize(r.final_summary.cost_basis)}</dd>
              <dt className="text-[var(--ink-400)]">Suppliers</dt><dd className="text-[var(--ink-900)]">{r.final_summary.suppliers_total} total · {r.final_summary.suppliers_eligible} eligible · {r.final_summary.suppliers_scoreable} scoreable · {r.final_summary.suppliers_ranked} ranked</dd>
              <dt className="text-[var(--ink-400)]">Highest decision-support rank</dt><dd className="text-[var(--ink-900)]">{r.final_summary.top_ranked_supplier_name ?? "— (no supplier is scoreable)"}</dd>
              <dt className="text-[var(--ink-400)]">Human approvals recorded</dt><dd className="font-mono tabular-nums text-[var(--ink-900)]">{r.final_summary.human_approvals_recorded}</dd>
            </dl>
            <p className="border-l-2 border-[var(--rule)] pl-3 text-[var(--ink-600)]">{r.final_summary.note}</p>
          </PanelBody>
        </Panel>

        {/* §9 Ranking + §11 methodology */}
        <Panel>
          <PanelHeader label="SUPPLIER RANKING" meta="DecisionTrace" />
          <PanelBody className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-[13px]">
                <thead><tr className="border-b border-[var(--rule)] text-left">
                  <Th className="w-[8%]">Rank</Th><Th>Supplier</Th><Th className="w-[14%]">Eligibility</Th><Th className="w-[16%] text-right">Weighted score</Th><Th className="w-[24%]">Note</Th>
                </tr></thead>
                <tbody>
                  {r.ranking.map((row) => (
                    <tr key={row.supplier_id} className="border-b border-[var(--rule)] last:border-b-0">
                      <Td className="font-mono tabular-nums">{row.rank ?? "—"}</Td>
                      <Td className="text-[var(--ink-900)]">{row.supplier_name}</Td>
                      <Td><StatusPill kind={eligibilityKind(row.eligibility_status)}>{humanize(row.eligibility_status)}</StatusPill></Td>
                      <Td className="text-right font-mono tabular-nums">{row.weighted_score ?? "—"}</Td>
                      <Td className="text-[var(--ink-600)]">{row.not_ranked_reason ? humanize(row.not_ranked_reason) : ""}</Td>
                    </tr>
                  ))}
                  {r.ranking.length === 0 && <tr><Td className="text-[var(--ink-600)]">No suppliers have been evaluated yet.</Td></tr>}
                </tbody>
              </table>
            </div>
            <p className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--ink-600)]">
              Weights: {Object.entries(r.scores.weights).map(([k, v]) => `${humanize(k)} ${v}`).join(" · ")}. Mandatory eligibility is applied before any weighted score; an ineligible or pending supplier is never ranked.
            </p>
          </PanelBody>
        </Panel>

        {/* §9 per-supplier components */}
        <Panel>
          <PanelHeader label="EVALUATION COMPONENTS" />
          <PanelBody className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-[13px]">
                <thead><tr className="border-b border-[var(--rule)] text-left">
                  <Th>Supplier</Th><Th className="text-right">Cost</Th><Th className="text-right">Compliance</Th><Th className="text-right">Delivery</Th><Th className="text-right">Warranty</Th><Th className="text-right">Risk</Th>
                </tr></thead>
                <tbody>
                  {r.scores.suppliers.map((s: SupplierScore) => (
                    <tr key={s.supplier_id} className="border-b border-[var(--rule)] last:border-b-0">
                      <Td className="text-[var(--ink-900)]">{s.supplier_name}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums">{component(s.cost)}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums">{component(s.compliance)}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums">{component(s.delivery)}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums">{component(s.warranty)}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums">{component(s.risk)}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </PanelBody>
        </Panel>

        {/* §5 Commercial comparison (BidLevel) */}
        <Panel>
          <PanelHeader label="COMMERCIAL COMPARISON" meta="BidLevel" />
          <PanelBody className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-[12px]">
                <thead><tr className="border-b border-[var(--rule)] text-left">
                  <Th className="w-[28%]">BOQ line</Th>
                  {r.bidlevel.suppliers.map((c) => (
                    <Th key={c.supplier_id} className="text-right">{c.supplier_name}<span className="block font-normal text-[var(--ink-400)]">{humanize(c.cost_basis_summary)}</span></Th>
                  ))}
                </tr></thead>
                <tbody>
                  {r.bidlevel.lines.map((line) => (
                    <tr key={line.boq_item_id} className="border-b border-[var(--rule)] last:border-b-0 align-top">
                      <Td><span className="font-mono tabular-nums text-[var(--ink-400)]">{line.line_no}</span> {line.description ?? line.item_code ?? "—"}<span className="block text-[var(--ink-400)]">{line.required_quantity ?? ""} {line.required_unit ?? ""}</span></Td>
                      {line.cells.map((cell, i) => (
                        <Td key={i} className="text-right font-mono tabular-nums">
                          {cell == null ? <span className="text-[var(--ink-400)]">—</span> : (
                            <>
                              <span className="text-[var(--ink-900)]">{cell.unit_price != null ? `${cell.unit_price}${cell.currency ? ` ${cell.currency}` : ""}` : "—"}</span>
                              <span className="block text-[var(--ink-600)]">{cellTotal(cell)}</span>
                              {cell.uncomparable_reasons.length > 0 && <span className="block text-[11px] text-[var(--flag-review)]">{cell.uncomparable_reasons.map(humanize).join(", ")}</span>}
                            </>
                          )}
                        </Td>
                      ))}
                    </tr>
                  ))}
                  {r.bidlevel.lines.length === 0 && <tr><Td className="text-[var(--ink-600)]">No priced lines to compare yet.</Td></tr>}
                </tbody>
              </table>
            </div>
            {r.bidlevel.warnings.length > 0 && (
              <ul className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-review)]">
                {r.bidlevel.warnings.map((w, i) => <li key={i}>{w}</li>)}
              </ul>
            )}
            <p className="border-t border-[var(--rule)] px-5 py-2 text-[11px] text-[var(--ink-400)]">Amounts are only compared within a single currency and pricing basis; cells that cannot be compared show the reason instead of a number.</p>
          </PanelBody>
        </Panel>

        {/* §6 Compliance findings & unresolved requirements */}
        <Panel>
          <PanelHeader label="COMPLIANCE FINDINGS" meta="SpecCheck" />
          <PanelBody className="p-0">
            <ComplianceFindings report={r} />
          </PanelBody>
        </Panel>

        {/* §8 Supplier risk + price anomalies */}
        <Panel>
          <PanelHeader label="SUPPLIER RISK & PRICE ANOMALIES" meta="RiskGraph · Anomaly" />
          <PanelBody className="space-y-4 p-5 text-[13px]">
            <ul className="space-y-1.5">
              {r.risk.suppliers.map((s) => {
                const total = Object.values(s.risks).reduce((n, b) => n + b.length, 0);
                return (
                  <li key={s.supplier_id} className="flex items-center justify-between gap-3">
                    <span className="text-[var(--ink-900)]">{s.supplier_name}</span>
                    <span className="flex items-center gap-3">
                      <span className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{total} risk{total === 1 ? "" : "s"}</span>
                      <StatusPill kind={eligibilityKind(s.eligibility.status)}>{humanize(s.eligibility.status)}</StatusPill>
                    </span>
                  </li>
                );
              })}
              {r.risk.suppliers.length === 0 && <li className="text-[var(--ink-600)]">No supplier risk evidence yet.</li>}
            </ul>
            <div>
              <p className="mb-1.5 text-[11px] uppercase tracking-[0.1em] text-[var(--ink-400)]">Open price anomalies</p>
              {r.anomalies.flags.filter((f) => f.status === "open").length === 0
                ? <p className="text-[var(--ink-600)]">No open price anomalies.</p>
                : (
                  <ul className="divide-y divide-[var(--rule)] border-t border-[var(--rule)]">
                    {r.anomalies.flags.filter((f) => f.status === "open").map((f) => (
                      <li key={f.id} className="flex justify-between gap-3 py-1.5">
                        <span className="text-[var(--ink-900)]">{f.reason}</span>
                        <span className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{f.unit_price != null ? `${f.unit_price}${f.currency ? ` ${f.currency}` : ""}` : ""}{f.peer_median_price != null ? ` vs median ${f.peer_median_price}` : ""}</span>
                      </li>
                    ))}
                  </ul>
                )}
            </div>
          </PanelBody>
        </Panel>

        {/* §7 Delivery & schedule — honestly unavailable */}
        <Panel>
          <PanelHeader label="DELIVERY & SCHEDULE ASSESSMENT" />
          <PanelBody className="text-[13px]">
            {r.schedule.available
              ? <p className="text-[var(--ink-900)]">Available.</p>
              : <p className="text-[var(--ink-600)]">{r.schedule.detail ?? "Not available in this deployment."}</p>}
          </PanelBody>
        </Panel>

        {/* §13 Human review & approval status */}
        <Panel>
          <PanelHeader label="HUMAN REVIEW & APPROVAL" meta={`${r.reviews.reviews.length}`} />
          <PanelBody className="p-0">
            {r.reviews.reviews.length === 0
              ? <p className="px-5 py-5 text-[13px] text-[var(--ink-600)]">No human review decision has been recorded. Automated findings above are decision-support only and are not an approval.</p>
              : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-[13px]">
                    <thead><tr className="border-b border-[var(--rule)] text-left"><Th>Supplier</Th><Th className="w-[14%]">Decision</Th><Th>Reviewer</Th><Th className="w-[18%] text-right">When</Th></tr></thead>
                    <tbody>
                      {r.reviews.reviews.map((rv) => (
                        <tr key={rv.id} className="border-b border-[var(--rule)] last:border-b-0 align-top">
                          <Td className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{shortId(rv.supplier_id)}</Td>
                          <Td><StatusPill kind={rv.decision === "approved" ? "ok" : rv.decision === "rejected" ? "risk" : "review"}>{humanize(rv.decision)}</StatusPill></Td>
                          <Td className="text-[var(--ink-900)]">{rv.reviewer}{rv.identity_verified ? "" : " (identity unverified)"}</Td>
                          <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{formatDateTime(rv.created_at)}</Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            <p className="border-t border-[var(--rule)] px-5 py-2 text-[11px] text-[var(--ink-400)]">{r.reviews.identity_warning}</p>
          </PanelBody>
        </Panel>

        {/* §12 Unresolved items */}
        <Panel>
          <PanelHeader label="MISSING INFORMATION & OUTSTANDING ITEMS" />
          <PanelBody>
            <FigureRow cols={3}>
              <Figure label="Non-compliant checks" value={r.unresolved.non_compliant_checks} />
              <Figure label="Unknown checks" value={r.unresolved.unknown_checks} caption="Insufficient information — not a pass" />
              <Figure label="Open anomaly flags" value={r.unresolved.open_anomaly_flags} />
              <Figure label="Suppliers pending eligibility" value={r.unresolved.suppliers_pending_eligibility} />
              <Figure label="Uncomputable scores" value={r.unresolved.suppliers_with_uncomputable_score} caption="Eligible but missing components" />
              <Figure label="Eligible without review" value={r.unresolved.suppliers_without_human_review} caption="Awaiting human decision" />
            </FigureRow>
          </PanelBody>
        </Panel>

        <p className="pb-4 text-[11px] text-[var(--ink-400)]">
          Evidence: each compliance check, match and anomaly above carries source references to the originating requirement and quotation; open the project workspace to trace any finding to its document. Automated findings and rankings are distinct from the human review decisions shown above.
        </p>
      </div>
    </div>
  );
}

function ComplianceFindings({ report }: { report: ProcurementReport }) {
  const findings = report.compliance.checks.filter((c) => c.effective_result !== "compliant");
  const compliant = report.compliance.checks.length - findings.length;
  if (report.compliance.checks.length === 0) return <p className="px-5 py-5 text-[13px] text-[var(--ink-600)]">No compliance checks have been run yet.</p>;
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead><tr className="border-b border-[var(--rule)] text-left">
            <Th>Attribute</Th><Th>Required</Th><Th>Quoted</Th><Th className="w-[14%]">Result</Th><Th className="w-[10%]">Mandatory</Th>
          </tr></thead>
          <tbody>
            {findings.map((c) => (
              <tr key={c.id} className="border-b border-[var(--rule)] last:border-b-0 align-top">
                <Td className="text-[var(--ink-900)]">{c.attribute}</Td>
                <Td className="text-[var(--ink-600)]">{c.required_value}</Td>
                <Td className="text-[var(--ink-600)]">{c.quoted_value ?? "—"}</Td>
                <Td><StatusPill kind={complianceKind(c.effective_result)}>{humanize(c.effective_result)}</StatusPill>{c.override_result ? <span className="block text-[11px] text-[var(--ink-400)]">overridden</span> : null}</Td>
                <Td>{c.mandatory ? <StatusPill kind="risk">Mandatory</StatusPill> : <span className="text-[var(--ink-400)]">—</span>}</Td>
              </tr>
            ))}
            {findings.length === 0 && <tr><Td className="text-[var(--ink-600)]">No non-compliant or unknown findings.</Td></tr>}
          </tbody>
        </table>
      </div>
      <p className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--ink-600)]">{compliant} check{compliant === 1 ? "" : "s"} compliant · {findings.length} finding{findings.length === 1 ? "" : "s"} shown. Unknown means insufficient information and is never treated as a pass.</p>
    </>
  );
}

function Centered({ children, alert }: { children: ReactNode; alert?: boolean }) {
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-16 text-center">
      <p role={alert ? "alert" : undefined} className={`text-[13px] ${alert ? "text-[var(--flag-risk)]" : "text-[var(--ink-600)]"}`}>{children}</p>
    </div>
  );
}
