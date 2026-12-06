import { Link } from "react-router";
import { Receipt } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { Td, Th } from "@/pages/Projects";
import { supplierPortal } from "@/lib/api";
import { useSupplierOpportunities, usePerOpportunity } from "@/lib/useSupplier";
import { documentParseStatusToKind, formatDateTime, humanize } from "@/lib/format";

/** Every quotation document this organisation has uploaded, across accepted
 *  projects. Read-only roll-up; upload and resubmission happen inside each
 *  project workspace, where the business rules live. */
export default function SupplierQuotations() {
  const { query, accepted, pending } = useSupplierOpportunities();
  const per = usePerOpportunity(accepted, supplierPortal.submissions, "supplier-submissions");
  const rows = per.rows.flatMap(({ opportunity, query: q }) =>
    (q.data ?? []).map((s) => ({ ...s, project: opportunity.project_name, accessId: opportunity.access_id })));

  return (
    <div className="space-y-6">
      <PageHeader title="Quotations" standfirst="The quotation documents your organisation has submitted, across every accepted project. Open a project to upload or revise, where the submission rules apply." />
      <Panel>
        <PanelHeader label="SUBMITTED QUOTATIONS" meta={pending || per.pending ? undefined : `${rows.length}`} />
        <PanelBody className="p-0">
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending || per.pending ? <PendingMigration feature="Quotations" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load your projects.</p>
            : accepted.length === 0 ? (
              <div className="px-5"><EmptyState icon={Receipt} title="No accepted projects yet" description="Accept an invitation, then upload your quotation inside that project." /></div>
            ) : per.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading quotations…</p>
            : rows.length === 0 ? (
              <div className="px-5"><EmptyState icon={Receipt} title="No quotations uploaded yet" description="Open an accepted project to upload your quotation document." /></div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]" data-testid="supplier-quotations">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th>File</Th><Th>Project</Th><Th className="w-[16%]">Parse</Th><Th className="w-[20%] text-right">Uploaded</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((s) => (
                      <tr key={s.id} className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]">
                        <Td><Link to={`/supplier/opportunities/${s.accessId}`} className="text-[var(--ink-900)] underline-offset-4 hover:underline">{s.filename}</Link></Td>
                        <Td className="text-[var(--ink-600)]">{s.project}</Td>
                        <Td><StatusPill kind={documentParseStatusToKind(s.parse_status)}>{humanize(s.parse_status)}</StatusPill></Td>
                        <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{formatDateTime(s.created_at)}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          {per.failed.length > 0 && (
            <p role="alert" className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
              Quotations for {per.failed.map((o) => o.project_name).join(", ")} could not be loaded.
            </p>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
