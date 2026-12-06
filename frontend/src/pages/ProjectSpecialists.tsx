import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  listBoqItems,
  listSpecialists,
  previewSpecialist,
  type SpecialistEnvelope,
  type SpecialistInfo,
} from "@/lib/api";

/** Specialists a buyer can run from the project page, read-only. Writing
 * (OCR) and supplier-scoped (pre-qualification) specialists are not offered
 * here: OCR changes documents, pre-qualification needs a supplier org and the
 * credentials table from migration 0013. */
const PROJECT_SPECIALISTS = ["semantic_speccheck", "match_reranker", "lead_time_prediction", "schedule_risk",
  "alternative_finder"];
const NEEDS_BOQ_LINE = new Set(["alternative_finder"]);

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 503) return "Needs database migration 20261207_0013, which is not applied yet.";
    if (err.status === 404) return "Project or specialist not found.";
    if (err.status === 403) return "Your role cannot run specialists on this project.";
  }
  return "The check could not be run.";
}

const list = (items: string[] | undefined, title: string, tone = "text-[var(--ink-700,var(--ink-900))]") =>
  items && items.length > 0 ? (
    <div>
      <div className="font-mono text-[11px] uppercase tracking-[0.12em] text-[var(--ink-600)]">{title}</div>
      <ul className={`list-disc pl-5 ${tone}`}>{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  ) : null;

function Result({ env }: { env: SpecialistEnvelope }) {
  const conf = env.confidence === null || env.confidence === undefined ? null : Number(env.confidence);
  const p = env.payload ?? {};
  const { assumptions, limitations, human_review_reasons, organization_id: _org, correlation_id: _c, handoffs: _h,
    ...data } = p as Record<string, unknown> & { assumptions?: string[]; limitations?: string[];
    human_review_reasons?: string[] };
  return (
    <div className="space-y-2 text-[13px]" data-testid={`specialist-result-${env.specialist}`}>
      <div>
        <span className="font-semibold capitalize">{env.status}</span>
        {conf !== null && !Number.isNaN(conf) && <> · confidence {conf.toFixed(2)}</>}
        {env.confidence_note && <span className="text-[var(--ink-600)]"> ({env.confidence_note})</span>}
        {env.human_escalation_required && <span className="ml-2 text-[var(--flag-risk)]">Human review required</span>}
      </div>
      {env.error && <p role="alert" className="text-[var(--flag-risk)]">{env.error.message}</p>}
      {list(human_review_reasons, "Why review", "text-[var(--flag-risk)]")}
      {list(env.warnings, "Warnings")}
      {list(env.unknowns.map((u) => `${u.field_name}: ${u.reason}`), "Unknown (not assumed)")}
      {list(assumptions, "Assumptions")}
      {list(limitations, "Limitations")}
      {env.evidence.length > 0 && (
        <div className="text-[var(--ink-600)]">Evidence: {env.evidence.length} reference(s) ·{" "}
          {env.evidence.slice(0, 5).map((e) => e.label ?? e.kind).join("; ")}</div>
      )}
      {Object.keys(data).length > 0 && (
        <details>
          <summary className="cursor-pointer text-[var(--ink-600)]">Result data</summary>
          <pre className="mt-1 max-h-80 overflow-auto rounded-[2px] border border-[var(--rule)] bg-[var(--surface-sunk)] p-3 text-[11px]">
            {JSON.stringify(data, null, 2)}
          </pre>
        </details>
      )}
      <p className="text-[12px] text-[var(--ink-600)]">{env.disclaimer}</p>
    </div>
  );
}

function SpecialistRow({ projectId, spec, boq }: {
  projectId: string; spec: SpecialistInfo; boq: { id: string; label: string }[];
}) {
  const [boqId, setBoqId] = useState("");
  const run = useMutation({
    mutationFn: () => previewSpecialist(projectId, spec.name, NEEDS_BOQ_LINE.has(spec.name) ? { boq_item_id: boqId } : {}),
  });
  const needsLine = NEEDS_BOQ_LINE.has(spec.name);
  return (
    <li className="space-y-2 border-t border-[var(--rule)] py-3 first:border-0" data-testid={`specialist-${spec.name}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <div className="text-[14px] font-medium">{spec.task}</div>
          <p className="text-[12px] text-[var(--ink-600)]">{spec.description}</p>
          <p className="text-[11px] text-[var(--ink-500,var(--ink-600))]">Method: {spec.method} · v{spec.version}{spec.local ? " · runs locally" : ""}</p>
        </div>
        <div className="flex items-center gap-2">
          {needsLine && (
            <select
              aria-label={`BOQ line for ${spec.task}`}
              value={boqId}
              onChange={(e) => setBoqId(e.target.value)}
              className="max-w-56 rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2 py-1.5 text-[12px]"
            >
              <option value="">Select BOQ line…</option>
              {boq.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
            </select>
          )}
          <Button size="sm" variant="outline" disabled={run.isPending || (needsLine && !boqId)}
            onClick={() => run.mutate()} data-testid={`specialist-run-${spec.name}`}>
            {run.isPending ? "Running…" : "Run check"}
          </Button>
        </div>
      </div>
      {run.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">{errorText(run.error)}</p>}
      {run.data && <Result env={run.data} />}
    </li>
  );
}

export default function ProjectSpecialists({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const specs = useQuery({ queryKey: ["specialists"], queryFn: ({ signal }) => listSpecialists(signal),
    enabled, staleTime: 5 * 60_000 });
  const boq = useQuery({ queryKey: ["project-boq-items", projectId], queryFn: ({ signal }) => listBoqItems(projectId, signal),
    enabled });
  const boqOptions = (boq.data ?? []).map((b) => ({
    id: b.id, label: `#${b.line_no} ${b.item_code ?? ""} ${(b.description ?? "").slice(0, 40)}`.trim(),
  }));
  const shown = (specs.data ?? []).filter((s) => PROJECT_SPECIALISTS.includes(s.name));

  return (
    <Panel>
      <PanelHeader label="SPECIALIST CHECKS" />
      <PanelBody>
        <p className="mb-3 text-[12px] text-[var(--ink-600)]">
          Read-only previews: nothing is saved, no supplier is awarded. Each result lists its evidence, unknowns and
          limits; decisions stay with a reviewer.
        </p>
        {specs.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
          : specs.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load specialists.</p>
          : shown.length === 0 ? <p className="text-[13px] text-[var(--ink-600)]">No project specialists available.</p>
          : <ul>{shown.map((s) => <SpecialistRow key={s.name} projectId={projectId} spec={s} boq={boqOptions} />)}</ul>}
      </PanelBody>
    </Panel>
  );
}
