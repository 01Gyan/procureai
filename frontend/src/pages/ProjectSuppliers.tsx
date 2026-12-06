import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { ApiError, buyerCollab, isPendingMigration, listBoqItems, type SupplierAccess } from "@/lib/api";

const input =
  "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2.5 py-1.5 text-[13px] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";
const muted = "text-[13px] text-[var(--ink-600)]";
const label = (s: string) => s.replaceAll("_", " ");

export const PENDING_0013 =
  "Pending database migration 20261207_0013 — supplier collaboration is not available until it is applied.";

function errText(err: unknown, fallback: string): string {
  if (isPendingMigration(err)) return PENDING_0013;
  if (err instanceof ApiError && err.status === 409) return "This supplier organisation is already invited.";
  if (err instanceof ApiError && err.status === 403) return "Your role cannot do this.";
  return fallback;
}

/** Buyer side of supplier collaboration on one project: invite a registered
 *  supplier organisation, see its response, exchange delivery questions and
 *  read its committed dates. The supplier only ever sees this project's BOQ —
 *  never other suppliers or the buyer's evaluation. */
export default function ProjectSuppliers({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const qc = useQueryClient();
  const access = useQuery({ queryKey: ["supplier-access", projectId], enabled, retry: false,
    queryFn: ({ signal }) => buyerCollab.access(projectId, signal) });
  const pending = isPendingMigration(access.error);

  return (
    <Panel>
      <PanelHeader label="SUPPLIER COLLABORATION" />
      <PanelBody className="space-y-4" data-testid="project-suppliers">
        {access.isLoading ? <p className={muted}>Loading…</p>
          : pending ? <p className={muted} data-testid="project-suppliers-pending">{PENDING_0013}</p>
          : access.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load supplier access.</p>
          : (
            <>
              <InviteForm projectId={projectId} invitedOrgIds={(access.data ?? []).map((a) => a.supplier_organization_id)}
                onDone={() => void qc.invalidateQueries({ queryKey: ["supplier-access", projectId] })} />
              {(access.data ?? []).length === 0 ? <p className={muted}>No supplier organisation invited to this project yet.</p> : (
                <AccessTable projectId={projectId} rows={access.data!} />
              )}
              <Messages projectId={projectId} />
              <Commitments projectId={projectId} />
            </>
          )}
      </PanelBody>
    </Panel>
  );
}

function InviteForm({ projectId, invitedOrgIds, onDone }: { projectId: string; invitedOrgIds: string[]; onDone: () => void }) {
  const orgs = useQuery({ queryKey: ["supplier-orgs"], queryFn: ({ signal }) => buyerCollab.supplierOrgs(signal) });
  const [orgId, setOrgId] = useState("");
  const [message, setMessage] = useState("");
  const [due, setDue] = useState("");
  const [share, setShare] = useState(false);
  const invite = useMutation({
    mutationFn: () => buyerCollab.invite(projectId, { supplier_organization_id: orgId, message: message.trim() || null,
      response_due_at: due ? `${due}T23:59:59Z` : null, share_compliance_feedback: share }),
    onSuccess: () => { setOrgId(""); setMessage(""); setDue(""); setShare(false); onDone(); },
  });
  const available = (orgs.data ?? []).filter((o) => !invitedOrgIds.includes(o.id));
  if (orgs.isSuccess && orgs.data.length === 0) {
    return <p className={muted} data-testid="no-supplier-orgs">No supplier organisation is registered and approved on the platform yet.</p>;
  }
  return (
    <form className="flex flex-wrap items-end gap-3" onSubmit={(e: FormEvent) => { e.preventDefault(); invite.mutate(); }}>
      <label className="flex flex-col gap-1 text-[12px]">Supplier organisation
        <select className={input} value={orgId} onChange={(e) => setOrgId(e.target.value)} data-testid="invite-supplier-org">
          <option value="">Select…</option>
          {available.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-[12px]">Respond by
        <input type="date" className={input} value={due} onChange={(e) => setDue(e.target.value)} />
      </label>
      <label className="flex min-w-64 flex-1 flex-col gap-1 text-[12px]">Message
        <input className={input} maxLength={4000} value={message} onChange={(e) => setMessage(e.target.value)} />
      </label>
      <label className="flex items-center gap-2 text-[12px]">
        <input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />
        Share compliance results on their own quotation
      </label>
      <Button type="submit" size="sm" disabled={!orgId || invite.isPending} data-testid="invite-supplier-send">Invite to quote</Button>
      {invite.isError && <p role="alert" className="w-full text-[13px] text-[var(--flag-risk)]">{errText(invite.error, "Could not send the invitation.")}</p>}
    </form>
  );
}

function AccessTable({ projectId, rows }: { projectId: string; rows: SupplierAccess[] }) {
  const qc = useQueryClient();
  const [ask, setAsk] = useState<{ id: string; subject: string; body: string } | null>(null);
  const toggle = useMutation({
    mutationFn: ({ id, share }: { id: string; share: boolean }) => buyerCollab.patchAccess(id, { share_compliance_feedback: share }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["supplier-access", projectId] }),
  });
  const request = useMutation({
    mutationFn: () => buyerCollab.requestAction(ask!.id, { subject: ask!.subject.trim(), body: ask!.body.trim() }),
    onSuccess: () => { setAsk(null); void qc.invalidateQueries({ queryKey: ["project-supplier-msgs", projectId] }); },
  });
  return (
    <div className="space-y-2">
      <table className="w-full text-left text-[13px]" data-testid="supplier-access-table">
        <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
          <tr><th className="py-1.5 pr-3">Supplier</th><th className="pr-3">Status</th><th className="pr-3">Respond by</th>
            <th className="pr-3">Feedback shared</th><th><span className="sr-only">Actions</span></th></tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} className="border-t border-[var(--rule)]">
              <td className="py-1.5 pr-3">{a.supplier_name ?? "—"}</td>
              <td className="pr-3 capitalize">{label(a.status)}</td>
              <td className="pr-3 tabular-nums">{a.response_due_at ? new Date(a.response_due_at).toLocaleDateString() : "—"}</td>
              <td className="pr-3">
                <input type="checkbox" aria-label={`Share compliance feedback with ${a.supplier_name ?? "supplier"}`}
                  checked={a.share_compliance_feedback} disabled={toggle.isPending}
                  onChange={(e) => toggle.mutate({ id: a.id, share: e.target.checked })} />
              </td>
              <td className="text-right">
                <Button size="sm" variant="outline" onClick={() => setAsk({ id: a.id, subject: "", body: "" })}>Request delivery update</Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {ask && (
        <form className="grid gap-2 md:grid-cols-[1fr_auto]" onSubmit={(e) => { e.preventDefault(); request.mutate(); }}>
          <input className={input} placeholder="Subject" aria-label="Request subject" maxLength={200} value={ask.subject}
            onChange={(e) => setAsk({ ...ask, subject: e.target.value })} />
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={!ask.subject.trim() || !ask.body.trim() || request.isPending}>Send</Button>
            <Button type="button" size="sm" variant="outline" onClick={() => setAsk(null)}>Cancel</Button>
          </div>
          <textarea className={input + " md:col-span-2"} rows={2} aria-label="Request details" maxLength={8000}
            value={ask.body} onChange={(e) => setAsk({ ...ask, body: e.target.value })} />
        </form>
      )}
      {(toggle.isError || request.isError) && (
        <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{errText(toggle.error ?? request.error, "Could not save.")}</p>
      )}
    </div>
  );
}

function Messages({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const msgs = useQuery({ queryKey: ["project-supplier-msgs", projectId], queryFn: ({ signal }) => buyerCollab.messages(projectId, signal) });
  const [replies, setReplies] = useState<Record<string, string>>({});
  const respond = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => buyerCollab.respond(id, text),
    onSuccess: (_d, v) => { setReplies((r) => ({ ...r, [v.id]: "" })); void qc.invalidateQueries({ queryKey: ["project-supplier-msgs", projectId] }); },
  });
  const rows = msgs.data ?? [];
  return (
    <div>
      <h3 className="mb-1 font-mono text-[11px] uppercase tracking-[0.12em] text-[var(--ink-600)]">Messages</h3>
      {msgs.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load messages.</p>
        : rows.length === 0 ? <p className={muted}>No supplier questions or delivery requests yet.</p> : (
          <ul className="space-y-2" data-testid="project-supplier-msgs">
            {rows.map((m) => (
              <li key={m.id} className="border-t border-[var(--rule)] pt-2 text-[13px]">
                <div className="flex justify-between gap-3"><span className="font-medium">{m.subject}</span>
                  <span className="text-[var(--ink-600)]">{m.direction === "supplier_to_buyer" ? "From supplier" : "You requested"} · {new Date(m.created_at).toLocaleDateString()}</span></div>
                <p className="whitespace-pre-wrap">{m.body}</p>
                {m.response ? <p className="mt-1 border-l-2 border-[var(--rule)] pl-3 text-[var(--ink-600)]">Reply: {m.response}</p>
                  : m.direction === "supplier_to_buyer" && (
                    <form className="mt-1 flex gap-2" onSubmit={(e) => { e.preventDefault(); respond.mutate({ id: m.id, text: (replies[m.id] ?? "").trim() }); }}>
                      <input className={input + " flex-1"} aria-label={`Answer ${m.subject}`} value={replies[m.id] ?? ""}
                        onChange={(e) => setReplies((r) => ({ ...r, [m.id]: e.target.value }))} />
                      <Button type="submit" size="sm" variant="outline" disabled={!(replies[m.id] ?? "").trim() || respond.isPending}>Answer</Button>
                    </form>
                  )}
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}

function Commitments({ projectId }: { projectId: string }) {
  const c = useQuery({ queryKey: ["project-commitments", projectId], queryFn: ({ signal }) => buyerCollab.commitments(projectId, signal) });
  const boq = useQuery({ queryKey: ["project-boq-items", projectId], queryFn: ({ signal }) => listBoqItems(projectId, signal) });
  const lineNo = (id: string) => boq.data?.find((b) => b.id === id)?.line_no;
  const rows = c.data ?? [];
  return (
    <div>
      <h3 className="mb-1 font-mono text-[11px] uppercase tracking-[0.12em] text-[var(--ink-600)]">Supplier delivery commitments</h3>
      {c.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load commitments.</p>
        : rows.length === 0 ? <p className={muted}>No delivery dates committed by suppliers yet.</p> : (
          <ul className="divide-y divide-[var(--rule)] text-[13px]">
            {rows.map((r) => (
              <li key={r.id} className="flex justify-between py-1.5">
                <span>BOQ line #{lineNo(r.boq_item_id) ?? "?"}</span>
                <span className="tabular-nums">{r.committed_delivery_date}{r.lead_time_weeks != null ? ` · ${r.lead_time_weeks} wk` : ""}</span>
              </li>
            ))}
          </ul>
        )}
      <p className="mt-1 text-[12px] text-[var(--ink-600)]">Supplier-declared dates; not verified deliveries.</p>
    </div>
  );
}
