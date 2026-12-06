import { Link } from "react-router";
import { Truck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { Td, Th } from "@/pages/Projects";
import { supplierPortal } from "@/lib/api";
import { useSupplierOpportunities, usePerOpportunity } from "@/lib/useSupplier";
import { formatDateTime } from "@/lib/format";

/** Confirmed delivery commitments per BOQ line, across accepted projects. A
 *  commitment is a date the supplier has confirmed — not the quoted lead time,
 *  which stays a non-binding estimate on the quotation line. */
export default function SupplierCommitments() {
  const { query, accepted, pending } = useSupplierOpportunities();
  const per = usePerOpportunity(accepted, supplierPortal.commitments, "supplier-commitments");
  const today = new Date().toISOString().slice(0, 10);
  const rows = per.rows.flatMap(({ opportunity, query: q }) =>
    (q.data ?? []).map((c) => ({ ...c, project: opportunity.project_name, accessId: opportunity.access_id })));

  return (
    <div className="space-y-6">
      <PageHeader title="Delivery commitments" standfirst="Dates your organisation has confirmed for individual BOQ lines. A confirmed commitment is distinct from the quoted lead time; only commitments you set here are binding." />
      <Panel>
        <PanelHeader label="DELIVERY COMMITMENTS" meta={pending || per.pending ? undefined : `${rows.length}`} />
        <PanelBody className="p-0">
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending || per.pending ? <PendingMigration feature="Delivery commitments" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load your projects.</p>
            : accepted.length === 0 ? (
              <div className="px-5"><EmptyState icon={Truck} title="No accepted projects yet" description="Delivery commitments are set per BOQ line inside an accepted project." /></div>
            ) : per.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading commitments…</p>
            : rows.length === 0 ? (
              <div className="px-5"><EmptyState icon={Truck} title="No commitments yet" description="Open a project to confirm a delivery date for each BOQ line." /></div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]" data-testid="supplier-commitments">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th>Project</Th><Th className="w-[18%] text-right">Committed date</Th><Th className="w-[14%] text-right">Lead time</Th><Th className="w-[14%]">Status</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((c) => {
                      const overdue = c.committed_delivery_date < today;
                      return (
                        <tr key={c.id} className="border-b border-[var(--rule)] last:border-b-0">
                          <Td><Link to={`/supplier/opportunities/${c.accessId}`} className="text-[var(--ink-900)] underline-offset-4 hover:underline">{c.project}</Link></Td>
                          <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-900)]">{formatDateTime(c.committed_delivery_date)}</Td>
                          <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{c.lead_time_weeks != null ? `${c.lead_time_weeks} wk` : "—"}</Td>
                          <Td>{overdue ? <StatusPill kind="risk">Overdue</StatusPill> : <StatusPill kind="ok">Confirmed</StatusPill>}</Td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          {per.failed.length > 0 && (
            <p role="alert" className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
              Commitments for {per.failed.map((o) => o.project_name).join(", ")} could not be loaded.
            </p>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
