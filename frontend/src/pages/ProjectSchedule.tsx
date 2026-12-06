import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { buyerCollab, isPendingMigration, listBoqItems, listSuppliers, type Milestone } from "@/lib/api";

const input =
  "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2.5 py-1.5 text-[13px] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";
const muted = "text-[13px] text-[var(--ink-600)]";
const PENDING = "Pending database migration 20261207_0013 — milestones and delivery history are stored in tables it adds.";

/** Buyer inputs for T23 (schedule risk: milestones) and T20 (lead time:
 *  completed deliveries). Both are buyer-entered facts; nothing is inferred. */
export default function ProjectSchedule({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const ms = useQuery({ queryKey: ["milestones", projectId], enabled, retry: false,
    queryFn: ({ signal }) => buyerCollab.milestones(projectId, signal) });
  if (ms.isLoading) {
    return <Panel><PanelHeader label="SCHEDULE & DELIVERY HISTORY" /><PanelBody><p className={muted}>Loading…</p></PanelBody></Panel>;
  }
  return (
    <Panel>
      <PanelHeader label="SCHEDULE & DELIVERY HISTORY" />
      <PanelBody className="space-y-5" data-testid="project-schedule">
        {isPendingMigration(ms.error) ? <p className={muted} data-testid="project-schedule-pending">{PENDING}</p>
          : ms.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load milestones.</p>
          : (
            <>
              <Milestones projectId={projectId} rows={ms.data ?? []} />
              <Deliveries projectId={projectId} />
            </>
          )}
      </PanelBody>
    </Panel>
  );
}

function Milestones({ projectId, rows }: { projectId: string; rows: Milestone[] }) {
  const qc = useQueryClient();
  const boq = useQuery({ queryKey: ["project-boq-items", projectId], queryFn: ({ signal }) => listBoqItems(projectId, signal) });
  const [name, setName] = useState("");
  const [due, setDue] = useState("");
  const [lines, setLines] = useState<string[]>([]);
  const add = useMutation({
    mutationFn: () => buyerCollab.addMilestone(projectId, { name: name.trim(), due_date: due, boq_item_ids: lines }),
    onSuccess: () => { setName(""); setDue(""); setLines([]); void qc.invalidateQueries({ queryKey: ["milestones", projectId] }); },
  });
  const lineNo = (id: string) => boq.data?.find((b) => b.id === id)?.line_no;
  return (
    <div className="space-y-2">
      <h3 className="font-mono text-[11px] uppercase tracking-[0.12em] text-[var(--ink-600)]">Milestones (schedule-risk input)</h3>
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e: FormEvent) => { e.preventDefault(); add.mutate(); }}>
        <input className={input} placeholder="Milestone name" aria-label="Milestone name" maxLength={200} value={name}
          onChange={(e) => setName(e.target.value)} data-testid="milestone-name" />
        <input type="date" className={input} aria-label="Due date" value={due} onChange={(e) => setDue(e.target.value)} data-testid="milestone-due" />
        <select multiple className={input + " h-20 min-w-48"} aria-label="BOQ lines needed" value={lines}
          onChange={(e) => setLines(Array.from(e.target.selectedOptions, (o) => o.value))}>
          {(boq.data ?? []).map((b) => <option key={b.id} value={b.id}>#{b.line_no} {(b.description ?? "").slice(0, 30)}</option>)}
        </select>
        <Button type="submit" size="sm" disabled={!name.trim() || !due || add.isPending} data-testid="milestone-add">Add milestone</Button>
      </form>
      {add.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not add the milestone.</p>}
      {rows.length === 0 ? <p className={muted}>No milestones yet. Schedule risk needs at least one.</p> : (
        <ul className="divide-y divide-[var(--rule)] text-[13px]" data-testid="milestone-list">
          {rows.map((m) => (
            <li key={m.id} className="flex justify-between gap-3 py-1.5">
              <span>{m.name}</span>
              <span className="text-[var(--ink-600)]">due {m.due_date}
                {m.boq_item_ids.length ? ` · lines ${m.boq_item_ids.map((id) => `#${lineNo(id) ?? "?"}`).join(", ")}` : ""}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Deliveries({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const recs = useQuery({ queryKey: ["delivery-records"], queryFn: ({ signal }) => buyerCollab.deliveries(signal) });
  const sups = useQuery({ queryKey: ["suppliers"], queryFn: ({ signal }) => listSuppliers(signal) });
  const [supplierId, setSupplierId] = useState("");
  const [desc, setDesc] = useState("");
  const [ordered, setOrdered] = useState("");
  const [delivered, setDelivered] = useState("");
  const add = useMutation({
    mutationFn: () => buyerCollab.addDelivery({ supplier_id: supplierId || null, project_id: projectId,
      description: desc.trim() || null, ordered_on: ordered, delivered_on: delivered || null }),
    onSuccess: () => { setSupplierId(""); setDesc(""); setOrdered(""); setDelivered(""); void qc.invalidateQueries({ queryKey: ["delivery-records"] }); },
  });
  const rows = (recs.data ?? []).filter((r) => r.project_id === projectId);
  const supName = (id: string | null | undefined) => sups.data?.find((s) => s.id === id)?.name ?? "—";
  const badDates = !!(ordered && delivered && delivered < ordered);
  return (
    <div className="space-y-2">
      <h3 className="font-mono text-[11px] uppercase tracking-[0.12em] text-[var(--ink-600)]">Delivery history (lead-time input)</h3>
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e: FormEvent) => { e.preventDefault(); add.mutate(); }}>
        <select className={input} aria-label="Supplier" value={supplierId} onChange={(e) => setSupplierId(e.target.value)}>
          <option value="">Supplier…</option>
          {(sups.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <input className={input} placeholder="What was delivered" aria-label="Delivery description" maxLength={2000} value={desc}
          onChange={(e) => setDesc(e.target.value)} />
        <label className="flex flex-col gap-1 text-[12px]">Ordered
          <input type="date" className={input} value={ordered} onChange={(e) => setOrdered(e.target.value)} data-testid="delivery-ordered" />
        </label>
        <label className="flex flex-col gap-1 text-[12px]">Delivered
          <input type="date" className={input} value={delivered} onChange={(e) => setDelivered(e.target.value)} />
        </label>
        <Button type="submit" size="sm" disabled={!ordered || badDates || add.isPending} data-testid="delivery-add">Record delivery</Button>
      </form>
      {badDates && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Delivered date cannot be before the order date.</p>}
      {add.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not record the delivery.</p>}
      {recs.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load delivery history.</p>
        : rows.length === 0 ? <p className={muted}>No deliveries recorded for this project.</p> : (
          <ul className="divide-y divide-[var(--rule)] text-[13px]">
            {rows.map((r) => (
              <li key={r.id} className="flex justify-between gap-3 py-1.5">
                <span>{supName(r.supplier_id)}{r.description ? ` · ${r.description}` : ""}</span>
                <span className="tabular-nums text-[var(--ink-600)]">ordered {r.ordered_on} · {r.delivered_on ? `delivered ${r.delivered_on}` : "open"}</span>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}
