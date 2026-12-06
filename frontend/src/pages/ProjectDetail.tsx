import { createContext, useContext, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams } from "react-router";
import { ArrowLeft, ArrowRight, Check, FileText, RefreshCw } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import EvidenceLink from "@/components/ui/evidence-link";
import EvidenceDialog, {
  type EvidenceViewerTarget,
} from "@/components/ui/evidence-dialog";
import ProjectSpecialists from "@/pages/ProjectSpecialists";
import ProjectSuppliers from "@/pages/ProjectSuppliers";
import ProjectSchedule from "@/pages/ProjectSchedule";
import { Figure, FigureRow } from "@/components/ui/figure";
import { PROJECT_SECTIONS } from "@/components/layout/Sidebar";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Field,
  Td,
  Th,
  InlineError,
  InlineSuccess,
  ErrorNotice,
} from "@/pages/Projects";
import {
  ANOMALY_DISCLAIMER,
  ApiError,
  DECISION_TRACE_DISCLAIMER,
  RISKGRAPH_DISCLAIMER,
  SIMILARITY_DISCLAIMER,
  SPECCHECK_DISCLAIMER,
  BIDLEVEL_DISCLAIMER,
  confirmMatch,
  deleteDocument,
  documentDownloadUrl,
  getBoqValidation,
  extractDocument,
  getBidLevel,
  getRiskGraph,
  getScores,
  getProjectEvaluationStatus,
  listAnomalyFlags,
  listBoqItems,
  listComplianceChecks,
  linkDocumentSupplier,
  listProjectDocuments,
  listProjectMatches,
  listProjects,
  listQuoteItems,
  listReviews,
  listSuppliers,
  overrideComplianceCheck,
  parseDocumentItems,
  rejectMatch,
  reviewAnomalyFlag,
  runAnomalyScan,
  runSpecCheck,
  type LinkSupplierResult,
  type Supplier,
  suggestMatches,
  uploadDocument,
  type AnomalyFlagListResult,
  type EvaluationStatusResult,
  type ReviewListResponse,
  type AnomalyFlagRead,
  type AnomalyScanResult,
  type BidLevelResponse,
  type BoqItemRead,
  type ComplianceCheckListResult,
  type ComplianceCheckRead,
  type ComplianceOverrideResponse,
  type ComplianceResult,
  type BoqItemValidation,
  type BoqValidation,
  type DocumentExtractResult,
  type DocumentSummary,
  type DocumentType,
  type ItemMatchRead,
  type MatchListResult,
  type ParseItemsResult,
  type Project,
  type QuoteItemRead,
  type RiskGraphResponse,
  type ScoresResponse,
  type SpecCheckResult,
  type SuggestMatchesResult,
} from "@/lib/api";
import type { StatusKind } from "@/components/ui/status-pill";
import {
  documentParseLabel,
  documentParseStatusToKind,
  formatAnomalyWarnings,
  formatBytes,
  formatDateTime,
  formatParseWarnings,
  formatSpecCheckWarnings,
  humanize,
  projectStatusToKind,
  shortId,
} from "@/lib/format";

const DOC_TYPES: { value: DocumentType; label: string }[] = [
  { value: "boq", label: "BOQ" },
  { value: "rfq", label: "RFQ" },
  { value: "quotation", label: "Quotation" },
  { value: "datasheet", label: "Datasheet" },
];
const MAX_SIZE_MB = 25;

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

export default function ProjectDetail() {
  const { id = "" } = useParams<{ id: string }>();
  const location = useLocation();
  const queryClient = useQueryClient();

  // When the sidebar navigates to /projects/:id#sec-<slug>, scroll the matching
  // wrapper into view once it's mounted. The timeout waits one tick for the
  // section's data query to resolve so the element exists before we scroll.
  useEffect(() => {
    if (!location.hash) return;
    const slug = location.hash.slice(1);
    const scroll = () => {
      const el = document.getElementById(slug);
      if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    const t = window.setTimeout(scroll, 120);
    return () => window.clearTimeout(t);
  }, [location.hash, location.key]);

  const projectsQuery = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });
  const project = projectsQuery.data?.find((p) => p.id === id);
  const projectKnown = projectsQuery.isSuccess && project !== undefined;
  const projectMissing = projectsQuery.isSuccess && project === undefined;

  const documentsQuery = useQuery<DocumentSummary[]>({
    queryKey: ["project-documents", id],
    queryFn: ({ signal }) => listProjectDocuments(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  // Root-level fetches so the evidence resolver (context) has what it needs
  // regardless of which section is rendered. Same query keys as the children
  // use → React Query deduplicates these calls.
  const rootBoqQuery = useQuery<BoqItemRead[]>({
    queryKey: ["project-boq-items", id],
    queryFn: ({ signal }) => listBoqItems(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  const rootQuoteQuery = useQuery<QuoteItemRead[]>({
    queryKey: ["project-quote-items", id],
    queryFn: ({ signal }) => listQuoteItems(id, signal),
    enabled: Boolean(id) && projectKnown,
  });

  // Same keys the SpecCheck / Anomaly sections use, so these are shared reads.
  const rootChecksQuery = useQuery<ComplianceCheckListResult>({
    queryKey: ["project-compliance-checks", id],
    queryFn: ({ signal }) => listComplianceChecks(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  const rootFlagsQuery = useQuery<AnomalyFlagListResult>({
    queryKey: ["project-anomaly-flags", id],
    queryFn: ({ signal }) => listAnomalyFlags(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  // Persisted per-check run status. Survives refresh / re-login because it
  // reads AgentRun rows, not transient component state. A zero-finding run
  // still produces status="completed" so the Evaluation Summary does not
  // keep showing "Not run yet" after a successful run.
  const evalStatusQuery = useQuery<EvaluationStatusResult>({
    queryKey: ["project-evaluation-status", id],
    queryFn: ({ signal }) => getProjectEvaluationStatus(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  const rootMatchesQuery = useQuery<MatchListResult>({
    queryKey: ["project-matches", id],
    queryFn: ({ signal }) => listProjectMatches(id, signal),
    enabled: Boolean(id) && projectKnown,
  });
  // Persisted decisions. Same key the Review page uses + invalidates on save,
  // so recording a decision there refreshes this tracker on return. Drives the
  // Decision stage from saved review rows — not project.status, not form state.
  const rootReviewsQuery = useQuery<ReviewListResponse>({
    queryKey: ["project-reviews", id],
    queryFn: ({ signal }) => listReviews(id, signal),
    enabled: Boolean(id) && projectKnown,
  });

  const rootBoqById = useMemo(() => {
    const m = new Map<string, BoqItemRead>();
    for (const b of rootBoqQuery.data ?? []) m.set(b.id, b);
    return m;
  }, [rootBoqQuery.data]);
  const rootQuoteById = useMemo(() => {
    const m = new Map<string, QuoteItemRead>();
    for (const q of rootQuoteQuery.data ?? []) m.set(q.id, q);
    return m;
  }, [rootQuoteQuery.data]);
  const rootDocumentsById = useMemo(() => {
    const m = new Map<string, DocumentSummary>();
    for (const d of documentsQuery.data ?? []) m.set(d.id, d);
    return m;
  }, [documentsQuery.data]);
  // Current supplier per quotation document — derived from the first quote
  // item found for that document. Supplier identity is stored on QuoteItem,
  // not Document, so this is the single source of truth. Documents with no
  // quote items (parse-items not yet run) resolve to null.
  const currentSupplierByDoc = useMemo(() => {
    const m = new Map<string, { id: string; name: string } | null>();
    for (const q of rootQuoteQuery.data ?? []) {
      if (m.has(q.source_document_id)) continue;
      m.set(
        q.source_document_id,
        q.supplier_id
          ? { id: q.supplier_id, name: q.supplier_name ?? q.supplier_id }
          : null,
      );
    }
    return m;
  }, [rootQuoteQuery.data]);

  // Parsed BOQ / quote items per source document. The backend's parse_status
  // only records whether EXTRACTION succeeded; it does not reflect whether
  // priced rows were produced. These counts come from the BoqItem /
  // QuoteItem tables, which are the single source of truth for "items
  // parsed from this document".
  const parsedItemCountByDoc = useMemo(() => {
    const m = new Map<string, number>();
    for (const b of rootBoqQuery.data ?? []) {
      m.set(b.source_document_id, (m.get(b.source_document_id) ?? 0) + 1);
    }
    for (const q of rootQuoteQuery.data ?? []) {
      m.set(q.source_document_id, (m.get(q.source_document_id) ?? 0) + 1);
    }
    return m;
  }, [rootBoqQuery.data, rootQuoteQuery.data]);

  const [viewerTarget, setViewerTarget] = useState<EvidenceViewerTarget | null>(null);
  const evidenceContextValue = useMemo<EvidenceContextValue>(
    () => ({
      resolve({ rowId, side, page, label }) {
        if (!rowId) return null;
        const row = side === "req" ? rootBoqById.get(rowId) : rootQuoteById.get(rowId);
        const documentId = row?.source_document_id;
        if (!documentId) return null;
        const doc = rootDocumentsById.get(documentId);
        if (!doc || !doc.filename.toLowerCase().endsWith(".pdf")) return null;
        return {
          projectId: id,
          documentId,
          filename: doc.filename,
          page: typeof page === "number" ? page : null,
          label,
          quote: row?.description ?? null,
        };
      },
      open(target) {
        setViewerTarget(target);
      },
    }),
    [id, rootBoqById, rootQuoteById, rootDocumentsById],
  );

  const [docType, setDocType] = useState<DocumentType>("boq");
  const [file, setFile] = useState<File | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const uploadMutation = useMutation({
    mutationFn: () => {
      if (!file) throw new Error("No file selected.");
      return uploadDocument({ project_id: id, type: docType, file });
    },
    onSuccess: () => {
      setFormError(null);
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
    },
    onError: (err: Error) => {
      setFormError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message);
    },
  });

  const [lastActionMsg, setLastActionMsg] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const extractMutation = useMutation<DocumentExtractResult, Error, string>({
    mutationFn: (documentId) => extractDocument(documentId),
    onSuccess: (res) => {
      setActionError(null);
      setLastActionMsg(
        res.extraction_error
          ? `Extraction failed — ${res.extraction_error}`
          : `Extracted ${res.page_count ?? 0} page${res.page_count === 1 ? "" : "s"} · ${res.chars_extracted ?? 0} chars.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const parseMutation = useMutation<ParseItemsResult, Error, string>({
    mutationFn: (documentId) => parseDocumentItems(documentId),
    onSuccess: (res) => {
      setActionError(null);
      if (res.items_count === 0) {
        // Extraction succeeded but no priced rows were produced — surface the
        // reason to the user instead of showing a bare "0 rows" success.
        const reasons = formatParseWarnings(res.doc_warnings);
        setLastActionMsg(
          reasons
            ? `Parsed 0 rows from ${res.document_type}. ${reasons}`
            : `Parsed 0 rows from ${res.document_type}. No BOQ rows were detected in the document.`,
        );
      } else {
        const suffix = formatParseWarnings(res.doc_warnings);
        setLastActionMsg(
          `Parsed ${res.items_count} row${res.items_count === 1 ? "" : "s"} from ${res.document_type}.`
          + (suffix ? ` ${suffix}` : ""),
        );
      }
      void queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-boq-items", id] });
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const deleteMutation = useMutation<void, Error, { id: string; filename: string }>({
    mutationFn: ({ id: documentId }) => deleteDocument(documentId),
    onSuccess: (_void, variables) => {
      setActionError(null);
      setLastActionMsg(`Deleted ${variables.filename}. Parsed items for this document are also removed.`);
      void queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-boq-items", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-quote-items", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-matches", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-compliance-checks", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-anomaly-flags", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-riskgraph", id] });
      void queryClient.invalidateQueries({ queryKey: ["project-scores", id] });
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!file) {
      setFormError("Choose a file to upload.");
      return;
    }
    if (file.size === 0) {
      setFormError("The selected file is empty.");
      return;
    }
    if (file.size > MAX_SIZE_MB * 1024 * 1024) {
      setFormError(`File exceeds the ${MAX_SIZE_MB} MB limit.`);
      return;
    }
    uploadMutation.mutate();
  }

  // --- Project meta states ---------------------------------------------------

  if (projectsQuery.isLoading) {
    return (
      <div className="space-y-6">
        <PageHeader kicker="PROJECT" title="Loading…" />
      </div>
    );
  }
  if (projectsQuery.isError) {
    return (
      <div className="space-y-6">
        <PageHeader kicker="PROJECT" title="Could not load project" />
        <Panel>
          <PanelBody>
            <ErrorNotice
              title="Projects list failed to load"
              detail={
                projectsQuery.error instanceof Error
                  ? projectsQuery.error.message
                  : String(projectsQuery.error)
              }
            />
          </PanelBody>
        </Panel>
      </div>
    );
  }
  if (projectMissing) {
    return (
      <div className="space-y-6">
        <PageHeader kicker="PROJECT" title="Project not found" />
        <Panel>
          <PanelBody>
            <EmptyState
              title={`No project with id ${shortId(id)}`}
              description="The project does not exist, or it was removed. Return to the list to pick another."
            />
            <div className="mt-4">
              <Link
                to="/projects"
                className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)] hover:text-[var(--accent)]"
              >
                <ArrowLeft className="h-3 w-3" /> ALL PROJECTS
              </Link>
            </div>
          </PanelBody>
        </Panel>
      </div>
    );
  }

  const documents = documentsQuery.data ?? [];
  const quoteItems = rootQuoteQuery.data;
  const quotingSuppliers = quoteItems
    ? new Set(quoteItems.map((q) => q.supplier_id ?? q.supplier_name).filter(Boolean)).size
    : undefined;
  const checks = rootChecksQuery.data?.checks;
  const failedChecks = checks?.filter((c) => c.effective_result === "non_compliant").length;
  const unverifiedChecks = checks?.filter((c) => c.effective_result === "unknown").length;
  const openFlags = rootFlagsQuery.data?.flags.filter((f) => f.status === "open").length;

  // Workflow stage and next action, derived from real data only. A stage is
  // "done" only when its evidence exists; nothing is assumed or auto-run.
  const hasDocs = documents.length > 0;
  const boqCount = rootBoqQuery.data?.length ?? 0;
  const quoteCount = quoteItems?.length ?? 0;
  const matchCount = rootMatchesQuery.data?.matches.length ?? 0;
  // Evaluated = both required evaluation agents have a persisted COMPLETED run
  // (SpecCheck + Price Anomaly), read from AgentRun status — NOT from how many
  // findings they produced. A completed zero-finding run still counts; a failed
  // or still-running agent does not. Mirrors the Evaluation Summary, which reads
  // the same AgentRun status rather than compliance/flag row counts.
  const evalStatus = evalStatusQuery.data;
  const evaluated =
    evalStatus?.speccheck?.status === "completed" &&
    evalStatus?.price_anomaly?.status === "completed";
  // Decision stage = the buyer has recorded a decision for any supplier in this
  // project (approved / rejected / needs_more_info), read from persisted Review
  // rows. "Decision recorded" is deliberately separate from "supplier approved"
  // (project.status): a rejected / needs_more_info decision completes the stage
  // without making the project look approved. Reviews are project-scoped, so no
  // other project's decision can complete it.
  const decisionRecorded = (rootReviewsQuery.data?.reviews?.length ?? 0) > 0;
  const quotationDocs = documents.filter((d) => d.type === "quotation");
  const unlinkedQuotations = quotationDocs.filter((d) => !currentSupplierByDoc.get(d.id)).length;
  const STAGES: { label: string; done: boolean; action: string; hash: string }[] = [
    { label: "Documents", done: hasDocs, action: "Upload the BOQ and the supplier quotations.", hash: "sec-requirements" },
    { label: "Requirements parsed", done: boqCount > 0, action: "Parse the BOQ to extract its requirement lines.", hash: "sec-requirements" },
    { label: "Quotations parsed", done: quoteCount > 0, action: "Parse the supplier quotations.", hash: "sec-requirements" },
    { label: "Suppliers linked", done: quoteCount > 0 && unlinkedQuotations === 0, action: "Link each quotation to its supplier.", hash: "sec-suppliers" },
    { label: "Matched", done: matchCount > 0, action: "Run matching to align quotations to the BOQ.", hash: "sec-evaluation" },
    { label: "Evaluated", done: evaluated, action: "Run the evaluation checks (compliance and price).", hash: "sec-evaluation" },
    { label: "Decision", done: decisionRecorded, action: "Review the findings and record the award decision.", hash: "sec-evaluation" },
  ];
  const doneStages = STAGES.filter((s) => s.done).length;
  const firstOpen = STAGES.find((s) => !s.done);
  // Loaded only once the reads the stages depend on have resolved.
  const stageLoaded = documentsQuery.data !== undefined && rootBoqQuery.data !== undefined &&
    rootQuoteQuery.data !== undefined && rootMatchesQuery.data !== undefined &&
    evalStatusQuery.data !== undefined && rootReviewsQuery.data !== undefined;
  const pending: { label: string; hash: string }[] = [
    ...(unlinkedQuotations ? [{ label: `${unlinkedQuotations} quotation${unlinkedQuotations === 1 ? "" : "s"} not linked to a supplier`, hash: "sec-suppliers" }] : []),
    ...(openFlags ? [{ label: `${openFlags} open price flag${openFlags === 1 ? "" : "s"}`, hash: "sec-anomalies" }] : []),
    ...(failedChecks ? [{ label: `${failedChecks} non-compliant attribute${failedChecks === 1 ? "" : "s"}`, hash: "sec-compliance" }] : []),
    ...(unverifiedChecks ? [{ label: `${unverifiedChecks} unverified attribute${unverifiedChecks === 1 ? "" : "s"}`, hash: "sec-compliance" }] : []),
  ];

  return (
    <EvidenceContext.Provider value={evidenceContextValue}>
    <div className="space-y-6">
      <div>
        <Link
          to="/projects"
          className="inline-flex items-center gap-1.5 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)] hover:text-[var(--accent)]"
        >
          <ArrowLeft className="h-3 w-3" /> ALL PROJECTS
        </Link>
      </div>
      <PageHeader
        title={project!.name}
        standfirst={project!.description ?? undefined}
        meta={
          <span className="inline-flex items-center gap-3">
            <StatusPill kind={projectStatusToKind(project!.status)}>{project!.status}</StatusPill>
            <span className="font-mono text-[11px] text-[var(--ink-600)] tabular-nums">
              ID {project!.display_id ?? shortId(id)} · UPDATED {formatDateTime(project!.updated_at)}
            </span>
          </span>
        }
      />

      <nav
        aria-label="Project sections"
        data-testid="project-section-nav"
        className="sticky top-0 z-10 -mx-4 border-b border-[var(--rule)] bg-[var(--surface-paper)] px-4 md:-mx-6 md:px-6 lg:-mx-8 lg:px-8"
      >
        <ul className="flex gap-1 overflow-x-auto py-2">
          {PROJECT_SECTIONS.map((sec) => {
            const active = location.hash === `#sec-${sec.slug}`;
            return (
              <li key={sec.slug} className="shrink-0">
                <Link
                  to={{ hash: `sec-${sec.slug}` }}
                  aria-current={active ? "location" : undefined}
                  className={cn(
                    "block rounded-[2px] px-2.5 py-1 text-[12px] whitespace-nowrap",
                    active
                      ? "bg-[var(--ink-900)] text-[var(--surface-panel)]"
                      : "text-[var(--ink-600)] hover:bg-[var(--surface-sunk)]",
                  )}
                >
                  {sec.label}
                </Link>
              </li>
            );
          })}
          <li className="shrink-0">
            <Link to={`/review?project=${id}`} className="block rounded-[2px] px-2.5 py-1 text-[12px] whitespace-nowrap text-[var(--ink-900)] underline decoration-[var(--accent)] underline-offset-4">
              Review & approve
            </Link>
          </li>
        </ul>
      </nav>

      <section id="sec-overview" aria-label="Overview" className="scroll-mt-14 space-y-5">
        <FigureRow cols={5}>
          <Figure label="Documents" value={documentsQuery.data ? documents.length : undefined}
            caption={documentsQuery.data ? `${quotationDocs.length} quotations` : undefined} />
          <Figure label="BOQ lines" value={rootBoqQuery.data?.length} caption="Parsed requirement rows" />
          <Figure label="Quoting suppliers" value={quotingSuppliers} caption={quoteItems ? `${quoteItems.length} quoted lines` : undefined} />
          <Figure label="Compliance" value={failedChecks}
            caption={checks ? (checks.length ? `non-compliant · ${unverifiedChecks} unverified of ${checks.length}` : "Not evaluated yet") : undefined} />
          <Figure label="Open price flags" value={openFlags} caption={rootFlagsQuery.data ? "Awaiting a reviewer" : undefined} />
        </FigureRow>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
          <Panel>
            <PanelHeader label="PROGRESS" meta={stageLoaded ? `${doneStages} OF ${STAGES.length} DONE` : undefined} />
            <PanelBody className="space-y-3">
              {!stageLoaded ? (
                <p className="text-[13px] text-[var(--ink-600)]">Reading project data…</p>
              ) : (
                <>
                  <div className="h-1.5 w-full overflow-hidden rounded-[2px] bg-[var(--surface-sunk)]" role="progressbar"
                    aria-valuenow={doneStages} aria-valuemin={0} aria-valuemax={STAGES.length}>
                    <div className="h-full bg-[var(--flag-ok)]" style={{ width: `${Math.round((doneStages / STAGES.length) * 100)}%` }} />
                  </div>
                  <ol className="space-y-1.5" data-testid="project-stages">
                    {STAGES.map((s) => {
                      const current = !s.done && s.label === firstOpen?.label;
                      return (
                        <li key={s.label} className="flex items-center gap-2 text-[13px]">
                          <span aria-hidden className={cn(
                            "inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border",
                            s.done ? "border-[var(--flag-ok)] bg-[var(--flag-ok)] text-[var(--surface-panel)]"
                              : current ? "border-[var(--accent)]" : "border-[var(--rule)]")}>
                            {s.done && <Check className="h-2.5 w-2.5" />}
                          </span>
                          <span className={s.done ? "text-[var(--ink-900)]" : current ? "font-medium text-[var(--ink-900)]" : "text-[var(--ink-400)]"}>
                            {s.label}
                          </span>
                        </li>
                      );
                    })}
                  </ol>
                </>
              )}
            </PanelBody>
          </Panel>

          <Panel>
            <PanelHeader label="NEXT ACTION" />
            <PanelBody className="space-y-3 text-[13px]">
              <div className="flex items-center gap-2">
                <span className="text-[var(--ink-400)]">Status</span>
                <StatusPill kind={projectStatusToKind(project!.status)}>{humanize(project!.status)}</StatusPill>
              </div>
              {stageLoaded && (
                firstOpen ? (
                  <>
                    <p className="leading-relaxed text-[var(--ink-900)]">{firstOpen.action}</p>
                    <Link to={{ hash: firstOpen.hash }} className="inline-flex items-center gap-1 text-[var(--ink-900)] underline decoration-[var(--accent)] underline-offset-4">
                      Go to {PROJECT_SECTIONS.find((p) => `sec-${p.slug}` === firstOpen.hash)?.label ?? "section"} <ArrowRight className="h-3.5 w-3.5" aria-hidden />
                    </Link>
                  </>
                ) : (
                  <p className="leading-relaxed text-[var(--ink-900)]">
                    Every stage is complete. Record the award decision in <Link to={`/review?project=${id}`} className="underline decoration-[var(--accent)] underline-offset-4">Review &amp; approve</Link>.
                  </p>
                )
              )}
            </PanelBody>
          </Panel>
        </div>

        <Panel>
          <PanelHeader label="PENDING ACTIONS" meta={stageLoaded ? `${pending.length}` : undefined} />
          <PanelBody className="p-0">
            {!stageLoaded ? (
              <p className="px-5 py-3 text-[13px] text-[var(--ink-600)]">Loading…</p>
            ) : pending.length === 0 ? (
              <p className="px-5 py-3 text-[13px] text-[var(--ink-600)]">Nothing needs your attention right now.</p>
            ) : (
              <ul className="divide-y divide-[var(--rule)]" data-testid="project-pending">
                {pending.map((a) => (
                  <li key={a.label} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[13px]">
                    <span className="text-[var(--ink-900)]">{a.label}</span>
                    <Link to={{ hash: a.hash }} className="shrink-0 text-[12px] text-[var(--ink-600)] underline-offset-4 hover:underline">Open</Link>
                  </li>
                ))}
              </ul>
            )}
          </PanelBody>
        </Panel>
      </section>

      <section id="sec-requirements" className="scroll-mt-14 space-y-6">
        <GroupHeader title="Requirements & documents" blurb="The BOQ and its requirement lines, the supplier quotations, and the attribute evidence used to check them. Upload and parse files here." />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader
            label="DOCUMENTS"
            meta={
              documentsQuery.isFetching
                ? "SYNCING"
                : `${documents.length} FILE${documents.length === 1 ? "" : "S"}`
            }
          />
          <PanelBody className="p-0">
            {documentsQuery.isLoading ? (
              <p className="px-5 py-10 text-sm text-[var(--ink-600)]">Loading documents…</p>
            ) : documentsQuery.isError ? (
              <ErrorNotice
                title="Could not load documents"
                detail={
                  documentsQuery.error instanceof Error
                    ? documentsQuery.error.message
                    : String(documentsQuery.error)
                }
              />
            ) : documents.length === 0 ? (
              <div className="px-5">
                <EmptyState
                  icon={FileText}
                  title="No documents yet"
                  description="Upload the first BOQ, RFQ, quotation or datasheet with the form on the right. Nothing is fabricated — rows appear only after the backend confirms the write."
                />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <DocumentTable
                  documents={documents}
                  currentSupplierByDoc={currentSupplierByDoc}
                  parsedItemCountByDoc={parsedItemCountByDoc}
                  projectId={id}
                  busyId={
                    extractMutation.isPending ? extractMutation.variables ?? null
                    : parseMutation.isPending ? parseMutation.variables ?? null
                    : deleteMutation.isPending ? deleteMutation.variables?.id ?? null
                    : null
                  }
                  onExtract={(docId) => {
                    setLastActionMsg(null);
                    setActionError(null);
                    extractMutation.mutate(docId);
                  }}
                  onParse={(docId) => {
                    setLastActionMsg(null);
                    setActionError(null);
                    parseMutation.mutate(docId);
                  }}
                  onDelete={(doc) => {
                    const ok = window.confirm(
                      `Delete "${doc.filename}"?\n\n` +
                      "This removes the stored file AND any BOQ / quote items, matches, " +
                      "compliance checks and anomaly flags derived from it. " +
                      "Reviewer decisions on suppliers are kept.\n\n" +
                      "This cannot be undone."
                    );
                    if (!ok) return;
                    setLastActionMsg(null);
                    setActionError(null);
                    deleteMutation.mutate({ id: doc.id, filename: doc.filename });
                  }}
                />
              </div>
            )}
            {(lastActionMsg || actionError) && (
              <div className="border-t border-[var(--rule)] px-5 py-3">
                {actionError ? (
                  <InlineError>{actionError}</InlineError>
                ) : (
                  <InlineSuccess>{lastActionMsg}</InlineSuccess>
                )}
              </div>
            )}
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader label="UPLOAD DOCUMENT" />
          <PanelBody>
            <form onSubmit={handleUpload} className="space-y-4" noValidate>
              <Field label="DOCUMENT TYPE" htmlFor="pd-doc-type" required>
                <select
                  id="pd-doc-type"
                  value={docType}
                  onChange={(e) => setDocType(e.target.value as DocumentType)}
                  className={fieldClass}
                  disabled={uploadMutation.isPending}
                >
                  {DOC_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="FILE" htmlFor="pd-doc-file" required>
                <input
                  id="pd-doc-file"
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.xlsx,.xls,.csv,.docx"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className={fieldClass}
                  disabled={uploadMutation.isPending}
                />
                {file && (
                  <p className="font-mono text-[11px] text-[var(--ink-400)]">
                    {file.name} · {formatBytes(file.size)}
                  </p>
                )}
                <p className="text-[11px] text-[var(--ink-400)]">
                  Allowed: PDF, XLSX, XLS, CSV, DOCX, DOC. Max {MAX_SIZE_MB} MB.
                </p>
              </Field>

              {formError && <InlineError>{formError}</InlineError>}
              {uploadMutation.isSuccess && !formError && (
                <InlineSuccess>Upload complete. Extraction is pending.</InlineSuccess>
              )}

              <Button type="submit" disabled={uploadMutation.isPending}>
                {uploadMutation.isPending ? "Uploading…" : "Upload"}
              </Button>
            </form>
          </PanelBody>
        </Panel>
      </div>

        <ItemsSection projectId={id} enabled={projectKnown} />
        <BoqValidationPanel projectId={id} enabled={projectKnown} />
        <AttributeSeedSection projectId={id} enabled={projectKnown} />
      </section>

      <section id="sec-suppliers" className="scroll-mt-14 space-y-6">
        <GroupHeader title="Suppliers & quotations" blurb="The suppliers invited to this project, the quotations they submitted, and the side-by-side commercial comparison. Clarifications and delivery commitments live here too." />
        <ProjectSuppliers projectId={id} enabled={projectKnown} />
        <BidLevelSection projectId={id} enabled={projectKnown} />
        <ProjectSchedule projectId={id} enabled={projectKnown} />
      </section>

      <section id="sec-evaluation" className="scroll-mt-14 space-y-6">
        <GroupHeader title="Evaluation & decision" blurb="Specification matching, compliance findings, price anomalies, risk and the supporting evidence that feed the final human decision. Nothing is approved automatically." />
        <EvaluationSummary
          loaded={stageLoaded && checks !== undefined && rootFlagsQuery.data !== undefined && evalStatusQuery.data !== undefined}
          matchCount={matchCount}
          specCheckStatus={evalStatusQuery.data?.speccheck ?? null}
          anomalyStatus={evalStatusQuery.data?.price_anomaly ?? null}
          failedChecks={failedChecks ?? 0}
          unverifiedChecks={unverifiedChecks ?? 0}
          openFlags={openFlags ?? 0}
          projectId={id}
        />
        <div id="sec-matching" className="scroll-mt-14"><MatchingSection projectId={id} enabled={projectKnown} /></div>
        <ProjectSpecialists projectId={id} enabled={projectKnown} />
        <div id="sec-compliance" className="scroll-mt-14"><SpecCheckSection projectId={id} enabled={projectKnown} /></div>
        <div id="sec-anomalies" className="scroll-mt-14"><AnomalySection projectId={id} enabled={projectKnown} /></div>
        <RiskGraphSection projectId={id} enabled={projectKnown} />
        <DecisionTraceSection projectId={id} enabled={projectKnown} />
        <Panel>
          <PanelHeader label="PROCUREMENT REPORT" />
          <PanelBody className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-[13px] leading-relaxed text-[var(--ink-600)]">
              A single evidence-backed report of this project's evaluation — technical, commercial, compliance, risk, scores and human-review status — generated from the persisted results.
            </p>
            <Link
              to={`/projects/${id}/report`}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-[2px] border border-[var(--rule)] px-3 py-2 text-[13px] font-medium text-[var(--ink-900)] hover:bg-[var(--surface-sunk)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:ring-offset-2"
            >
              Generate report <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </PanelBody>
        </Panel>
        <Panel>
          <PanelHeader label="HUMAN DECISION" />
          <PanelBody className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-[13px] leading-relaxed text-[var(--ink-600)]">
              The system never awards a supplier. Record the decision, with its reason, in the review workspace.
            </p>
            <Link
              to={`/review?project=${id}`}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-[2px] bg-[var(--accent)] px-3 py-2 text-[13px] font-medium text-[var(--accent-contrast)] hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:ring-offset-2"
            >
              Review &amp; approve <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </PanelBody>
        </Panel>
      </section>
    </div>
    <EvidenceDialog target={viewerTarget} onClose={() => setViewerTarget(null)} />
    </EvidenceContext.Provider>
  );
}

// ============================================================================
// SpecCheck preparation — attribute-seed entry point.
//
// The JSON file-upload controls have been withdrawn from the buyer/supplier
// UI (admin-only API now). A structured in-page editor is scheduled next;
// until that lands, the panel explains what SpecCheck will say when no
// requirements are seeded and how to proceed.
// ============================================================================

// eslint-disable-next-line @typescript-eslint/no-unused-vars
function AttributeSeedSection({ projectId: _projectId, enabled: _enabled }: { projectId: string; enabled: boolean }) {
  return (
    <Panel>
      <PanelHeader label="SPECCHECK PREPARATION" />
      <PanelBody>
        <p
          className="mb-3 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          data-testid="attribute-seed-placeholder"
        >
          A guided editor for BOQ requirements and supplier evidence is in
          preparation. Until it lands, SpecCheck will correctly report
          <span className="font-mono"> no_requirements_for_boq_line </span>
          warnings for every BOQ line that has no seeded requirement — nothing
          is silently treated as compliant.
        </p>
        <ul className="list-disc space-y-1 pl-5 text-[13px] text-[var(--ink-700)]">
          <li>Every supplier's eligibility stays <span className="font-mono">"pending"</span> with reason <span className="font-mono">"no_mandatory_attributes_seeded"</span> until at least one mandatory attribute is seeded on every BOQ line.</li>
          <li>Decision approval is refused while attributes remain unseeded.</li>
          <li>Manual JSON upload is no longer available to ordinary users. If seeding is urgent on this project, ask a Platform Admin.</li>
        </ul>
      </PanelBody>
    </Panel>
  );
}


// A workspace group heading: names one of the four primary project areas.
function GroupHeader({ title, blurb }: { title: string; blurb: string }) {
  return (
    <div className="border-b border-[var(--rule)] pb-2.5">
      <h2 className="font-serif text-[22px] font-medium leading-tight text-[var(--ink-900)]">{title}</h2>
      <p className="mt-1 max-w-3xl text-[13px] leading-[1.5] text-[var(--ink-600)]">{blurb}</p>
    </div>
  );
}

/** Plain-language consolidation of what the evaluation services have and have
 *  not produced. It never treats missing results as a pass: a service that was
 *  not run reads "not run yet", not "compliant". */
function EvaluationSummary({
  loaded, matchCount, specCheckStatus, anomalyStatus, failedChecks, unverifiedChecks, openFlags, projectId,
}: {
  loaded: boolean;
  matchCount: number;
  specCheckStatus: { status: string; finished_at: string | null; error_code: string | null } | null;
  anomalyStatus: { status: string; finished_at: string | null; error_code: string | null } | null;
  failedChecks: number;
  unverifiedChecks: number;
  openFlags: number;
  projectId: string;
}) {
  // A persisted AgentRun row is authoritative: completed means the check
  // actually ran, regardless of how many downstream rows it produced.
  // Failed means the run raised — reviewers must retry. Zero findings on a
  // completed run is still COMPLETED; the panel text shows that it is not
  // interpreted as compliance.
  type Status = { kind: "ok" | "review" | "unknown" | "neutral" | "risk"; text: string };
  const state = (
    s: { status: string; finished_at: string | null } | null,
    bad: number,
    unknown = 0,
  ): Status =>
    s === null ? { kind: "neutral", text: "Not run yet" }
      : s.status === "failed" ? { kind: "risk", text: "Failed — retry" }
      : s.status === "completed"
        ? bad > 0 ? { kind: "review", text: `Completed — ${bad} to review` }
        : unknown > 0 ? { kind: "unknown", text: `Completed — ${unknown} unverified` }
        : { kind: "ok", text: "Completed — no findings" }
      : { kind: "neutral", text: "Running…" };
  const rows = [
    { label: "Specification matching", ...( matchCount > 0 ? { kind: "ok" as const, text: `${matchCount} matched` } : { kind: "neutral" as const, text: "Not run yet" }), hash: "sec-matching" },
    { label: "Compliance (SpecCheck)", ...state(specCheckStatus, failedChecks, unverifiedChecks), hash: "sec-compliance" },
    { label: "Price anomalies", ...state(anomalyStatus, openFlags), hash: "sec-anomalies" },
  ];
  return (
    <Panel>
      <PanelHeader label="EVALUATION SUMMARY" meta={loaded ? undefined : "LOADING"} />
      <PanelBody className="p-0">
        {!loaded ? (
          <p className="px-5 py-3 text-[13px] text-[var(--ink-600)]">Reading evaluation results…</p>
        ) : (
          <ul className="divide-y divide-[var(--rule)]">
            {rows.map((r) => (
              <li key={r.label} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[13px]">
                <Link
                  to={`/projects/${projectId}#${r.hash}`}
                  className="text-[var(--ink-900)] underline decoration-[var(--rule)] decoration-1 underline-offset-4 hover:decoration-[var(--accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                >
                  {r.label}
                </Link>
                <StatusPill kind={r.kind}>{r.text}</StatusPill>
              </li>
            ))}
          </ul>
        )}
        <p className="border-t border-[var(--rule)] px-5 py-2.5 text-[12px] text-[var(--ink-400)]">
          Results below are produced by the project's own checks; run each from its panel. A check that has not run is shown as pending, never as compliant.{" "}
          <Link to={`/review?project=${projectId}`} className="underline underline-offset-4">Go to review</Link> to record the decision.
        </p>
      </PanelBody>
    </Panel>
  );
}

// ============================================================================
// BOQ validation (B04) — automated extraction checks over the parsed lines.
// Highlights only lines needing attention; clean lines are auto-accepted.
// Computed on read — nothing is written, nothing is auto-resolved.
// ============================================================================

const BOQ_CONFIDENCE_KIND: Record<BoqItemValidation["confidence"], StatusKind> = {
  high: "ok",
  medium: "review",
  low: "risk",
};

export function BoqValidationPanel({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const query = useQuery<BoqValidation>({
    queryKey: ["boq-validation", projectId],
    queryFn: ({ signal }) => getBoqValidation(projectId, signal),
    enabled,
  });

  const review = (query.data?.items ?? []).filter((i) => i.status === "review");

  return (
    <Panel>
      <PanelHeader
        label="EXTRACTION REVIEW"
        meta={query.data ? `${query.data.needs_review} TO REVIEW` : query.isFetching ? "SYNCING" : undefined}
      />
      <PanelBody className="space-y-4">
        <p className="text-[12px] leading-relaxed text-[var(--ink-600)]">
          Automated checks on the extracted BOQ. Clean lines with source evidence are auto-accepted; every line with a finding is routed here for your review. Nothing is invented and no conflict is resolved automatically.
        </p>
        {query.isLoading ? (
          <p className="text-[13px] text-[var(--ink-600)]">Running validation…</p>
        ) : query.isError ? (
          <ErrorNotice
            title="Could not load BOQ validation"
            detail={query.error instanceof Error ? query.error.message : String(query.error)}
          />
        ) : !query.data || query.data.total_items === 0 ? (
          <EmptyState
            title="No BOQ lines to validate"
            description="Parse a BOQ document above. Validation runs automatically on the parsed lines — nothing is fabricated."
          />
        ) : (
          <>
            <div className="flex flex-wrap gap-5 text-[13px]">
              <Figure label="BOQ lines" value={query.data.total_items} />
              <Figure label="Auto-accepted" value={query.data.auto_accepted} caption="clean, with evidence" />
              <Figure label="Need review" value={query.data.needs_review} caption="flagged below" />
            </div>
            {review.length === 0 ? (
              <p className="text-[13px] text-[var(--flag-ok)]">
                All {query.data.total_items} line{query.data.total_items === 1 ? "" : "s"} passed automated checks and were auto-accepted.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px] table-fixed">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th className="w-[6%]">LINE</Th>
                      <Th className="w-[30%]">EXTRACTED ITEM</Th>
                      <Th className="w-[12%]">CONFIDENCE</Th>
                      <Th>FINDINGS</Th>
                      <Th className="w-[14%] text-right">SOURCE</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {review.map((it) => (
                      <tr
                        key={it.boq_item_id}
                        className="border-b border-[var(--rule)] last:border-b-0 align-top"
                        data-testid={`boq-review-${it.line_no}`}
                      >
                        <Td className="font-mono tabular-nums text-[var(--ink-600)]">{it.line_no}</Td>
                        <Td>
                          <div className="font-medium text-[var(--ink-900)]">{it.item_code ?? "—"}</div>
                          <div className="text-[12px] text-[var(--ink-600)] truncate" title={it.description ?? undefined}>
                            {it.description ?? "(no description extracted)"}
                          </div>
                        </Td>
                        <Td>
                          <StatusPill kind={BOQ_CONFIDENCE_KIND[it.confidence]}>{it.confidence}</StatusPill>
                        </Td>
                        <Td>
                          <ul className="space-y-1">
                            {it.findings.map((f, idx) => (
                              <li key={idx} className="flex items-start gap-1.5">
                                <span
                                  className={cn(
                                    "mt-[3px] inline-block h-1.5 w-1.5 shrink-0 rounded-full",
                                    f.severity === "blocking" ? "bg-[var(--flag-risk)]" : "bg-[var(--flag-review)]",
                                  )}
                                  aria-hidden
                                />
                                <span className="text-[var(--ink-900)]">
                                  {f.message}
                                  <span className="ml-1 font-mono text-[11px] uppercase text-[var(--ink-400)]">{f.severity}</span>
                                </span>
                              </li>
                            ))}
                          </ul>
                        </Td>
                        <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                          {it.has_source_evidence
                            ? `p.${it.source_page ?? "?"}${it.source_line != null ? ` · l.${it.source_line}` : ""}`
                            : <span className="text-[var(--flag-review)]">no evidence</span>}
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </PanelBody>
    </Panel>
  );
}

// ============================================================================
// Items (BOQ + Quotation) — read-only view of what the parser produced.
// ============================================================================

function ItemsSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const boqQuery = useQuery<BoqItemRead[]>({
    queryKey: ["project-boq-items", projectId],
    queryFn: ({ signal }) => listBoqItems(projectId, signal),
    enabled,
  });
  const quoteQuery = useQuery<QuoteItemRead[]>({
    queryKey: ["project-quote-items", projectId],
    queryFn: ({ signal }) => listQuoteItems(projectId, signal),
    enabled,
  });

  const quotesBySupplier = useMemo(() => {
    const grouped = new Map<string, { name: string; items: QuoteItemRead[] }>();
    for (const q of quoteQuery.data ?? []) {
      const key = q.supplier_id ?? "__unlinked__";
      const name = q.supplier_name ?? "Unlinked supplier";
      if (!grouped.has(key)) grouped.set(key, { name, items: [] });
      grouped.get(key)!.items.push(q);
    }
    return Array.from(grouped.values()).sort((a, b) => a.name.localeCompare(b.name));
  }, [quoteQuery.data]);

  return (
    <div className="space-y-6">
      <Panel>
        <PanelHeader
          label="BOQ ITEMS"
          meta={
            boqQuery.isFetching
              ? "SYNCING"
              : `${boqQuery.data?.length ?? 0} LINE${(boqQuery.data?.length ?? 0) === 1 ? "" : "S"}`
          }
        />
        <PanelBody className="p-0">
          {boqQuery.isLoading ? (
            <p className="px-5 py-10 text-sm text-[var(--ink-600)]">Loading BOQ…</p>
          ) : boqQuery.isError ? (
            <ErrorNotice
              title="Could not load BOQ items"
              detail={boqQuery.error instanceof Error ? boqQuery.error.message : String(boqQuery.error)}
            />
          ) : (boqQuery.data?.length ?? 0) === 0 ? (
            <div className="px-5">
              <EmptyState
                title="No BOQ lines yet"
                description="Upload a BOQ document and run Extract then Parse items on the Documents panel above. Rows appear only after the parser confirms them — nothing is fabricated."
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <BoqItemsTable items={boqQuery.data ?? []} />
            </div>
          )}
        </PanelBody>
      </Panel>

      <Panel>
        <PanelHeader
          label="QUOTATION ITEMS"
          meta={
            quoteQuery.isFetching
              ? "SYNCING"
              : `${quoteQuery.data?.length ?? 0} LINE${(quoteQuery.data?.length ?? 0) === 1 ? "" : "S"}`
          }
        />
        <PanelBody className="p-0">
          {quoteQuery.isLoading ? (
            <p className="px-5 py-10 text-sm text-[var(--ink-600)]">Loading quotations…</p>
          ) : quoteQuery.isError ? (
            <ErrorNotice
              title="Could not load quote items"
              detail={quoteQuery.error instanceof Error ? quoteQuery.error.message : String(quoteQuery.error)}
            />
          ) : (quoteQuery.data?.length ?? 0) === 0 ? (
            <div className="px-5">
              <EmptyState
                title="No quotation lines yet"
                description="Upload a quotation document and run Extract then Parse items. Supplier linking happens automatically where the quotation header names a known supplier."
              />
            </div>
          ) : (
            <div className="divide-y divide-[var(--rule)]">
              {quotesBySupplier.map((group) => (
                <div key={group.name} className="px-5 py-3">
                  <div className="mb-2 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
                    {group.name}
                  </div>
                  <div className="overflow-x-auto">
                    <QuoteItemsTable items={group.items} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}

function BoqItemsTable({ items }: { items: BoqItemRead[] }) {
  return (
    <table className="w-full min-w-[720px] border-collapse text-[13px] table-fixed">
      <thead>
        <tr className="border-b border-[var(--rule)] text-left">
          <Th className="w-[6%]">#</Th>
          <Th className="w-[14%]">CODE</Th>
          <Th>DESCRIPTION</Th>
          <Th className="w-[12%] text-right">QTY</Th>
          <Th className="w-[8%]">UNIT</Th>
        </tr>
      </thead>
      <tbody>
        {items.map((i) => (
          <tr key={i.id} className="border-b border-[var(--rule)] last:border-b-0">
            <Td className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{i.line_no}</Td>
            <Td className="font-mono text-[12px] text-[var(--ink-600)] truncate" title={i.item_code ?? undefined}>
              {i.item_code ?? "—"}
            </Td>
            <Td>
              <div className="text-[var(--ink-900)] truncate" title={i.description ?? undefined}>
                {i.description ?? "—"}
              </div>
              {(i.warnings?.length ?? 0) > 0 && (
                <div className="mt-1 font-mono text-[11px] text-[var(--flag-risk)]">
                  {i.warnings!.join(" · ")}
                </div>
              )}
            </Td>
            <Td className="text-right font-mono text-[12px] tabular-nums">{i.quantity ?? "—"}</Td>
            <Td className="font-mono text-[12px] text-[var(--ink-600)] truncate">{i.unit ?? "—"}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function QuoteItemsTable({ items }: { items: QuoteItemRead[] }) {
  return (
    <table className="w-full min-w-[760px] border-collapse text-[13px] table-fixed">
      <thead>
        <tr className="border-b border-[var(--rule)] text-left">
          <Th className="w-[5%]">#</Th>
          <Th>DESCRIPTION</Th>
          <Th className="w-[14%] text-right">QTY</Th>
          <Th className="w-[14%] text-right">UNIT PRICE</Th>
          <Th className="w-[7%]">CCY</Th>
        </tr>
      </thead>
      <tbody>
        {items.map((q) => (
          <tr key={q.id} className="border-b border-[var(--rule)] last:border-b-0">
            <Td className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">{q.line_no}</Td>
            <Td>
              <div className="text-[var(--ink-900)] truncate" title={q.description ?? undefined}>
                {q.description ?? "—"}
              </div>
              {(q.warnings?.length ?? 0) > 0 && (
                <div className="mt-1 font-mono text-[11px] text-[var(--flag-risk)]">
                  {q.warnings!.join(" · ")}
                </div>
              )}
            </Td>
            <Td className="text-right font-mono text-[12px] tabular-nums">
              {q.quantity ?? "—"} {q.unit ?? ""}
            </Td>
            <Td className="text-right font-mono text-[12px] tabular-nums">{q.unit_price ?? "—"}</Td>
            <Td className="font-mono text-[12px] text-[var(--ink-600)] truncate">{q.currency ?? "—"}</Td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// ============================================================================
// Matching — suggested / confirmed / rejected; never implies compliance.
// ============================================================================

const REVIEWER_STORAGE_KEY = "procureai.reviewerName";

function matchStatusKind(status: string): StatusKind {
  if (status === "confirmed") return "ok";
  if (status === "rejected") return "risk";
  return "unknown"; // suggested
}

function complianceKind(result: string): StatusKind {
  if (result === "compliant") return "ok";
  if (result === "non_compliant") return "risk";
  return "unknown"; // unknown — never silently "ok"
}

export function eligibilityKind(status: string): StatusKind {
  if (status === "eligible") return "ok";
  if (status === "ineligible") return "risk";
  return "unknown"; // pending — never silently "ok"
}

function anomalyStatusKind(s: string): StatusKind {
  if (s === "reviewed_ok") return "ok";
  if (s === "reviewed_issue" || s === "open") return "risk";
  return "unknown";
}

function evidenceRefLabel(
  ref: Record<string, unknown> | null,
  side: "req" | "quo",
): string | null {
  if (!ref) return null;
  const page = ref.page_no ?? ref.boq_line_no;
  const line = ref.line_no ?? ref.quote_line_no;
  // Quote-side evidence always points into a supplier quotation (or RFQ)
  // PDF — the quote_item's source_document_id, not a separate datasheet.
  const parts: (string | number)[] = [side === "req" ? "BOQ" : "QUOTE"];
  if (page !== undefined && page !== null) parts.push(`p.${page}`);
  if (line !== undefined && line !== null) parts.push(`L${line}`);
  return parts.join(" ");
}

interface EvidenceContextValue {
  /** Resolve a row's identifying id (BOQ-item or quote-item) and the source
   *  ref's page_no into a viewer target. Returns null when the document is
   *  missing, not a PDF, or the id can't be matched to a known row. */
  resolve: (args: {
    rowId: string | null | undefined;
    side: "req" | "quo";
    page: number | null | undefined;
    label: string;
  }) => EvidenceViewerTarget | null;
  open: (target: EvidenceViewerTarget) => void;
}

const EvidenceContext = createContext<EvidenceContextValue | null>(null);
function useEvidenceContext(): EvidenceContextValue {
  const v = useContext(EvidenceContext);
  if (!v) throw new Error("EvidenceContext is not provided");
  return v;
}

/** Shared renderer: clickable when the ref resolves to a PDF we can fetch,
 *  inert span otherwise. Honest fallback when source_document_id is missing
 *  or the file isn't a PDF. */
function EvidenceOrInert({
  rowId,
  side,
  page,
  label,
  dataTestId,
}: {
  rowId: string | null | undefined;
  side: "req" | "quo";
  page: number | null | undefined;
  label: string | null;
  dataTestId?: string;
}) {
  const { resolve, open } = useEvidenceContext();
  if (!label) return null;
  const target = resolve({ rowId, side, page, label });
  if (!target) {
    return (
      <span
        className="inline-flex items-center gap-1 font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-400)]"
        title="No preview available for this evidence source."
        data-testid={dataTestId ?? "evidence-inert"}
      >
        {label}
      </span>
    );
  }
  return (
    <EvidenceLink
      reference={label}
      onClick={() => open(target)}
      data-testid={dataTestId ?? `evidence-link-${target.documentId}-${target.page ?? 1}`}
    >
      {label}
    </EvidenceLink>
  );
}

function confidenceKind(band: string): StatusKind {
  if (band === "high") return "ok";
  if (band === "medium") return "unknown";
  return "risk"; // low
}

function MatchingSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const queryClient = useQueryClient();

  const matchesQuery = useQuery<MatchListResult>({
    queryKey: ["project-matches", projectId],
    queryFn: ({ signal }) => listProjectMatches(projectId, signal),
    enabled,
  });
  const boqQuery = useQuery<BoqItemRead[]>({
    queryKey: ["project-boq-items", projectId],
    queryFn: ({ signal }) => listBoqItems(projectId, signal),
    enabled,
  });
  const quoteQuery = useQuery<QuoteItemRead[]>({
    queryKey: ["project-quote-items", projectId],
    queryFn: ({ signal }) => listQuoteItems(projectId, signal),
    enabled,
  });

  const [reviewer, setReviewer] = useState<string>(() => {
    try {
      return localStorage.getItem(REVIEWER_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastActionMsg, setLastActionMsg] = useState<string | null>(null);

  function persistReviewer(v: string) {
    setReviewer(v);
    try {
      if (v) localStorage.setItem(REVIEWER_STORAGE_KEY, v);
      else localStorage.removeItem(REVIEWER_STORAGE_KEY);
    } catch {
      /* non-fatal */
    }
  }

  function invalidateMatches() {
    void queryClient.invalidateQueries({ queryKey: ["project-matches", projectId] });
  }

  // Per-row attestations for unit mismatches. Checkbox state is session-local
  // only; the backend audit (notes prefix) is what persists.
  const [ackedIds, setAckedIds] = useState<Set<string>>(new Set());
  function toggleAck(id: string) {
    setAckedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const suggestMutation = useMutation<SuggestMatchesResult, Error, void>({
    mutationFn: () => suggestMatches(projectId, 3),
    onSuccess: (res) => {
      setActionError(null);
      setLastActionMsg(
        `Suggestions created: ${res.suggestions_created} · updated: ${res.suggestions_updated} · confirmed preserved: ${res.confirmed_preserved} · rejected preserved: ${res.rejected_preserved}.`,
      );
      invalidateMatches();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const confirmMutation = useMutation<
    ItemMatchRead,
    Error,
    { id: string; acknowledgeUnitMismatch: boolean }
  >({
    mutationFn: ({ id: matchId, acknowledgeUnitMismatch }) =>
      confirmMatch(matchId, {
        reviewer,
        ...(acknowledgeUnitMismatch ? { acknowledge_unit_mismatch: true } : {}),
      }),
    onSuccess: () => {
      setActionError(null);
      setLastActionMsg("Match confirmed. Only confirmed matches contribute to SpecCheck.");
      invalidateMatches();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const rejectMutation = useMutation<ItemMatchRead, Error, string>({
    mutationFn: (matchId) => rejectMatch(matchId, { reviewer }),
    onSuccess: () => {
      setActionError(null);
      setLastActionMsg("Match rejected.");
      invalidateMatches();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const boqById = useMemo(() => {
    const m = new Map<string, BoqItemRead>();
    for (const b of boqQuery.data ?? []) m.set(b.id, b);
    return m;
  }, [boqQuery.data]);
  const quoteById = useMemo(() => {
    const m = new Map<string, QuoteItemRead>();
    for (const q of quoteQuery.data ?? []) m.set(q.id, q);
    return m;
  }, [quoteQuery.data]);

  const grouped = useMemo(() => {
    const matches = matchesQuery.data?.matches ?? [];
    const byBoq = new Map<string, ItemMatchRead[]>();
    for (const m of matches) {
      if (!byBoq.has(m.boq_item_id)) byBoq.set(m.boq_item_id, []);
      byBoq.get(m.boq_item_id)!.push(m);
    }
    // Stable order: by BOQ line_no when known, otherwise by id.
    return Array.from(byBoq.entries()).sort(([a], [b]) => {
      const la = boqById.get(a)?.line_no ?? 1e9;
      const lb = boqById.get(b)?.line_no ?? 1e9;
      return la - lb;
    });
  }, [matchesQuery.data, boqById]);

  const noMatches = matchesQuery.isSuccess && (matchesQuery.data?.matches.length ?? 0) === 0;
  const reviewerMissing = reviewer.trim().length === 0;
  const busyMatchId = confirmMutation.isPending
    ? confirmMutation.variables?.id ?? null
    : rejectMutation.isPending
      ? rejectMutation.variables ?? null
      : null;

  function doConfirm(match: ItemMatchRead) {
    if (reviewerMissing) {
      setActionError("Enter a reviewer name before confirming or rejecting.");
      return;
    }
    if (match.unit_mismatch && !ackedIds.has(match.id)) {
      // Button is already disabled in this state; this is belt-and-braces.
      setActionError("Tick the unit-mismatch acknowledgement before confirming.");
      return;
    }
    setActionError(null);
    setLastActionMsg(null);
    confirmMutation.mutate({
      id: match.id,
      acknowledgeUnitMismatch: match.unit_mismatch,
    });
  }
  function doReject(matchId: string) {
    if (reviewerMissing) {
      setActionError("Enter a reviewer name before confirming or rejecting.");
      return;
    }
    setActionError(null);
    setLastActionMsg(null);
    rejectMutation.mutate(matchId);
  }

  return (
    <Panel>
      <PanelHeader
        label="BOQ ↔ QUOTATION MATCHES"
        meta={
          matchesQuery.isFetching
            ? "SYNCING"
            : `${matchesQuery.data?.matches.length ?? 0} MATCH${(matchesQuery.data?.matches.length ?? 0) === 1 ? "" : "ES"}`
        }
      />
      <PanelBody>
        <p
          className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          role="note"
        >
          {matchesQuery.data?.disclaimer ?? SIMILARITY_DISCLAIMER}
        </p>

        <div className="mb-4 flex flex-wrap items-end gap-3">
          <div className="w-64">
            <Field label="REVIEWER" htmlFor="pd-reviewer">
              <input
                id="pd-reviewer"
                type="text"
                value={reviewer}
                onChange={(e) => persistReviewer(e.target.value)}
                placeholder="your name"
                className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
              />
            </Field>
          </div>
          <Button
            type="button"
            variant="outline"
            disabled={suggestMutation.isPending}
            onClick={() => {
              setActionError(null);
              setLastActionMsg(null);
              suggestMutation.mutate();
            }}
          >
            {suggestMutation.isPending ? "Suggesting…" : "Suggest matches"}
          </Button>
        </div>

        {actionError && <InlineError>{actionError}</InlineError>}
        {lastActionMsg && !actionError && <InlineSuccess>{lastActionMsg}</InlineSuccess>}

        {matchesQuery.isLoading ? (
          <p className="py-6 text-sm text-[var(--ink-600)]">Loading matches…</p>
        ) : matchesQuery.isError ? (
          <ErrorNotice
            title="Could not load matches"
            detail={matchesQuery.error instanceof Error ? matchesQuery.error.message : String(matchesQuery.error)}
          />
        ) : noMatches ? (
          <EmptyState
            title="No matches yet"
            description="Parse at least one BOQ and one quotation, then click Suggest matches. The matcher writes only suggested rows — a human confirms or rejects each one."
          />
        ) : (
          <div className="mt-4 space-y-5">
            {grouped.map(([boqId, matches]) => {
              const boq = boqById.get(boqId);
              return (
                <div key={boqId} className="border-t border-[var(--rule)] pt-4">
                  <div className="mb-2 flex items-baseline justify-between gap-4">
                    <div>
                      <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                        BOQ · line {boq?.line_no ?? "?"} · {boq?.item_code ?? shortId(boqId)}
                      </span>
                      <div className="font-medium text-[var(--ink-900)]">
                        {boq?.description ?? "— item not loaded —"}
                      </div>
                    </div>
                  </div>
                  <table className="w-full border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-[var(--rule)] text-left">
                        <Th>SUPPLIER · QUOTE LINE</Th>
                        <Th className="w-[14%]">SCORE</Th>
                        <Th className="w-[12%]">STATUS</Th>
                        <Th className="w-[18%]">FLAGS</Th>
                        <Th className="w-[20%] text-right">ACTIONS</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {matches.map((m) => {
                        const q = quoteById.get(m.quote_item_id);
                        const busy = busyMatchId === m.id;
                        const scoreTxt = (m.similarity_score ?? 0).toFixed(3);
                        // Precise detection: the backend prepends exactly
                        // "[ack:unit_mismatch by <who> at <iso>]" to notes.
                        const hasAck = /^\[ack:unit_mismatch\s/.test(m.notes ?? "");
                        const needsAck = m.unit_mismatch && !hasAck;
                        const confirmedNeedsAck = m.status === "confirmed" && needsAck;
                        return (
                          <tr
                            key={m.id}
                            className="border-b border-[var(--rule)] last:border-b-0 align-top"
                            data-match-status={m.status}
                          >
                            <Td>
                              <div className="text-[var(--ink-900)]">{q?.supplier_name ?? "Unlinked supplier"}</div>
                              <div className="text-[12px] text-[var(--ink-600)]">
                                {q?.description ?? "— quote not loaded —"}
                              </div>
                              <div className="font-mono text-[11px] text-[var(--ink-400)]">
                                qty {q?.quantity ?? "—"} {q?.unit ?? ""} · line {q?.line_no ?? "?"}
                              </div>
                            </Td>
                            <Td>
                              <div className="font-mono text-[12px] tabular-nums">{scoreTxt}</div>
                              <StatusPill kind={confidenceKind(m.confidence_band)}>
                                {m.confidence_band}
                              </StatusPill>
                            </Td>
                            <Td>
                              <StatusPill kind={matchStatusKind(m.status)}>{m.status}</StatusPill>
                              {m.status === "confirmed" && m.confirmed_by && (
                                <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
                                  by {m.confirmed_by}
                                </div>
                              )}
                              {m.status === "rejected" && m.rejected_by && (
                                <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
                                  by {m.rejected_by}
                                </div>
                              )}
                            </Td>
                            <Td>
                              <div className="flex flex-col gap-1 font-mono text-[11px]">
                                {m.unit_mismatch && <span className="text-[var(--flag-risk)]">unit mismatch</span>}
                                {m.quantity_mismatch && <span className="text-[var(--flag-risk)]">quantity mismatch</span>}
                                {!m.unit_mismatch && !m.quantity_mismatch && (
                                  <span className="text-[var(--ink-400)]">—</span>
                                )}
                              </div>
                            </Td>
                            <Td className="text-right">
                              <div className="flex flex-col items-end gap-2">
                                <div className="inline-flex gap-2">
                                  <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    disabled={
                                      busy
                                      || (m.status === "confirmed" && !confirmedNeedsAck)
                                      || (needsAck && !ackedIds.has(m.id))
                                    }
                                    onClick={() => doConfirm(m)}
                                  >
                                    {confirmedNeedsAck ? "Add acknowledgement" : "Confirm"}
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="outline"
                                    size="sm"
                                    disabled={busy || m.status === "rejected"}
                                    onClick={() => doReject(m.id)}
                                  >
                                    Reject
                                  </Button>
                                </div>
                                {needsAck && (
                                  <label
                                    className="flex max-w-[280px] items-start gap-2 text-left font-mono text-[11px] text-[var(--flag-risk)]"
                                    data-testid={`match-ack-label-${m.id}`}
                                  >
                                    <input
                                      type="checkbox"
                                      checked={ackedIds.has(m.id)}
                                      onChange={() => toggleAck(m.id)}
                                      disabled={busy}
                                      data-testid={`match-ack-${m.id}`}
                                      className="mt-[2px]"
                                    />
                                    <span>
                                      I acknowledge the unit mismatch. This does not convert units
                                      or lift cost-comparison safeguards.
                                    </span>
                                  </label>
                                )}
                              </div>
                            </Td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              );
            })}
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}

function DocumentTable({
  documents,
  currentSupplierByDoc,
  parsedItemCountByDoc,
  busyId,
  projectId,
  onExtract,
  onParse,
  onDelete,
}: {
  documents: DocumentSummary[];
  currentSupplierByDoc: Map<string, { id: string; name: string } | null>;
  parsedItemCountByDoc: Map<string, number>;
  busyId: string | null;
  projectId: string;
  onExtract: (id: string) => void;
  onParse: (id: string) => void;
  onDelete: (doc: DocumentSummary) => void;
}) {
  return (
    <table className="w-full border-collapse text-[13px] table-fixed">
      <thead>
        <tr className="border-b border-[var(--rule)] text-left">
          <Th className="w-[12%]">ID</Th>
          <Th>FILENAME</Th>
          <Th className="w-[9%]">TYPE</Th>
          <Th className="w-[12%]">PARSE</Th>
          <Th className="w-[14%] text-right">UPLOADED</Th>
          <Th className="w-[26%] text-right">ACTIONS</Th>
        </tr>
      </thead>
      <tbody>
        {documents.map((d) => {
          const busy = busyId === d.id;
          const canExtract = d.parse_status === "pending" || d.parse_status === "failed";
          const canParse = d.parse_status === "parsed" && d.type !== "datasheet";
          const isSupplierLinkable = d.type === "quotation" || d.type === "rfq";
          const current = currentSupplierByDoc.get(d.id) ?? null;
          return (
            <tr
              key={d.id}
              className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]"
            >
              <Td className="font-mono text-[12px] text-[var(--ink-600)] tabular-nums truncate">
                {d.display_id ?? shortId(d.id)}
              </Td>
              <Td>
                <div className="font-medium text-[var(--ink-900)] truncate" title={d.filename}>
                  {d.filename}
                </div>
                {isSupplierLinkable && (
                  <SupplierLinkControl
                    documentId={d.id}
                    parseStatus={d.parse_status}
                    currentSupplierId={current?.id ?? null}
                    currentSupplierName={current?.name ?? null}
                  />
                )}
              </Td>
              <Td className="uppercase font-mono text-[12px] text-[var(--ink-600)]">{d.type}</Td>
              <Td>
                <StatusPill kind={documentParseStatusToKind(d.parse_status)}>
                  {documentParseLabel(d.parse_status)}
                </StatusPill>
                {d.parse_status === "parsed" && d.type !== "datasheet" && (
                  <div
                    className="mt-1 font-mono text-[11px] text-[var(--ink-600)]"
                    data-testid={`doc-items-count-${d.id}`}
                  >
                    {(() => {
                      const n = parsedItemCountByDoc.get(d.id) ?? 0;
                      return n === 0
                        ? "0 items parsed"
                        : `${n} item${n === 1 ? "" : "s"} parsed`;
                    })()}
                  </div>
                )}
              </Td>
              <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                {formatDateTime(d.created_at)}
              </Td>
              <Td>
                <div className="flex flex-wrap justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={!canExtract || busy}
                    onClick={() => onExtract(d.id)}
                    data-testid={`doc-extract-${d.id}`}
                  >
                    {busy && !canParse ? <RefreshCw className="h-3 w-3 animate-spin" /> : "Extract"}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={!canParse || busy}
                    onClick={() => onParse(d.id)}
                    data-testid={`doc-parse-${d.id}`}
                  >
                    Parse items
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <a
                      href={documentDownloadUrl(projectId, d.id)}
                      download={d.filename}
                      data-testid={`doc-download-${d.id}`}
                      aria-label={`Download ${d.filename}`}
                    >
                      Download
                    </a>
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    onClick={() => onDelete(d)}
                    aria-label={`Delete ${d.filename}`}
                    data-testid={`doc-delete-${d.id}`}
                    className="text-[var(--danger,#9b2a2a)] hover:bg-[var(--surface-sunk)]"
                  >
                    Delete
                  </Button>
                </div>
              </Td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// ---------------------------------------------------------------------------
// Supplier linking — reviewer-explicit UUID selection. Never auto-trusts
// the parsed supplier_name_raw; never creates a supplier row. Lives inline
// below the quotation document's filename.
// ---------------------------------------------------------------------------

function SupplierLinkControl({
  documentId,
  parseStatus,
  currentSupplierId,
  currentSupplierName,
}: {
  documentId: string;
  parseStatus: string;
  currentSupplierId: string | null;
  currentSupplierName: string | null;
}) {
  const queryClient = useQueryClient();
  const suppliersQuery = useQuery<Supplier[]>({
    queryKey: ["suppliers"],
    queryFn: ({ signal }) => listSuppliers(signal),
  });
  const [draftId, setDraftId] = useState<string>(currentSupplierId ?? "");
  const [lastMsg, setLastMsg] = useState<string | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);

  useEffect(() => {
    setDraftId(currentSupplierId ?? "");
  }, [currentSupplierId]);

  const linkMutation = useMutation<LinkSupplierResult, Error, string>({
    mutationFn: (supplierId) => linkDocumentSupplier(documentId, supplierId),
    onSuccess: (res) => {
      setLastError(null);
      setLastMsg(
        `Linked to ${res.supplier_name} (${res.quote_items_updated} item${
          res.quote_items_updated === 1 ? "" : "s"
        }).`,
      );
      // Refresh every surface that reads supplier_id / supplier_name.
      void queryClient.invalidateQueries({ queryKey: ["project-quote-items"] });
      void queryClient.invalidateQueries({ queryKey: ["project-matches"] });
      void queryClient.invalidateQueries({ queryKey: ["project-bidlevel"] });
      void queryClient.invalidateQueries({ queryKey: ["project-riskgraph"] });
      void queryClient.invalidateQueries({ queryKey: ["project-scores"] });
    },
    onError: (err) => {
      setLastMsg(null);
      setLastError(
        err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
      );
    },
  });

  const supplierPending = suppliersQuery.isLoading;
  const supplierOptions = suppliersQuery.data ?? [];
  const canParseItems = parseStatus !== "parsed";

  function submit() {
    if (!draftId) {
      setLastMsg(null);
      setLastError("Select a supplier before linking.");
      return;
    }
    setLastMsg(null);
    setLastError(null);
    linkMutation.mutate(draftId);
  }

  const isUnchanged = draftId === (currentSupplierId ?? "");
  const disabled =
    supplierPending ||
    linkMutation.isPending ||
    !draftId ||
    isUnchanged ||
    canParseItems;

  return (
    <div
      data-testid={`supplier-link-${documentId}`}
      className="mt-2 flex flex-col gap-1 text-[12px]"
    >
      <div className="flex flex-wrap items-center gap-2">
        <label
          htmlFor={`supplier-select-${documentId}`}
          className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
        >
          Supplier
        </label>
        <select
          id={`supplier-select-${documentId}`}
          aria-label="Supplier for this quotation"
          data-testid={`supplier-select-${documentId}`}
          className={fieldClass + " max-w-[260px] py-1 text-[12px]"}
          value={draftId}
          disabled={supplierPending || linkMutation.isPending || canParseItems}
          onChange={(e) => setDraftId(e.target.value)}
        >
          <option value="">
            {supplierPending ? "Loading suppliers…" : "— Select a supplier —"}
          </option>
          {supplierOptions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={submit}
          data-testid={`supplier-link-submit-${documentId}`}
        >
          {linkMutation.isPending
            ? "Linking…"
            : currentSupplierId
              ? "Change"
              : "Link"}
        </Button>
        {currentSupplierName && (
          <span
            className="text-[var(--ink-600)]"
            data-testid={`supplier-current-${documentId}`}
          >
            Linked:{" "}
            <strong className="text-[var(--ink-900)]">{currentSupplierName}</strong>
          </span>
        )}
      </div>
      {canParseItems && (
        <p className="font-mono text-[11px] text-[var(--ink-400)]">
          Run Extract then Parse items before linking a supplier.
        </p>
      )}
      {lastError && (
        <div data-testid={`supplier-link-error-${documentId}`}>
          <InlineError>{lastError}</InlineError>
        </div>
      )}
      {lastMsg && (
        <div data-testid={`supplier-link-success-${documentId}`}>
          <InlineSuccess>{lastMsg}</InlineSuccess>
        </div>
      )}
    </div>
  );
}

// ============================================================================
// SpecCheck — three-state (compliant / non_compliant / unknown) with
// reviewer overrides that NEVER overwrite the automated result.
// ============================================================================

const OVERRIDE_OPTIONS: ComplianceResult[] = ["compliant", "non_compliant", "unknown"];

function SpecCheckSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const queryClient = useQueryClient();

  const checksQuery = useQuery<ComplianceCheckListResult>({
    queryKey: ["project-compliance-checks", projectId],
    queryFn: ({ signal }) => listComplianceChecks(projectId, signal),
    enabled,
  });
  const boqQuery = useQuery<BoqItemRead[]>({
    queryKey: ["project-boq-items", projectId],
    queryFn: ({ signal }) => listBoqItems(projectId, signal),
    enabled,
  });

  const [reviewer, setReviewer] = useState<string>(() => {
    try {
      return localStorage.getItem(REVIEWER_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [expandedCheckId, setExpandedCheckId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastActionMsg, setLastActionMsg] = useState<string | null>(null);

  function persistReviewer(v: string) {
    setReviewer(v);
    try {
      if (v) localStorage.setItem(REVIEWER_STORAGE_KEY, v);
      else localStorage.removeItem(REVIEWER_STORAGE_KEY);
    } catch {
      /* non-fatal */
    }
  }

  function invalidateChecks() {
    void queryClient.invalidateQueries({ queryKey: ["project-compliance-checks", projectId] });
    // Evaluation-status card reads the latest AgentRun; refresh it too so the
    // "Completed" badge appears immediately after a successful run.
    void queryClient.invalidateQueries({ queryKey: ["project-evaluation-status", projectId] });
  }

  const runMutation = useMutation<SpecCheckResult, Error, void>({
    mutationFn: () => runSpecCheck(projectId),
    onSuccess: (res) => {
      setActionError(null);
      const warn = formatSpecCheckWarnings(res.warnings);
      setLastActionMsg(
        `SpecCheck complete — compliant: ${res.counts_by_result.compliant ?? 0} · non_compliant: ${res.counts_by_result.non_compliant ?? 0} · unknown: ${res.counts_by_result.unknown ?? 0} · preserved: ${res.rows_preserved_reviewed}.` +
          (warn ? ` Warnings: ${warn}.` : ""),
      );
      invalidateChecks();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  type OverrideArgs = {
    checkId: string;
    body: Parameters<typeof overrideComplianceCheck>[1];
    clearing?: boolean;
  };

  const overrideMutation = useMutation<ComplianceOverrideResponse, Error, OverrideArgs>({
    mutationFn: ({ checkId, body }) => overrideComplianceCheck(checkId, body),
    onSuccess: (_res, variables) => {
      setActionError(null);
      setLastActionMsg(
        variables.clearing
          ? "Override cleared. The automated finding is now the effective result on this row."
          : "Override saved. The automated result is preserved alongside it.",
      );
      setExpandedCheckId(null);
      invalidateChecks();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const boqById = useMemo(() => {
    const m = new Map<string, BoqItemRead>();
    for (const b of boqQuery.data ?? []) m.set(b.id, b);
    return m;
  }, [boqQuery.data]);

  const grouped = useMemo(() => {
    const rows = checksQuery.data?.checks ?? [];
    const byBoq = new Map<string, ComplianceCheckRead[]>();
    for (const c of rows) {
      if (!byBoq.has(c.boq_item_id)) byBoq.set(c.boq_item_id, []);
      byBoq.get(c.boq_item_id)!.push(c);
    }
    return Array.from(byBoq.entries()).sort(([a], [b]) => {
      const la = boqById.get(a)?.line_no ?? 1e9;
      const lb = boqById.get(b)?.line_no ?? 1e9;
      return la - lb;
    });
  }, [checksQuery.data, boqById]);

  const checksEmpty =
    checksQuery.isSuccess && (checksQuery.data?.checks.length ?? 0) === 0;

  return (
    <Panel>
      <PanelHeader
        label="SPECCHECK"
        meta={
          checksQuery.isFetching
            ? "SYNCING"
            : `${checksQuery.data?.checks.length ?? 0} ROW${(checksQuery.data?.checks.length ?? 0) === 1 ? "" : "S"}`
        }
      />
      <PanelBody>
        <p
          className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          role="note"
        >
          {checksQuery.data?.disclaimer ?? SPECCHECK_DISCLAIMER}
        </p>

        <div className="mb-4 flex flex-wrap items-end gap-3">
          <div className="w-64">
            <Field label="REVIEWER" htmlFor="pd-sc-reviewer">
              <input
                id="pd-sc-reviewer"
                type="text"
                value={reviewer}
                onChange={(e) => persistReviewer(e.target.value)}
                placeholder="your name"
                className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
              />
            </Field>
          </div>
          <Button
            type="button"
            variant="outline"
            disabled={runMutation.isPending}
            onClick={() => {
              setActionError(null);
              setLastActionMsg(null);
              runMutation.mutate();
            }}
          >
            {runMutation.isPending ? "Running…" : "Run SpecCheck"}
          </Button>
        </div>

        {actionError && <InlineError>{actionError}</InlineError>}
        {lastActionMsg && !actionError && <InlineSuccess>{lastActionMsg}</InlineSuccess>}

        {checksQuery.isLoading ? (
          <p className="py-6 text-sm text-[var(--ink-600)]">Loading SpecCheck results…</p>
        ) : checksQuery.isError ? (
          <ErrorNotice
            title="Could not load SpecCheck results"
            detail={
              checksQuery.error instanceof Error
                ? checksQuery.error.message
                : String(checksQuery.error)
            }
          />
        ) : checksEmpty ? (
          <EmptyState
            title="No compliance findings yet"
            description="Run SpecCheck after confirming at least one match. Missing evidence is persisted as 'unknown' — never silently treated as compliant."
          />
        ) : (
          <div className="mt-4 space-y-5">
            {grouped.map(([boqId, rows]) => {
              const boq = boqById.get(boqId);
              return (
                <div key={boqId} className="border-t border-[var(--rule)] pt-4">
                  <div className="mb-2">
                    <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                      BOQ · line {boq?.line_no ?? "?"} · {boq?.item_code ?? shortId(boqId)}
                    </span>
                    <div className="font-medium text-[var(--ink-900)]">
                      {boq?.description ?? "— item not loaded —"}
                    </div>
                  </div>
                  <table className="w-full border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-[var(--rule)] text-left">
                        <Th className="w-[18%]">ATTRIBUTE</Th>
                        <Th>REQUIRED · QUOTED</Th>
                        <Th className="w-[16%]">RESULT</Th>
                        <Th className="w-[14%]">EVIDENCE</Th>
                        <Th className="w-[14%] text-right">ACTIONS</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((c) => (
                        <ComplianceRow
                          key={c.id}
                          check={c}
                          expanded={expandedCheckId === c.id}
                          onToggle={() =>
                            setExpandedCheckId(expandedCheckId === c.id ? null : c.id)
                          }
                          reviewer={reviewer}
                          onSave={(body, clearing) => {
                            if (!reviewer.trim()) {
                              setActionError("Enter a reviewer name before overriding.");
                              return;
                            }
                            setActionError(null);
                            setLastActionMsg(null);
                            overrideMutation.mutate({ checkId: c.id, body, clearing });
                          }}
                          saving={
                            overrideMutation.isPending &&
                            overrideMutation.variables?.checkId === c.id
                          }
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            })}
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}

function ComplianceRow({
  check,
  expanded,
  onToggle,
  reviewer,
  onSave,
  saving,
}: {
  check: ComplianceCheckRead;
  expanded: boolean;
  onToggle: () => void;
  reviewer: string;
  onSave: (
    body: Parameters<typeof overrideComplianceCheck>[1],
    clearing: boolean,
  ) => void;
  saving: boolean;
}) {
  const hasOverride = check.override_result !== null && check.override_result !== undefined;
  const [choice, setChoice] = useState<ComplianceResult>(
    (hasOverride ? check.override_result : check.result) as ComplianceResult,
  );
  const [reason, setReason] = useState<string>(check.override_reason ?? "");
  const [notes, setNotes] = useState<string>(check.notes ?? "");

  const reqLabel = evidenceRefLabel(check.required_source_ref, "req");
  const quoLabel = evidenceRefLabel(check.quoted_source_ref, "quo");
  const reqPage =
    typeof check.required_source_ref?.page_no === "number"
      ? (check.required_source_ref.page_no as number)
      : null;
  const quoPage =
    typeof check.quoted_source_ref?.page_no === "number"
      ? (check.quoted_source_ref.page_no as number)
      : null;

  return (
    <>
      <tr
        className="border-b border-[var(--rule)] last:border-b-0 align-top"
        data-check-id={check.id}
        data-effective={check.effective_result}
      >
        <Td>
          <div className="font-medium text-[var(--ink-900)]">{check.attribute}</div>
          <div className="font-mono text-[11px] text-[var(--ink-400)]">
            {check.mandatory ? "mandatory" : "non-mandatory"}
            {check.provisional && " · provisional"}
            {check.rule_applied && ` · rule:${check.rule_applied}`}
          </div>
        </Td>
        <Td>
          <div className="font-mono text-[12px] text-[var(--ink-900)]">
            req: {check.required_value || "—"}
          </div>
          <div className="font-mono text-[12px] text-[var(--ink-600)]">
            quo: {check.quoted_value ?? "—"}
          </div>
          <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
            reason: {check.reason}
          </div>
        </Td>
        <Td>
          <StatusPill kind={complianceKind(check.effective_result)}>
            {check.effective_result}
          </StatusPill>
          {hasOverride && (
            <div
              className="mt-2 border-l-2 border-[var(--accent)] pl-2 font-mono text-[11px] text-[var(--ink-600)]"
              data-testid="override-banner"
            >
              AUTO: {check.result} · by {check.reviewed_by ?? "—"}
            </div>
          )}
        </Td>
        <Td>
          <div className="flex flex-col gap-1">
            <EvidenceOrInert
              rowId={check.boq_item_id}
              side="req"
              page={reqPage}
              label={reqLabel}
              dataTestId={`check-evidence-req-${check.id}`}
            />
            <EvidenceOrInert
              rowId={check.quote_item_id}
              side="quo"
              page={quoPage}
              label={quoLabel}
              dataTestId={`check-evidence-quo-${check.id}`}
            />
            {!reqLabel && !quoLabel && (
              <span className="font-mono text-[11px] text-[var(--ink-400)]">—</span>
            )}
          </div>
        </Td>
        <Td className="text-right">
          <Button type="button" variant="outline" size="sm" onClick={onToggle}>
            {expanded ? "Close" : hasOverride ? "Edit override" : "Override"}
          </Button>
        </Td>
      </tr>
      {expanded && (
        <tr className="border-b border-[var(--rule)] bg-[var(--surface-sunk)]">
          <Td colSpan={5}>
            <div className="grid gap-3 lg:grid-cols-[1fr_1fr_1fr_auto]">
              <Field label="OVERRIDE RESULT" htmlFor={`sc-choice-${check.id}`}>
                <select
                  id={`sc-choice-${check.id}`}
                  value={choice}
                  onChange={(e) => setChoice(e.target.value as ComplianceResult)}
                  className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)]"
                >
                  {OVERRIDE_OPTIONS.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="OVERRIDE REASON" htmlFor={`sc-reason-${check.id}`}>
                <input
                  id={`sc-reason-${check.id}`}
                  type="text"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="why the automated result is being overridden"
                  className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)]"
                />
              </Field>
              <Field label="NOTES" htmlFor={`sc-notes-${check.id}`}>
                <input
                  id={`sc-notes-${check.id}`}
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="optional"
                  className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)]"
                />
              </Field>
              <div className="flex items-end gap-2">
                <Button
                  type="button"
                  disabled={saving || !reviewer.trim()}
                  onClick={() =>
                    onSave(
                      {
                        override_result: choice,
                        reviewer,
                        override_reason: reason.trim() ? reason : null,
                        notes: notes,
                      },
                      false,
                    )
                  }
                >
                  {saving ? "Saving…" : "Save override"}
                </Button>
                {hasOverride && (
                  <Button
                    type="button"
                    variant="outline"
                    disabled={saving || !reviewer.trim()}
                    onClick={() =>
                      onSave(
                        {
                          override_result: null,
                          reviewer,
                          override_reason: null,
                        },
                        true,
                      )
                    }
                  >
                    Clear override
                  </Button>
                )}
              </div>
            </div>
            <p className="mt-2 font-mono text-[11px] text-[var(--ink-400)]">
              Clearing resets the row so the automated result becomes effective again.
              The automated finding is never overwritten by an override.
            </p>
          </Td>
        </tr>
      )}
    </>
  );
}

// ============================================================================
// Anomaly — scan + list + disposition (reviewed_ok / reviewed_issue).
// ============================================================================

function AnomalySection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const queryClient = useQueryClient();
  const flagsQuery = useQuery<AnomalyFlagListResult>({
    queryKey: ["project-anomaly-flags", projectId],
    queryFn: ({ signal }) => listAnomalyFlags(projectId, signal),
    enabled,
  });
  const boqQuery = useQuery<BoqItemRead[]>({
    queryKey: ["project-boq-items", projectId],
    queryFn: ({ signal }) => listBoqItems(projectId, signal),
    enabled,
  });

  const [reviewer, setReviewer] = useState<string>(() => {
    try {
      return localStorage.getItem(REVIEWER_STORAGE_KEY) ?? "";
    } catch {
      return "";
    }
  });
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastActionMsg, setLastActionMsg] = useState<string | null>(null);

  function persistReviewer(v: string) {
    setReviewer(v);
    try {
      if (v) localStorage.setItem(REVIEWER_STORAGE_KEY, v);
      else localStorage.removeItem(REVIEWER_STORAGE_KEY);
    } catch {
      /* non-fatal */
    }
  }

  function invalidateFlags() {
    void queryClient.invalidateQueries({ queryKey: ["project-anomaly-flags", projectId] });
    void queryClient.invalidateQueries({ queryKey: ["project-evaluation-status", projectId] });
  }

  const scanMutation = useMutation<AnomalyScanResult, Error, void>({
    mutationFn: () => runAnomalyScan(projectId, "confirmed"),
    onSuccess: (res) => {
      setActionError(null);
      const warn = formatAnomalyWarnings(res.warnings);
      setLastActionMsg(
        `Scan complete — created ${res.flags_created} · updated ${res.flags_updated} · preserved ${res.flags_preserved_reviewed}. Scanned ${res.groups_scanned} peer group${res.groups_scanned === 1 ? "" : "s"}.` +
          (warn ? ` Insufficient data for some lines: ${warn}.` : ""),
      );
      invalidateFlags();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  type AnomalyReviewArgs = { id: string; status: "reviewed_ok" | "reviewed_issue" };
  const reviewMutation = useMutation<AnomalyFlagRead, Error, AnomalyReviewArgs>({
    mutationFn: ({ id, status }) =>
      reviewAnomalyFlag(id, { status, reviewer }),
    onSuccess: (_r, v) => {
      setActionError(null);
      setLastActionMsg(
        v.status === "reviewed_ok"
          ? "Flag dispositioned OK. The original method/score/reason are preserved."
          : "Flag dispositioned as an issue. The original finding is preserved.",
      );
      invalidateFlags();
    },
    onError: (err) =>
      setActionError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message),
  });

  const boqById = useMemo(() => {
    const m = new Map<string, BoqItemRead>();
    for (const b of boqQuery.data ?? []) m.set(b.id, b);
    return m;
  }, [boqQuery.data]);

  const grouped = useMemo(() => {
    const flags = flagsQuery.data?.flags ?? [];
    const byBoq = new Map<string, AnomalyFlagRead[]>();
    for (const f of flags) {
      if (!byBoq.has(f.boq_item_id)) byBoq.set(f.boq_item_id, []);
      byBoq.get(f.boq_item_id)!.push(f);
    }
    return Array.from(byBoq.entries()).sort(([a], [b]) => {
      const la = boqById.get(a)?.line_no ?? 1e9;
      const lb = boqById.get(b)?.line_no ?? 1e9;
      return la - lb;
    });
  }, [flagsQuery.data, boqById]);

  const empty = flagsQuery.isSuccess && (flagsQuery.data?.flags.length ?? 0) === 0;

  function doReview(id: string, status: "reviewed_ok" | "reviewed_issue") {
    if (!reviewer.trim()) {
      setActionError("Enter a reviewer name before dispositioning a flag.");
      return;
    }
    setActionError(null);
    setLastActionMsg(null);
    reviewMutation.mutate({ id, status });
  }

  return (
    <Panel>
      <PanelHeader
        label="PRICE ANOMALIES"
        meta={
          flagsQuery.isFetching
            ? "SYNCING"
            : `${flagsQuery.data?.flags.length ?? 0} FLAG${(flagsQuery.data?.flags.length ?? 0) === 1 ? "" : "S"}`
        }
      />
      <PanelBody>
        <p
          className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          role="note"
        >
          {flagsQuery.data?.disclaimer ?? ANOMALY_DISCLAIMER}
        </p>

        <div className="mb-4 flex flex-wrap items-end gap-3">
          <div className="w-64">
            <Field label="REVIEWER" htmlFor="pd-an-reviewer">
              <input
                id="pd-an-reviewer"
                type="text"
                value={reviewer}
                onChange={(e) => persistReviewer(e.target.value)}
                placeholder="your name"
                className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
              />
            </Field>
          </div>
          <Button
            type="button"
            variant="outline"
            disabled={scanMutation.isPending}
            onClick={() => {
              setActionError(null);
              setLastActionMsg(null);
              scanMutation.mutate();
            }}
          >
            {scanMutation.isPending ? "Scanning…" : "Run anomaly scan"}
          </Button>
        </div>

        {actionError && <InlineError>{actionError}</InlineError>}
        {lastActionMsg && !actionError && <InlineSuccess>{lastActionMsg}</InlineSuccess>}

        {flagsQuery.isLoading ? (
          <p className="py-6 text-sm text-[var(--ink-600)]">Loading anomaly flags…</p>
        ) : flagsQuery.isError ? (
          <ErrorNotice
            title="Could not load anomaly flags"
            detail={flagsQuery.error instanceof Error ? flagsQuery.error.message : String(flagsQuery.error)}
          />
        ) : empty ? (
          <EmptyState
            title="No anomaly flags yet"
            description="Run the scan after confirming matches. Anomaly flags are prompts for human review, never automatic verdicts."
          />
        ) : (
          <div className="mt-4 space-y-5">
            {grouped.map(([boqId, flags]) => {
              const boq = boqById.get(boqId);
              return (
                <div key={boqId} className="border-t border-[var(--rule)] pt-4">
                  <div className="mb-2">
                    <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                      BOQ · line {boq?.line_no ?? "?"} · {boq?.item_code ?? shortId(boqId)}
                    </span>
                    <div className="font-medium text-[var(--ink-900)]">
                      {boq?.description ?? "— item not loaded —"}
                    </div>
                  </div>
                  <table className="w-full border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-[var(--rule)] text-left">
                        <Th>METHOD · Z-SCORE</Th>
                        <Th className="w-[18%] text-right">FLAGGED PRICE</Th>
                        <Th className="w-[18%] text-right">PEER MEDIAN · N</Th>
                        <Th className="w-[14%]">STATUS</Th>
                        <Th className="w-[22%] text-right">ACTIONS</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {flags.map((f) => {
                        const busy =
                          reviewMutation.isPending && reviewMutation.variables?.id === f.id;
                        const priceTxt = f.unit_price ? `${f.unit_price} ${f.currency ?? ""}` : "—";
                        const peerTxt = f.peer_median_price
                          ? `${f.peer_median_price} ${f.currency ?? ""} · n=${f.peer_price_count}`
                          : `— · n=${f.peer_price_count}${f.peer_price_count < 2 ? " (insufficient peers)" : ""}`;
                        return (
                          <tr
                            key={f.id}
                            className="border-b border-[var(--rule)] last:border-b-0 align-top"
                            data-flag-id={f.id}
                            data-flag-status={f.status}
                          >
                            <Td>
                              <div className="font-mono text-[12px] uppercase tracking-[0.12em] text-[var(--ink-600)]">
                                {f.method} · z {f.score ?? "—"}
                              </div>
                              <div className="text-[var(--ink-900)]">{f.reason}</div>
                              {f.provisional && (
                                <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
                                  provisional peer group
                                </div>
                              )}
                            </Td>
                            <Td className="text-right font-mono text-[12px] tabular-nums">
                              {priceTxt}
                            </Td>
                            <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                              {peerTxt}
                            </Td>
                            <Td>
                              <StatusPill kind={anomalyStatusKind(f.status)}>{f.status}</StatusPill>
                              {f.status !== "open" && f.reviewed_by && (
                                <div className="mt-1 font-mono text-[11px] text-[var(--ink-400)]">
                                  by {f.reviewed_by}
                                </div>
                              )}
                            </Td>
                            <Td className="text-right">
                              <div className="inline-flex gap-2">
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={busy || f.status === "reviewed_ok"}
                                  onClick={() => doReview(f.id, "reviewed_ok")}
                                >
                                  Mark OK
                                </Button>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={busy || f.status === "reviewed_issue"}
                                  onClick={() => doReview(f.id, "reviewed_issue")}
                                >
                                  Mark issue
                                </Button>
                              </div>
                            </Td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              );
            })}
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}

// ============================================================================
// RiskGraph — per-supplier eligibility + risk categories + evidence refs.
// ============================================================================

const RISK_CATEGORY_LABELS: { key: string; label: string }[] = [
  { key: "mandatory_non_compliance", label: "MANDATORY NON-COMPLIANCE" },
  { key: "non_mandatory_non_compliance", label: "NON-MANDATORY NON-COMPLIANCE" },
  { key: "unknown_attributes", label: "UNKNOWN ATTRIBUTES" },
  { key: "open_anomalies", label: "OPEN ANOMALIES" },
  { key: "data_gaps", label: "DATA GAPS" },
  { key: "single_source_items", label: "SINGLE-SOURCE ITEMS" },
];

function RiskGraphSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const q = useQuery<RiskGraphResponse>({
    queryKey: ["project-riskgraph", projectId],
    queryFn: ({ signal }) => getRiskGraph(projectId, signal),
    enabled,
  });

  const suppliers = q.data?.suppliers ?? [];
  const empty = q.isSuccess && suppliers.length === 0;

  return (
    <Panel>
      <PanelHeader
        label="RISKGRAPH"
        meta={
          q.isFetching
            ? "SYNCING"
            : `${suppliers.length} SUPPLIER${suppliers.length === 1 ? "" : "S"}`
        }
      />
      <PanelBody>
        <p
          className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          role="note"
        >
          {q.data?.disclaimer ?? RISKGRAPH_DISCLAIMER}
        </p>
        {q.data?.project_warnings?.length ? (
          <div className="mb-3 font-mono text-[11px] text-[var(--flag-risk)]">
            {q.data.project_warnings.join(" · ")}
          </div>
        ) : null}

        {q.isLoading ? (
          <p className="py-6 text-sm text-[var(--ink-600)]">Loading risk roll-up…</p>
        ) : q.isError ? (
          <ErrorNotice
            title="Could not load RiskGraph"
            detail={q.error instanceof Error ? q.error.message : String(q.error)}
          />
        ) : empty ? (
          <EmptyState
            title="No suppliers yet"
            description="Confirm matches to at least one supplier before the RiskGraph can roll anything up."
          />
        ) : (
          <div className="space-y-5">
            {suppliers.map((s) => (
              <SupplierRiskPanel key={s.supplier_id} supplier={s} />
            ))}
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}

function SupplierRiskPanel({ supplier }: { supplier: RiskGraphResponse["suppliers"][number] }) {
  const el = supplier.eligibility;
  return (
    <div className="border-t border-[var(--rule)] pt-4" data-supplier-id={supplier.supplier_id}>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            SUPPLIER
          </span>
          <div className="font-medium text-[var(--ink-900)]">{supplier.supplier_name}</div>
        </div>
        <StatusPill kind={eligibilityKind(el.status)}>{el.status}</StatusPill>
      </div>

      {(el.gate_reasons.length > 0 || el.pending_reasons.length > 0) && (
        <div className="mb-3 grid gap-2 lg:grid-cols-2">
          {el.gate_reasons.length > 0 && (
            <ReasonList
              title="Gate reasons"
              entries={el.gate_reasons}
              tone="risk"
            />
          )}
          {el.pending_reasons.length > 0 && (
            <ReasonList
              title="Pending reasons"
              entries={el.pending_reasons}
              tone="unknown"
            />
          )}
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        {RISK_CATEGORY_LABELS.map(({ key, label }) => (
          <RiskCategoryPanel
            key={key}
            label={label}
            entries={supplier.risks[key] ?? []}
          />
        ))}
      </div>
    </div>
  );
}

function ReasonList({
  title,
  entries,
  tone,
}: {
  title: string;
  entries: Record<string, unknown>[];
  tone: "risk" | "unknown";
}) {
  const borderColor = tone === "risk" ? "border-[var(--flag-risk)]" : "border-[var(--accent)]";
  return (
    <div className={`border-l-2 ${borderColor} pl-3`}>
      <div className="mb-1 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
        {title}
      </div>
      <ul className="space-y-1 text-[12px]">
        {entries.map((e, i) => {
          const attr = (e.attribute as string | undefined) ?? "";
          const reason = (e.reason as string | undefined) ?? "";
          const line = (e.line_no as number | undefined) ?? "?";
          const reqRef = (e.required_source_ref as Record<string, unknown> | null | undefined) ?? null;
          const quoRef = (e.quoted_source_ref as Record<string, unknown> | null | undefined) ?? null;
          const reqLabel = evidenceRefLabel(reqRef, "req");
          const quoLabel = evidenceRefLabel(quoRef, "quo");
          const boqId = (e.boq_item_id as string | undefined) ?? null;
          const quoId = (e.quote_item_id as string | undefined) ?? null;
          const reqPage = typeof reqRef?.page_no === "number" ? (reqRef.page_no as number) : null;
          const quoPage = typeof quoRef?.page_no === "number" ? (quoRef.page_no as number) : null;
          return (
            <li key={i} className="font-mono text-[12px]">
              <span className="text-[var(--ink-900)]">
                line {String(line)} · {attr || "(no attribute)"}
              </span>
              {reason && <span className="text-[var(--ink-600)]"> · {reason}</span>}
              {(reqLabel || quoLabel) && (
                <span className="ml-2 inline-flex items-center gap-2">
                  <EvidenceOrInert rowId={boqId} side="req" page={reqPage} label={reqLabel} />
                  <EvidenceOrInert rowId={quoId} side="quo" page={quoPage} label={quoLabel} />
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function RiskCategoryPanel({
  label,
  entries,
}: {
  label: string;
  entries: Record<string, unknown>[];
}) {
  return (
    <div className="border border-[var(--rule)] p-3">
      <div className="mb-1 font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
        {label} · {entries.length}
      </div>
      {entries.length === 0 ? (
        <div className="font-mono text-[11px] text-[var(--ink-400)]">—</div>
      ) : (
        <ul className="space-y-1 text-[12px]">
          {entries.slice(0, 6).map((e, i) => {
            const attr = (e.attribute as string | undefined) ?? undefined;
            const reason = (e.reason as string | undefined) ?? undefined;
            const line = (e.line_no as number | undefined) ?? undefined;
            const quoted = (e.quoted_value as string | undefined) ?? undefined;
            const reqRef = (e.required_source_ref as Record<string, unknown> | null | undefined) ?? null;
            const quoRef = (e.quoted_source_ref as Record<string, unknown> | null | undefined) ?? null;
            const reqLabel = evidenceRefLabel(reqRef, "req");
            const quoLabel = evidenceRefLabel(quoRef, "quo");
            const boqId = (e.boq_item_id as string | undefined) ?? null;
            const quoId = (e.quote_item_id as string | undefined) ?? null;
            const reqPage = typeof reqRef?.page_no === "number" ? (reqRef.page_no as number) : null;
            const quoPage = typeof quoRef?.page_no === "number" ? (quoRef.page_no as number) : null;
            return (
              <li key={i} className="font-mono text-[11px] text-[var(--ink-900)]">
                {line !== undefined && <>line {String(line)} · </>}
                {attr || (e.note as string | undefined) || JSON.stringify(e)}
                {quoted !== undefined && (
                  <span className="text-[var(--ink-600)]"> · quoted: {quoted}</span>
                )}
                {reason && <span className="text-[var(--ink-600)]"> · {reason}</span>}
                {(reqLabel || quoLabel) && (
                  <span className="ml-2 inline-flex items-center gap-2">
                    <EvidenceOrInert rowId={boqId} side="req" page={reqPage} label={reqLabel} />
                    <EvidenceOrInert rowId={quoId} side="quo" page={quoPage} label={quoLabel} />
                  </span>
                )}
              </li>
            );
          })}
          {entries.length > 6 && (
            <li className="font-mono text-[11px] text-[var(--ink-400)]">
              +{entries.length - 6} more
            </li>
          )}
        </ul>
      )}
    </div>
  );
}

// ============================================================================
// DecisionTrace — score components, weights, weighted total, eligibility.
// ============================================================================

const SCORE_COMPONENTS: { key: "cost" | "compliance" | "delivery" | "warranty" | "risk"; label: string }[] = [
  { key: "cost", label: "COST" },
  { key: "compliance", label: "COMPLIANCE" },
  { key: "delivery", label: "DELIVERY" },
  { key: "warranty", label: "WARRANTY" },
  { key: "risk", label: "RISK" },
];

function DecisionTraceSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const q = useQuery<ScoresResponse>({
    queryKey: ["project-scores", projectId],
    queryFn: ({ signal }) => getScores(projectId, signal),
    enabled,
  });

  const suppliers = q.data?.suppliers ?? [];
  const empty = q.isSuccess && suppliers.length === 0;

  return (
    <Panel>
      <PanelHeader
        label="DECISIONTRACE"
        meta={
          q.isFetching
            ? "SYNCING"
            : `${suppliers.length} SUPPLIER${suppliers.length === 1 ? "" : "S"}`
        }
      />
      <PanelBody>
        <p
          className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]"
          role="note"
        >
          {q.data?.disclaimer ?? DECISION_TRACE_DISCLAIMER}
        </p>

        {q.isLoading ? (
          <p className="py-6 text-sm text-[var(--ink-600)]">Loading scores…</p>
        ) : q.isError ? (
          <ErrorNotice
            title="Could not load DecisionTrace scores"
            detail={q.error instanceof Error ? q.error.message : String(q.error)}
          />
        ) : empty ? (
          <EmptyState
            title="No scoreable suppliers yet"
            description="Confirm matches and run SpecCheck first so DecisionTrace has a basis to score."
          />
        ) : (
          <>
            <div className="mb-3 flex flex-wrap items-baseline gap-4 text-[12px]">
              <div>
                <span className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
                  cost basis
                </span>{" "}
                <span className="font-mono text-[12px]" data-testid="cost-basis">
                  {q.data?.cost_basis ?? "—"}
                </span>
              </div>
              <div>
                <span className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
                  weights
                </span>{" "}
                <span className="font-mono text-[12px]" data-testid="weights">
                  {SCORE_COMPONENTS.map(
                    (c) => `${c.key} ${q.data?.weights?.[c.key] ?? "—"}`,
                  ).join(" · ")}
                </span>
              </div>
            </div>
            <table className="w-full border-collapse text-[13px]">
              <thead>
                <tr className="border-b border-[var(--rule)] text-left">
                  <Th>SUPPLIER</Th>
                  {SCORE_COMPONENTS.map((c) => (
                    <Th key={c.key} className="w-[9%] text-right">
                      {c.label}
                    </Th>
                  ))}
                  <Th className="w-[12%] text-right">WEIGHTED</Th>
                  <Th className="w-[14%]">ELIGIBILITY</Th>
                </tr>
              </thead>
              <tbody>
                {suppliers.map((s) => (
                  <ScoreRow key={s.supplier_id} score={s} />
                ))}
              </tbody>
            </table>
          </>
        )}
      </PanelBody>
    </Panel>
  );
}

function ScoreRow({ score }: { score: ScoresResponse["suppliers"][number] }) {
  return (
    <tr
      className="border-b border-[var(--rule)] last:border-b-0 align-top"
      data-supplier-id={score.supplier_id}
      data-scoreable={String(score.scoreable)}
    >
      <Td>
        <div className="font-medium text-[var(--ink-900)]">{score.supplier_name}</div>
        {!score.scoreable && (
          <div className="mt-1 font-mono text-[11px] text-[var(--flag-risk)]">
            not scoreable
          </div>
        )}
      </Td>
      {SCORE_COMPONENTS.map((c) => {
        const comp = score[c.key];
        return (
          <Td key={c.key} className="text-right font-mono text-[12px] tabular-nums">
            {comp.value ?? (
              <span
                title={comp.uncomputable_reason ?? undefined}
                className="text-[var(--ink-400)]"
              >
                —
              </span>
            )}
          </Td>
        );
      })}
      <Td className="text-right font-mono text-[12px] tabular-nums">
        {score.weighted_score ?? (
          <span className="text-[var(--ink-400)]" title={score.incomputable_reasons.join(" · ")}>
            —
          </span>
        )}
      </Td>
      <Td>
        <StatusPill kind={eligibilityKind(score.eligibility.status)}>
          {score.eligibility.status}
        </StatusPill>
      </Td>
    </tr>
  );
}

// ============================================================================
// BidLevel — commercial comparison matrix (read-only).
// Ranks nothing: uncomparable cells are surfaced honestly, not scored.
// ============================================================================

function costBasisKind(basis: string): StatusKind {
  if (basis === "landed") return "ok";
  if (basis === "quoted") return "unknown";
  return "risk"; // uncomputable / mixed
}

function BidLevelSection({
  projectId,
  enabled,
}: {
  projectId: string;
  enabled: boolean;
}) {
  const bidQuery = useQuery<BidLevelResponse>({
    queryKey: ["project-bidlevel", projectId],
    queryFn: ({ signal }) => getBidLevel(projectId, signal),
    enabled,
  });
  const data = bidQuery.data;

  return (
    <Panel>
      <PanelHeader
        label="BIDLEVEL — COMMERCIAL COMPARISON"
        meta={
          bidQuery.isFetching
            ? "SYNCING"
            : data
              ? `${data.lines.length} LINE${data.lines.length === 1 ? "" : "S"} · ${data.suppliers.length} SUPPLIER${data.suppliers.length === 1 ? "" : "S"}`
              : ""
        }
      />
      <PanelBody className="p-0">
        <div className="border-b border-[var(--rule)] bg-[var(--surface-sunk)] px-5 py-3 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
          {BIDLEVEL_DISCLAIMER}
        </div>
        {bidQuery.isLoading ? (
          <p className="px-5 py-10 text-sm text-[var(--ink-600)]">Loading comparison…</p>
        ) : bidQuery.isError ? (
          <ErrorNotice
            title="Could not load BidLevel"
            detail={bidQuery.error instanceof Error ? bidQuery.error.message : String(bidQuery.error)}
          />
        ) : !data || data.suppliers.length === 0 || data.lines.length === 0 ? (
          <div className="px-5">
            <EmptyState
              title="Nothing to compare yet"
              description="Upload a BOQ and at least one quotation, run Parse items, then confirm matches. BidLevel pivots the confirmed data — nothing is invented."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] border-collapse text-[13px] table-fixed">
              <thead>
                <tr className="border-b border-[var(--rule)] text-left">
                  <Th className="w-[6%]">#</Th>
                  <Th className="w-[12%]">CODE</Th>
                  <Th className="w-[22%]">DESCRIPTION</Th>
                  <Th className="w-[10%] text-right">REQ. QTY</Th>
                  {data.suppliers.map((s) => (
                    <Th key={s.supplier_id}>
                      <div
                        className="flex flex-col gap-1"
                        data-testid={`bidlevel-col-${s.supplier_id}`}
                      >
                        <span className="text-[var(--ink-900)]">{s.supplier_name}</span>
                        <div className="inline-flex items-center gap-2">
                          <StatusPill kind={eligibilityKind(s.eligibility)}>
                            {s.eligibility}
                          </StatusPill>
                          <StatusPill kind={costBasisKind(s.cost_basis_summary)}>
                            {s.cost_basis_summary}
                          </StatusPill>
                        </div>
                      </div>
                    </Th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.lines.map((row) => (
                  <tr
                    key={row.boq_item_id}
                    className="border-b border-[var(--rule)] last:border-b-0 align-top"
                    data-testid={`bidlevel-row-${row.boq_item_id}`}
                    data-boq-line={row.line_no}
                  >
                    <Td className="font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                      {row.line_no}
                    </Td>
                    <Td className="font-mono text-[12px] text-[var(--ink-600)] truncate" title={row.item_code ?? undefined}>
                      {row.item_code ?? "—"}
                    </Td>
                    <Td>
                      <div className="text-[var(--ink-900)] truncate" title={row.description ?? undefined}>
                        {row.description ?? "—"}
                      </div>
                      {row.warnings.length > 0 && (
                        <div className="mt-1 font-mono text-[11px] text-[var(--flag-risk)]">
                          {row.warnings.join(" · ")}
                        </div>
                      )}
                    </Td>
                    <Td className="text-right font-mono text-[12px] tabular-nums">
                      {row.required_quantity ?? "—"} {row.required_unit ?? ""}
                    </Td>
                    {row.cells.map((cell, idx) => (
                      <BidLevelCellTd
                        key={`${row.boq_item_id}:${data.suppliers[idx].supplier_id}`}
                        cell={cell}
                        testId={`bidlevel-cell-${row.boq_item_id}-${data.suppliers[idx].supplier_id}`}
                      />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </PanelBody>
    </Panel>
  );
}

function BidLevelCellTd({
  cell,
  testId,
}: {
  cell: import("@/lib/api").BidLevelCell | null;
  testId: string;
}) {
  if (!cell) {
    return (
      <Td>
        <span
          className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-400)]"
          data-testid={testId}
        >
          — not quoted
        </span>
      </Td>
    );
  }
  const uncomparable = cell.uncomparable_reasons.length > 0;
  return (
    <Td
      className={
        uncomparable ? "border-l-2 border-[var(--flag-risk)] pl-2" : undefined
      }
    >
      <div
        className="flex flex-col gap-1"
        data-testid={testId}
        data-cost-basis={cell.cost_basis}
      >
        <div className="font-mono text-[12px] tabular-nums text-[var(--ink-900)]">
          {cell.unit_price ?? "—"} {cell.currency ?? ""}
          <span className="text-[var(--ink-400)]">
            {" "}·{" "}{cell.quoted_quantity ?? "—"} {cell.quoted_unit ?? ""}
          </span>
        </div>
        {cell.cost_basis === "landed" && cell.line_landed_total !== null && (
          <div className="font-mono text-[12px] tabular-nums text-[var(--ink-900)]">
            LANDED {cell.line_landed_total} {cell.currency ?? ""}
          </div>
        )}
        {cell.cost_basis === "quoted" && cell.line_quoted_subtotal !== null && (
          <div className="font-mono text-[12px] tabular-nums text-[var(--ink-900)]">
            QUOTED {cell.line_quoted_subtotal} {cell.currency ?? ""}
            {cell.missing_landed_fields.length > 0 && (
              <span className="text-[var(--ink-600)]">
                {" "}· missing {cell.missing_landed_fields.join(", ")}
              </span>
            )}
          </div>
        )}
        {cell.cost_basis === "uncomputable" && (
          <div className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--flag-risk)]">
            uncomparable · {cell.uncomparable_reasons.join(" · ") || "no computable total"}
          </div>
        )}
        <div className="font-mono text-[11px] text-[var(--ink-400)]">
          lead {cell.lead_time_weeks ?? "—"}w · warranty {cell.warranty_months ?? "—"}m
        </div>
        {cell.exclusions && (
          <div className="font-mono text-[11px] italic text-[var(--ink-600)]" title={cell.exclusions}>
            excl: {cell.exclusions.length > 60 ? cell.exclusions.slice(0, 57) + "…" : cell.exclusions}
          </div>
        )}
        <EvidenceOrInert
          rowId={cell.quote_item_id}
          side="quo"
          page={
            typeof cell.source_ref?.page_no === "number"
              ? (cell.source_ref.page_no as number)
              : null
          }
          label={
            typeof cell.source_ref?.page_no === "number"
              ? `QUOTE p.${cell.source_ref.page_no}`
              : null
          }
        />
      </div>
    </Td>
  );
}
