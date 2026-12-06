import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { MessagesSquare } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { supplierPortal, type SupplierMessage } from "@/lib/api";
import { useSupplierOpportunities, usePerOpportunity } from "@/lib/useSupplier";
import { formatDateTime } from "@/lib/format";

const input = "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2.5 py-1.5 text-[13px] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

/** Clarification threads across every accepted project. Buyer questions that
 *  await a reply are highlighted; the supplier answers inline. Only this
 *  organisation's own threads are ever requested. */
export default function SupplierClarifications() {
  const { query, accepted, pending } = useSupplierOpportunities();
  const per = usePerOpportunity(accepted, supplierPortal.messages, "supplier-messages");
  const threads = per.rows.flatMap(({ opportunity, query: q }) =>
    (q.data ?? []).map((m) => ({ msg: m, project: opportunity.project_name, accessId: opportunity.access_id })));
  const awaiting = threads.filter((t) => t.msg.direction === "buyer_to_supplier" && !t.msg.response).length;

  return (
    <div className="space-y-6">
      <PageHeader title="Clarifications" standfirst="Questions between your organisation and the buyer, across all accepted projects. A buyer question with no reply is marked as awaiting your response." meta={pending || per.pending ? undefined : `${awaiting} AWAITING`} />
      <Panel>
        <PanelHeader label="CLARIFICATIONS" meta={pending || per.pending ? undefined : `${threads.length}`} />
        <PanelBody className="p-0">
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending || per.pending ? <PendingMigration feature="Clarifications" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load your projects.</p>
            : accepted.length === 0 ? (
              <div className="px-5"><EmptyState icon={MessagesSquare} title="No accepted projects yet" description="Clarifications open once you accept a project and start a conversation." /></div>
            ) : per.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading clarifications…</p>
            : threads.length === 0 ? (
              <div className="px-5"><EmptyState icon={MessagesSquare} title="No clarifications yet" description="Ask a question from inside a project, or answer a buyer's question here when one arrives." /></div>
            ) : (
              <ul className="divide-y divide-[var(--rule)]" data-testid="supplier-clarifications">
                {threads.map((t) => <Thread key={t.msg.id} msg={t.msg} project={t.project} accessId={t.accessId} />)}
              </ul>
            )}
          {per.failed.length > 0 && (
            <p role="alert" className="border-t border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
              Clarifications for {per.failed.map((o) => o.project_name).join(", ")} could not be loaded.
            </p>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}

function Thread({ msg, project, accessId }: { msg: SupplierMessage; project: string; accessId: string }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const needsReply = msg.direction === "buyer_to_supplier" && !msg.response;
  const reply = useMutation({
    mutationFn: () => supplierPortal.reply(msg.id, text.trim()),
    onSuccess: () => { setText(""); void qc.invalidateQueries({ queryKey: ["supplier-messages", accessId] }); },
  });
  return (
    <li className="space-y-2 px-5 py-3 text-[13px]">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <span className="text-[var(--ink-900)]">{msg.subject}</span>
          <div className="font-mono text-[11px] tabular-nums text-[var(--ink-400)]">
            <Link to={`/supplier/opportunities/${accessId}`} className="underline-offset-4 hover:underline">{project}</Link> · {formatDateTime(msg.created_at)}
          </div>
        </div>
        {needsReply ? <StatusPill kind="review">Awaiting reply</StatusPill> : msg.response ? <StatusPill kind="ok">Answered</StatusPill> : <StatusPill kind="neutral">Sent</StatusPill>}
      </div>
      <p className="whitespace-pre-wrap text-[var(--ink-600)]">{msg.body}</p>
      {msg.response && <p className="border-l-2 border-[var(--rule)] pl-3 text-[var(--ink-900)]">{msg.response}</p>}
      {needsReply && (
        <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); reply.mutate(); }}>
          <textarea className={input} rows={2} aria-label={`Reply to ${msg.subject}`} value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} />
          <Button size="sm" type="submit" disabled={!text.trim() || reply.isPending}>Reply</Button>
        </form>
      )}
      {reply.isError && <p role="alert" className="text-[12px] text-[var(--flag-risk)]">Could not send your reply.</p>}
    </li>
  );
}
