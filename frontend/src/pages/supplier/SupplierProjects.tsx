import { Link } from "react-router";
import { FolderOpen } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { Td, Th } from "@/pages/Projects";
import { useSupplierOpportunities } from "@/lib/useSupplier";
import { opportunityStatusKind } from "./status";
import { formatDateTime, humanize } from "@/lib/format";

/** Projects this supplier organisation has accepted and is working on. Each
 *  opens the project workspace where the BOQ, quotation upload, clarifications
 *  and delivery commitments live. */
export default function SupplierProjects() {
  const { query, accepted, pending } = useSupplierOpportunities();

  return (
    <div className="space-y-6">
      <PageHeader title="Active projects" standfirst="Projects your organisation accepted. Open one to review its requirements, upload your quotation, ask questions and confirm delivery dates." />
      <Panel>
        <PanelHeader label="ACTIVE PROJECTS" meta={pending ? undefined : `${accepted.length}`} />
        <PanelBody className="p-0">
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending ? <PendingMigration feature="Active projects" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load your projects.</p>
            : accepted.length === 0 ? (
              <div className="px-5"><EmptyState icon={FolderOpen} title="No active projects" description="Accept an invitation to start working on a project." /></div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]" data-testid="supplier-projects">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th>Project</Th><Th>Buyer</Th><Th className="w-[16%]">Status</Th><Th className="w-[20%] text-right">Submission due</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {accepted.map((o) => (
                      <tr key={o.access_id} className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]">
                        <Td><Link to={`/supplier/opportunities/${o.access_id}`} className="text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]">{o.project_name}</Link></Td>
                        <Td className="text-[var(--ink-600)]">{o.buyer_name}</Td>
                        <Td><StatusPill kind={opportunityStatusKind(o.status)}>{humanize(o.status)}</StatusPill></Td>
                        <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{o.response_due_at ? formatDateTime(o.response_due_at) : "—"}</Td>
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
