import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { FileUp } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { ApiError, supplierPortal, type SupplierBoqLine } from "@/lib/api";
import { formatBytes } from "@/lib/format";

/** Supplier quotation uploads are restricted to document formats the buyer's
 *  parsers can read — PDF plus Excel. CSV / DOCX / DOC / images / archives
 *  are refused in the UI and refused again by the server (defence in depth).
 *  Keep this list aligned with ``_QUOTATION_ALLOWED_EXTS`` in
 *  backend/app/api/supplier_portal.py. */
const QUOTATION_ALLOWED_EXTENSIONS = [".pdf", ".xlsx", ".xls"] as const;
const QUOTATION_ACCEPT_ATTR = QUOTATION_ALLOWED_EXTENSIONS.join(",");

function isAllowedQuotationFile(file: File): boolean {
  const name = file.name.toLowerCase();
  return QUOTATION_ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext));
}

const input =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2.5 py-1.5 text-[13px] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";
const muted = "text-[13px] text-[var(--ink-600)]";

function apiMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    if (err.status === 503) return "Not available yet: database migration 20261207_0013 has not been applied.";
    if (err.status === 409) return "Accept the request before submitting or committing.";
    if (err.status === 403) return "Your role or this request does not allow that.";
    if (err.status === 404) return "Request not found for your organisation.";
    if (err.status === 413) return "File is too large.";
    if (err.status === 415 || err.status === 422) return "That file or value was not accepted.";
  }
  return fallback;
}

/** One quotation request, supplier side. Every call is scoped server-side to
 *  the session's supplier organisation; nothing about other suppliers or the
 *  buyer's evaluation is requested or shown. */
export default function SupplierOpportunity() {
  const { accessId = "" } = useParams();
  const boq = useQuery({ queryKey: ["supplier-boq", accessId], queryFn: ({ signal }) => supplierPortal.boq(accessId, signal) });

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-4 py-6 md:px-6" data-testid="supplier-opportunity-root">
      <PageHeader
        kicker="SUPPLIER WORKSPACE · QUOTATION REQUEST"
        title="Quotation request"
        standfirst="Review the bill of quantities, upload your quotation, ask questions and confirm delivery dates."
        actions={<Button asChild size="sm" variant="outline"><Link to="/supplier">All requests</Link></Button>}
      />
      <Panel>
        <PanelHeader label="BILL OF QUANTITIES" />
        <PanelBody>
          {boq.isLoading ? <p className={muted}>Loading…</p>
            : boq.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(boq.error, "Could not load the bill of quantities.")}</p>
            : (boq.data ?? []).length === 0 ? <p className={muted}>The buyer has not added BOQ lines yet.</p>
            : <BoqTable lines={boq.data!} />}
        </PanelBody>
      </Panel>
      <Submissions accessId={accessId} />
      <Commitments accessId={accessId} lines={boq.data ?? []} />
      <Messages accessId={accessId} lines={boq.data ?? []} />
      <Feedback accessId={accessId} />
    </div>
  );
}

function BoqTable({ lines }: { lines: SupplierBoqLine[] }) {
  return (
    <table className="w-full text-left text-[13px]" data-testid="supplier-boq">
      <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
        <tr><th className="py-1.5 pr-3">#</th><th className="pr-3">Item</th><th className="pr-3">Specification</th>
          <th className="pr-3 text-right">Qty</th><th>Mandatory</th></tr>
      </thead>
      <tbody>
        {lines.map((l) => (
          <tr key={l.id} className="border-t border-[var(--rule)] align-top">
            <td className="py-1.5 pr-3 tabular-nums">{l.line_no}</td>
            <td className="pr-3">{l.item_code && <span className="font-mono text-[12px]">{l.item_code} </span>}{l.description ?? "—"}</td>
            <td className="pr-3 text-[var(--ink-600)]">{l.specification ?? "—"}</td>
            <td className="pr-3 text-right tabular-nums">{l.quantity ?? "—"} {l.unit ?? ""}</td>
            <td>{l.mandatory.length ? l.mandatory.join(", ") : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Submissions({ accessId }: { accessId: string }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [typeError, setTypeError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const list = useQuery({ queryKey: ["supplier-subs", accessId], queryFn: ({ signal }) => supplierPortal.submissions(accessId, signal) });
  const up = useMutation({
    mutationFn: (f: File) => supplierPortal.submit(accessId, f),
    onSuccess: () => {
      setFile(null);
      setTypeError(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      void qc.invalidateQueries({ queryKey: ["supplier-subs", accessId] });
      void qc.invalidateQueries({ queryKey: ["supplier-opportunities"] });
    },
  });

  function onPick(e: React.ChangeEvent<HTMLInputElement>) {
    const picked = e.target.files?.[0] ?? null;
    if (picked && !isAllowedQuotationFile(picked)) {
      // The HTML `accept` attribute is advisory — enforce the allowlist
      // ourselves and clear the input so the form stays in a known state.
      setTypeError(
        `"${picked.name}" is not a supported quotation format. Upload a PDF or Excel (.xlsx / .xls) file.`
      );
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      return;
    }
    setTypeError(null);
    setFile(picked);
  }

  return (
    <Panel>
      <PanelHeader label="YOUR QUOTATIONS" />
      <PanelBody className="space-y-3">
        <form
          className="space-y-3"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (!file) return;
            if (!isAllowedQuotationFile(file)) {
              setTypeError(`"${file.name}" is not a supported quotation format. Upload a PDF or Excel (.xlsx / .xls) file.`);
              return;
            }
            up.mutate(file);
          }}
          noValidate
        >
          <div
            className="flex flex-col gap-3 rounded-[2px] border border-dashed border-[var(--rule)] bg-[var(--surface-paper)] p-4 sm:flex-row sm:items-start"
            data-testid="supplier-upload-dropzone"
          >
            <FileUp aria-hidden className="h-6 w-6 shrink-0 text-[var(--ink-600)] sm:mt-0.5" />
            <div className="min-w-0 flex-1 space-y-2">
              <label htmlFor="supplier-upload-file" className="block font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Quotation document
              </label>
              <p className="text-[12px] leading-relaxed text-[var(--ink-600)]">
                Attach the quotation you want the buyer to receive. Accepted formats:{" "}
                <span className="font-mono text-[11px] text-[var(--ink-900)]">PDF, XLSX, XLS</span>.
                The buyer parses it on their side — nothing is published automatically.
              </p>
              <input
                ref={fileInputRef}
                id="supplier-upload-file"
                type="file"
                aria-label="Quotation file"
                accept={QUOTATION_ACCEPT_ATTR}
                onChange={onPick}
                data-testid="supplier-upload-file"
                className="block w-full text-[13px] text-[var(--ink-900)] file:mr-3 file:cursor-pointer file:rounded-[2px] file:border file:border-[var(--rule)] file:bg-[var(--surface-sunk)] file:px-3 file:py-1 file:font-mono file:text-[11px] file:uppercase file:tracking-[0.1em] file:text-[var(--ink-900)] hover:file:bg-[var(--surface-paper)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
              />
              {file && !typeError && (
                <p className="font-mono text-[11px] text-[var(--ink-600)]" data-testid="supplier-upload-selected">
                  Selected: <span className="text-[var(--ink-900)]">{file.name}</span> · {formatBytes(file.size)}
                </p>
              )}
              {typeError && (
                <p role="alert" className="text-[12px] text-[var(--flag-risk)]" data-testid="supplier-upload-type-error">
                  {typeError}
                </p>
              )}
            </div>
            <Button
              type="submit"
              size="sm"
              disabled={!file || up.isPending || !!typeError}
              data-testid="supplier-upload-submit"
              className="shrink-0 cursor-pointer disabled:cursor-not-allowed"
            >
              {up.isPending ? "Uploading…" : "Upload quotation"}
            </Button>
          </div>
        </form>
        {up.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(up.error, "Upload failed.")}</p>}
        {up.isSuccess && <p className="text-[13px]" role="status">Uploaded. The buyer can now review it.</p>}
        {list.isLoading ? <p className={muted}>Loading…</p>
          : list.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(list.error, "Could not load your quotations.")}</p>
          : (list.data ?? []).length === 0 ? <p className={muted}>No quotation uploaded yet.</p>
          : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]" data-testid="supplier-subs">
              {list.data!.map((s) => (
                <li key={s.id} className="flex justify-between py-1.5">
                  <span>{s.filename}</span>
                  <span className="text-[var(--ink-600)]">{s.parse_status.replaceAll("_", " ")} · {new Date(s.created_at).toLocaleString()}</span>
                </li>
              ))}
            </ul>
          )}
      </PanelBody>
    </Panel>
  );
}

function Commitments({ accessId, lines }: { accessId: string; lines: SupplierBoqLine[] }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["supplier-commit", accessId], queryFn: ({ signal }) => supplierPortal.commitments(accessId, signal) });
  const [boqId, setBoqId] = useState("");
  const [date, setDate] = useState("");
  const [weeks, setWeeks] = useState("");
  const save = useMutation({
    mutationFn: () => supplierPortal.commit(accessId, {
      boq_item_id: boqId, committed_delivery_date: date, lead_time_weeks: weeks === "" ? null : Number(weeks),
    }),
    onSuccess: () => { setBoqId(""); setDate(""); setWeeks(""); void qc.invalidateQueries({ queryKey: ["supplier-commit", accessId] }); },
  });
  const lineNo = (id: string) => lines.find((l) => l.id === id)?.line_no;
  return (
    <Panel>
      <PanelHeader label="DELIVERY COMMITMENTS" />
      <PanelBody className="space-y-3">
        <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <label className="flex flex-col gap-1 text-[12px]">BOQ line
            <select className={input} value={boqId} onChange={(e) => setBoqId(e.target.value)} data-testid="commit-line">
              <option value="">Select…</option>
              {lines.map((l) => <option key={l.id} value={l.id}>#{l.line_no} {(l.description ?? "").slice(0, 40)}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[12px]">Delivery date
            <input type="date" className={input} value={date} onChange={(e) => setDate(e.target.value)} data-testid="commit-date" />
          </label>
          <label className="flex flex-col gap-1 text-[12px]">Lead time (weeks)
            <input type="number" min={0} max={520} className={input + " w-28"} value={weeks} onChange={(e) => setWeeks(e.target.value)} />
          </label>
          <Button type="submit" size="sm" disabled={!boqId || !date || save.isPending} data-testid="commit-save">Save</Button>
        </form>
        {save.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(save.error, "Could not save the commitment.")}</p>}
        {list.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(list.error, "Could not load commitments.")}</p>
          : (list.data ?? []).length === 0 ? <p className={muted}>No delivery dates committed yet.</p>
          : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]">
              {list.data!.map((c) => (
                <li key={c.id} className="flex justify-between py-1.5">
                  <span>Line #{lineNo(c.boq_item_id) ?? "?"}</span>
                  <span className="tabular-nums">{c.committed_delivery_date}{c.lead_time_weeks != null ? ` · ${c.lead_time_weeks} wk` : ""}</span>
                </li>
              ))}
            </ul>
          )}
      </PanelBody>
    </Panel>
  );
}

function Messages({ accessId, lines }: { accessId: string; lines: SupplierBoqLine[] }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["supplier-msgs", accessId], queryFn: ({ signal }) => supplierPortal.messages(accessId, signal) });
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [boqId, setBoqId] = useState("");
  const [replies, setReplies] = useState<Record<string, string>>({});
  const refresh = () => void qc.invalidateQueries({ queryKey: ["supplier-msgs", accessId] });
  const ask = useMutation({
    mutationFn: () => supplierPortal.ask(accessId, { subject: subject.trim(), body: body.trim(), boq_item_id: boqId || null }),
    onSuccess: () => { setSubject(""); setBody(""); setBoqId(""); refresh(); },
  });
  const reply = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => supplierPortal.reply(id, text),
    onSuccess: (_d, v) => { setReplies((r) => ({ ...r, [v.id]: "" })); refresh(); },
  });
  return (
    <Panel>
      <PanelHeader label="CLARIFICATIONS & REQUESTS" />
      <PanelBody className="space-y-4">
        <form className="grid gap-2 md:grid-cols-[1fr_14rem]" onSubmit={(e) => { e.preventDefault(); ask.mutate(); }}>
          <input className={input} placeholder="Subject" aria-label="Subject" maxLength={200} value={subject}
            onChange={(e) => setSubject(e.target.value)} data-testid="ask-subject" />
          <select className={input} aria-label="About BOQ line" value={boqId} onChange={(e) => setBoqId(e.target.value)}>
            <option value="">Whole request</option>
            {lines.map((l) => <option key={l.id} value={l.id}>Line #{l.line_no}</option>)}
          </select>
          <textarea className={input + " md:col-span-2"} rows={3} placeholder="Your question to the buyer" aria-label="Question"
            maxLength={8000} value={body} onChange={(e) => setBody(e.target.value)} data-testid="ask-body" />
          <div><Button type="submit" size="sm" disabled={!subject.trim() || !body.trim() || ask.isPending} data-testid="ask-send">Send question</Button></div>
        </form>
        {(ask.isError || reply.isError) && (
          <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(ask.error ?? reply.error, "Could not send.")}</p>
        )}
        {list.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(list.error, "Could not load messages.")}</p>
          : (list.data ?? []).length === 0 ? <p className={muted}>No messages yet.</p>
          : (
            <ul className="space-y-3" data-testid="supplier-msgs">
              {list.data!.map((m) => (
                <li key={m.id} className="border-t border-[var(--rule)] pt-2 text-[13px]">
                  <div className="flex justify-between gap-3">
                    <span className="font-medium">{m.subject}</span>
                    <span className="text-[var(--ink-600)]">
                      {m.direction === "buyer_to_supplier" ? "From buyer" : "You asked"} · {m.kind.replaceAll("_", " ")} · {new Date(m.created_at).toLocaleDateString()}
                    </span>
                  </div>
                  <p className="whitespace-pre-wrap">{m.body}</p>
                  {m.response ? <p className="mt-1 border-l-2 border-[var(--rule)] pl-3 text-[var(--ink-600)]">Reply: {m.response}</p>
                    : m.direction === "buyer_to_supplier" && (
                      <form className="mt-1 flex gap-2" onSubmit={(e) => { e.preventDefault(); reply.mutate({ id: m.id, text: (replies[m.id] ?? "").trim() }); }}>
                        <input className={input} aria-label={`Reply to ${m.subject}`} value={replies[m.id] ?? ""}
                          onChange={(e) => setReplies((r) => ({ ...r, [m.id]: e.target.value }))} />
                        <Button type="submit" size="sm" variant="outline" disabled={!(replies[m.id] ?? "").trim() || reply.isPending}>Reply</Button>
                      </form>
                    )}
                </li>
              ))}
            </ul>
          )}
      </PanelBody>
    </Panel>
  );
}

function Feedback({ accessId }: { accessId: string }) {
  const q = useQuery({ queryKey: ["supplier-feedback", accessId], queryFn: ({ signal }) => supplierPortal.feedback(accessId, signal), retry: false });
  const notShared = q.error instanceof ApiError && q.error.status === 403;
  return (
    <Panel>
      <PanelHeader label="COMPLIANCE FEEDBACK" />
      <PanelBody>
        {q.isLoading ? <p className={muted}>Loading…</p>
          : notShared ? <p className={muted} data-testid="feedback-not-shared">The buyer has not shared compliance feedback for this request.</p>
          : q.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{apiMessage(q.error, "Could not load feedback.")}</p>
          : (q.data ?? []).length === 0 ? <p className={muted}>No compliance results on your quotation yet.</p>
          : (
            <table className="w-full text-left text-[13px]" data-testid="supplier-feedback">
              <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
                <tr><th className="py-1.5 pr-3">Your line</th><th className="pr-3">Attribute</th><th className="pr-3">Required</th>
                  <th className="pr-3">You quoted</th><th className="pr-3">Result</th><th>Reason</th></tr>
              </thead>
              <tbody>
                {q.data!.map((f, i) => (
                  <tr key={i} className="border-t border-[var(--rule)] align-top">
                    <td className="py-1.5 pr-3 tabular-nums">{f.quote_line_no}</td>
                    <td className="pr-3">{f.attribute}{f.mandatory ? " *" : ""}</td>
                    <td className="pr-3">{f.required_value}</td>
                    <td className="pr-3">{f.quoted_value ?? "not stated"}</td>
                    <td className="pr-3">{f.result.replaceAll("_", " ")}</td>
                    <td className="text-[var(--ink-600)]">{f.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </PanelBody>
    </Panel>
  );
}
