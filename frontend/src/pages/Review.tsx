import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { ShieldCheck } from "lucide-react";

import EmptyState from "@/components/common/EmptyState";
import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  REVIEW_IDENTITY_WARNING,
  getRiskGraph,
  getScores,
  listProjects,
  listReviews,
  submitReview,
  type Project,
  type ReviewCreateBody,
  type ReviewCreateResponse,
  type ReviewListResponse,
  type ReviewRead,
  type RiskGraphResponse,
  type ScoresResponse,
  type SupplierRisks,
  type SupplierScore,
} from "@/lib/api";
import { eligibilityKind } from "@/pages/ProjectDetail";
import {
  Field,
  InlineError,
  InlineSuccess,
  Td,
  Th,
} from "@/pages/Projects";
import { formatDateTime, shortId } from "@/lib/format";

const REVIEWER_STORAGE_KEY = "procureai.reviewerName";
const DECISIONS: ReviewCreateBody["decision"][] = [
  "approved",
  "rejected",
  "needs_more_info",
];

const inputClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

export default function Review() {
  const projectsQuery = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });
  const projects = projectsQuery.data ?? [];

  // Allow the sidebar's "Review & Approval" link to pre-select the project.
  const [searchParams] = useSearchParams();
  const [projectId, setProjectId] = useState<string>(() => searchParams.get("project") ?? "");
  const [supplierId, setSupplierId] = useState<string>("");

  return (
    <div className="space-y-6">
      <PageHeader
        kicker="REVIEW & APPROVE"
        title="Human review queue"
        standfirst="Record approval, rejection or a needs-more-info decision per supplier. Nothing is approved automatically — mandatory failures are a hard gate, pending eligibility blocks approval, and supersessions preserve prior decisions."
      />

      {projectsQuery.isLoading ? (
        <p className="text-sm text-[var(--ink-600)]">Loading projects…</p>
      ) : projectsQuery.isError ? (
        <Panel>
          <PanelBody>
            <InlineError>
              Could not load projects —{" "}
              {projectsQuery.error instanceof Error
                ? projectsQuery.error.message
                : String(projectsQuery.error)}
            </InlineError>
          </PanelBody>
        </Panel>
      ) : projects.length === 0 ? (
        <div className="mx-auto max-w-2xl">
          <EmptyState
            icon={ShieldCheck}
            title="No projects yet"
            description="Create a project, upload documents and confirm matches before the review queue has anything to show."
          />
        </div>
      ) : (
        <>
          <Panel>
            <PanelHeader label="PROJECT" />
            <PanelBody>
              <div className="grid gap-3 md:grid-cols-[minmax(0,320px)_1fr]">
                <Field label="PROJECT" htmlFor="rev-project">
                  <select
                    id="rev-project"
                    value={projectId}
                    onChange={(e) => {
                      setProjectId(e.target.value);
                      setSupplierId("");
                    }}
                    className={inputClass}
                  >
                    <option value="">— select a project —</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </Field>
                {projectId && (
                  <div className="text-[12px] text-[var(--ink-600)]">
                    Jump to the{" "}
                    <Link
                      to={`/projects/${projectId}`}
                      className="underline underline-offset-2 hover:text-[var(--accent)]"
                    >
                      project hub
                    </Link>{" "}
                    to run SpecCheck, anomaly scan, or confirm matches first.
                  </div>
                )}
              </div>
            </PanelBody>
          </Panel>

          {projectId && (
            <ReviewProjectPanels
              projectId={projectId}
              supplierId={supplierId}
              onSupplierChange={setSupplierId}
            />
          )}
        </>
      )}
    </div>
  );
}

function ReviewProjectPanels({
  projectId,
  supplierId,
  onSupplierChange,
}: {
  projectId: string;
  supplierId: string;
  onSupplierChange: (id: string) => void;
}) {
  const queryClient = useQueryClient();
  const riskQuery = useQuery<RiskGraphResponse>({
    queryKey: ["project-riskgraph", projectId],
    queryFn: ({ signal }) => getRiskGraph(projectId, signal),
  });
  const scoresQuery = useQuery<ScoresResponse>({
    queryKey: ["project-scores", projectId],
    queryFn: ({ signal }) => getScores(projectId, signal),
  });
  const reviewsQuery = useQuery<ReviewListResponse>({
    queryKey: ["project-reviews", projectId],
    queryFn: ({ signal }) => listReviews(projectId, signal),
  });

  const suppliers = riskQuery.data?.suppliers ?? [];
  const supplier = suppliers.find((s) => s.supplier_id === supplierId);
  const score = scoresQuery.data?.suppliers.find((s) => s.supplier_id === supplierId);
  const currentReview = useMemo(
    () => reviewsQuery.data?.reviews.find((r) => r.supplier_id === supplierId),
    [reviewsQuery.data, supplierId],
  );

  const [reviewer, setReviewer] = useState<string>(() => {
    try {
      return localStorage.getItem(REVIEWER_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [rationale, setRationale] = useState<string>("");
  const [notes, setNotes] = useState<string>("");
  const [decision, setDecision] = useState<ReviewCreateBody["decision"]>("approved");
  const [actionError, setActionError] = useState<string | null>(null);
  const [gateDetail, setGateDetail] = useState<Record<string, unknown> | null>(null);
  const [lastSubmit, setLastSubmit] = useState<ReviewCreateResponse | null>(null);

  // Guide the buyer: default the decision to the supplier's eligibility so a
  // pending/ineligible supplier never silently starts on (and submits)
  // "approved" into the backend gate. Re-runs only when the selected supplier,
  // or its eligibility, changes — it never overrides a later manual choice on
  // the same supplier. The backend gate stays the authority on approval.
  const eligibilityStatus = supplier?.eligibility.status;
  useEffect(() => {
    if (!eligibilityStatus) return;
    setDecision(eligibilityStatus === "eligible" ? "approved" : "needs_more_info");
  }, [supplierId, eligibilityStatus]);
  const approvalBlocked = decision === "approved" && !!eligibilityStatus && eligibilityStatus !== "eligible";

  function persistReviewer(v: string) {
    setReviewer(v);
    try {
      if (v) localStorage.setItem(REVIEWER_STORAGE_KEY, v);
      else localStorage.removeItem(REVIEWER_STORAGE_KEY);
    } catch {
      /* non-fatal */
    }
  }

  const submitMutation = useMutation<ReviewCreateResponse, Error, ReviewCreateBody>({
    mutationFn: (body) => submitReview(projectId, supplierId, body),
    onSuccess: (res) => {
      setActionError(null);
      setGateDetail(null);
      setLastSubmit(res);
      setRationale("");
      setNotes("");
      void queryClient.invalidateQueries({ queryKey: ["project-reviews", projectId] });
    },
    onError: (err) => {
      setLastSubmit(null);
      if (err instanceof ApiError && err.status === 409) {
        const body = err.body as { detail?: Record<string, unknown> } | undefined;
        const detail =
          body && typeof body.detail === "object" && body.detail !== null
            ? (body.detail as Record<string, unknown>)
            : null;
        setGateDetail(detail);
        const code = (detail?.code as string | undefined) ?? "conflict";
        setActionError(
          `${err.status} · ${code} — ${err.message}`,
        );
      } else {
        setGateDetail(null);
        setActionError(
          err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
        );
      }
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!reviewer.trim()) {
      setActionError("Enter a reviewer name.");
      return;
    }
    if (!rationale.trim()) {
      setActionError("Rationale is required.");
      return;
    }
    setActionError(null);
    setGateDetail(null);
    setLastSubmit(null);
    submitMutation.mutate({
      decision,
      reviewer,
      rationale,
      notes: notes.trim() ? notes : null,
    });
  }

  return (
    <>
      <Panel>
        <PanelHeader
          label="SUPPLIER"
          meta={
            riskQuery.isFetching ? "SYNCING" : `${suppliers.length} AVAILABLE`
          }
        />
        <PanelBody>
          {riskQuery.isLoading ? (
            <p className="text-sm text-[var(--ink-600)]">Loading RiskGraph…</p>
          ) : riskQuery.isError ? (
            <InlineError>
              Could not load RiskGraph —{" "}
              {riskQuery.error instanceof Error
                ? riskQuery.error.message
                : String(riskQuery.error)}
            </InlineError>
          ) : suppliers.length === 0 ? (
            <EmptyState
              title="No suppliers yet for this project"
              description="Confirm matches on the project hub first — a supplier appears here only after the RiskGraph has rolled anything up for it."
            />
          ) : (
            <>
              <Field label="SUPPLIER" htmlFor="rev-supplier">
                <select
                  id="rev-supplier"
                  value={supplierId}
                  onChange={(e) => onSupplierChange(e.target.value)}
                  className={inputClass}
                >
                  <option value="">— select a supplier —</option>
                  {suppliers.map((s) => (
                    <option key={s.supplier_id} value={s.supplier_id}>
                      {s.supplier_name} · {s.eligibility.status}
                    </option>
                  ))}
                </select>
              </Field>
              {supplier && (
                <SupplierSummary supplier={supplier} score={score} />
              )}
            </>
          )}
        </PanelBody>
      </Panel>

      {supplier && (
        <Panel>
          <PanelHeader label="DECISION" />
          <PanelBody>
            <p className="mb-3 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]">
              {reviewsQuery.data?.identity_warning ?? REVIEW_IDENTITY_WARNING}
            </p>

            {currentReview && (
              <CurrentReview review={currentReview} />
            )}

            <form onSubmit={onSubmit} className="mt-4 space-y-3" noValidate>
              <div className="grid gap-3 md:grid-cols-[minmax(0,240px)_minmax(0,220px)]">
                <Field label="REVIEWER" htmlFor="rev-reviewer">
                  <input
                    id="rev-reviewer"
                    type="text"
                    value={reviewer}
                    onChange={(e) => persistReviewer(e.target.value)}
                    className={inputClass}
                    placeholder="your name"
                  />
                </Field>
                <Field label="DECISION" htmlFor="rev-decision">
                  <select
                    id="rev-decision"
                    value={decision}
                    onChange={(e) => setDecision(e.target.value as ReviewCreateBody["decision"])}
                    className={inputClass}
                  >
                    {DECISIONS.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
              {approvalBlocked && (
                <p
                  data-testid="approval-eligibility-warning"
                  className="border-l-2 border-[var(--flag-risk)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-700)]"
                >
                  This supplier is <span className="font-mono">{eligibilityStatus}</span>. Approval is
                  blocked until it is eligible and the server will reject it. Record{" "}
                  <span className="font-mono">rejected</span> or{" "}
                  <span className="font-mono">needs_more_info</span>, or resolve the eligibility
                  reasons shown above first.
                </p>
              )}
              <Field label="RATIONALE" htmlFor="rev-rationale">
                <textarea
                  id="rev-rationale"
                  value={rationale}
                  onChange={(e) => setRationale(e.target.value)}
                  rows={2}
                  className={inputClass}
                  placeholder="why this decision — required"
                />
              </Field>
              <Field label="NOTES" htmlFor="rev-notes">
                <textarea
                  id="rev-notes"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  rows={2}
                  className={inputClass}
                  placeholder="optional"
                />
              </Field>

              {actionError && (
                <InlineError>
                  {actionError}
                  {gateDetail && (
                    <GateDetail detail={gateDetail} />
                  )}
                </InlineError>
              )}
              {lastSubmit && !actionError && (
                <InlineSuccess>
                  Recorded — {lastSubmit.review.decision}
                  {lastSubmit.supersedes_previous_decision &&
                    " (supersedes previous decision; prior state kept in superseded_snapshots)."}
                </InlineSuccess>
              )}

              <Button type="submit" disabled={submitMutation.isPending}>
                {submitMutation.isPending ? "Submitting…" : "Record decision"}
              </Button>
            </form>
          </PanelBody>
        </Panel>
      )}
    </>
  );
}

function SupplierSummary({
  supplier,
  score,
}: {
  supplier: SupplierRisks;
  score: SupplierScore | undefined;
}) {
  return (
    <div className="mt-4 space-y-3" data-supplier-summary={supplier.supplier_id}>
      <div className="flex items-baseline justify-between">
        <div className="font-medium text-[var(--ink-900)]">{supplier.supplier_name}</div>
        <StatusPill kind={eligibilityKind(supplier.eligibility.status)}>
          {supplier.eligibility.status}
        </StatusPill>
      </div>
      {(supplier.eligibility.gate_reasons.length > 0 ||
        supplier.eligibility.pending_reasons.length > 0) && (
        <div className="grid gap-2 md:grid-cols-2 text-[12px]">
          {supplier.eligibility.gate_reasons.length > 0 && (
            <div className="border-l-2 border-[var(--flag-risk)] pl-3">
              <div className="mb-1 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
                gate reasons
              </div>
              <ul className="space-y-1 font-mono">
                {supplier.eligibility.gate_reasons.map((e, i) => (
                  <li key={i} className="text-[var(--ink-900)]">
                    {JSONLine(e)}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {supplier.eligibility.pending_reasons.length > 0 && (
            <div className="border-l-2 border-[var(--accent)] pl-3">
              <div className="mb-1 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
                pending reasons
              </div>
              <ul className="space-y-1 font-mono">
                {supplier.eligibility.pending_reasons.map((e, i) => (
                  <li key={i} className="text-[var(--ink-900)]">
                    {JSONLine(e)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {score && (
        <div className="grid gap-2 md:grid-cols-6 text-[12px]" data-testid="score-strip">
          {(["cost", "compliance", "delivery", "warranty", "risk"] as const).map((k) => (
            <div key={k} className="border border-[var(--rule)] px-2 py-1 text-center">
              <div className="font-sans text-[10px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                {k}
              </div>
              <div className="font-mono text-[13px] tabular-nums">
                {score[k].value ?? "—"}
              </div>
            </div>
          ))}
          <div className="border border-[var(--accent)] px-2 py-1 text-center">
            <div className="font-sans text-[10px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
              weighted
            </div>
            <div className="font-mono text-[13px] tabular-nums">
              {score.weighted_score ?? "—"}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function JSONLine(e: Record<string, unknown>): string {
  const attr = (e.attribute as string | undefined) ?? undefined;
  const line = (e.line_no as number | undefined) ?? undefined;
  const reason = (e.reason as string | undefined) ?? undefined;
  const parts: string[] = [];
  if (line !== undefined) parts.push(`line ${line}`);
  if (attr) parts.push(attr);
  if (reason) parts.push(reason);
  return parts.join(" · ") || JSON.stringify(e);
}

function CurrentReview({ review }: { review: ReviewRead }) {
  return (
    <div className="mb-3 border border-[var(--rule)] bg-[var(--surface-sunk)] p-3 text-[12px]">
      <div className="mb-1 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
        CURRENT DECISION
      </div>
      <div className="flex flex-wrap items-baseline gap-3">
        <StatusPill kind={decisionKind(review.decision)}>{review.decision}</StatusPill>
        <span className="font-mono text-[11px] text-[var(--ink-600)]">
          by {review.reviewer} · {formatDateTime(review.updated_at)}
        </span>
      </div>
      {review.rationale && (
        <div className="mt-1 text-[var(--ink-900)]">{review.rationale}</div>
      )}
      {review.superseded_snapshots.length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
            Superseded ({review.superseded_snapshots.length})
          </summary>
          <table className="mt-2 w-full border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-[var(--rule)] text-left">
                <Th>DECISION</Th>
                <Th>REVIEWER</Th>
                <Th>SUPERSEDED AT</Th>
                <Th>RATIONALE</Th>
              </tr>
            </thead>
            <tbody>
              {review.superseded_snapshots.map((s, i) => (
                <tr
                  key={i}
                  className="border-b border-[var(--rule)] last:border-b-0 align-top"
                >
                  <Td>{String(s.decision ?? "—")}</Td>
                  <Td>{String(s.reviewer ?? "—")}</Td>
                  <Td className="font-mono text-[11px]">
                    {s.superseded_at
                      ? formatDateTime(String(s.superseded_at))
                      : "—"}
                  </Td>
                  <Td className="text-[var(--ink-600)]">{String(s.rationale ?? "")}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
        id {shortId(review.id)}
        {!review.identity_verified && " · identity_verified=false"}
      </div>
    </div>
  );
}

function decisionKind(d: string) {
  if (d === "approved") return "ok" as const;
  if (d === "rejected") return "risk" as const;
  return "unknown" as const;
}

function GateDetail({ detail }: { detail: Record<string, unknown> }) {
  const code = (detail.code as string | undefined) ?? "conflict";
  const eligibility =
    (detail.supplier_eligibility as Record<string, unknown> | undefined) ?? null;
  const reasons = eligibility
    ? ((code === "ineligible_supplier"
        ? (eligibility.gate_reasons as Record<string, unknown>[])
        : (eligibility.pending_reasons as Record<string, unknown>[])) ?? [])
    : [];
  return (
    <div className="mt-2 text-[12px]" data-testid="gate-detail">
      <div className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--flag-risk)]">
        {code}
      </div>
      <ul className="mt-1 space-y-1 font-mono text-[11px] text-[var(--ink-900)]">
        {reasons.slice(0, 6).map((e, i) => (
          <li key={i}>{JSONLine(e)}</li>
        ))}
        {reasons.length > 6 && (
          <li className="text-[var(--ink-400)]">+{reasons.length - 6} more</li>
        )}
      </ul>
    </div>
  );
}
