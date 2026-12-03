import { createContext, useContext, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams } from "react-router";
import { ArrowLeft, FileText, RefreshCw } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import EvidenceLink from "@/components/ui/evidence-link";
import EvidenceDialog, {
  type EvidenceViewerTarget,
} from "@/components/ui/evidence-dialog";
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
  extractDocument,
  getBidLevel,
  getRiskGraph,
  getScores,
  listAnomalyFlags,
  listBoqItems,
  listComplianceChecks,
  linkDocumentSupplier,
  listProjectDocuments,
  listProjectMatches,
  listProjects,
  listQuoteItems,
  listSuppliers,
  overrideComplianceCheck,
  parseDocumentItems,
  rejectMatch,
  reviewAnomalyFlag,
  runAnomalyScan,
  runSpecCheck,
  seedProjectAttributes,
  type AttributeSeedResult,
  type LinkSupplierResult,
  type Supplier,
  suggestMatches,
  uploadDocument,
  type AnomalyFlagListResult,
  type AnomalyFlagRead,
  type AnomalyScanResult,
  type BidLevelResponse,
  type BoqItemRead,
  type ComplianceCheckListResult,
  type ComplianceCheckRead,
  type ComplianceOverrideResponse,
  type ComplianceResult,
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
  documentParseStatusToKind,
  formatBytes,
  formatDateTime,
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

  const [viewerTarget, setViewerTarget] = useState<EvidenceViewerTarget | null>(null);
  const evidenceContextValue = useMemo<EvidenceContextValue>(
    () => ({
      resolve({ rowId, side, page, label }) {
        if (!rowId) return null;
        const documentId =
          side === "req"
            ? rootBoqById.get(rowId)?.source_document_id
            : rootQuoteById.get(rowId)?.source_document_id;
        if (!documentId) return null;
        const doc = rootDocumentsById.get(documentId);
        if (!doc || !doc.filename.toLowerCase().endsWith(".pdf")) return null;
        return {
          projectId: id,
          documentId,
          filename: doc.filename,
          page: typeof page === "number" ? page : null,
          label,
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
      setLastActionMsg(
        `Parsed ${res.items_count} row${res.items_count === 1 ? "" : "s"} from ${res.document_type}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["project-documents", id] });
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
        kicker={`PROJECT · ${shortId(id)}`}
        title={project!.name}
        standfirst={project!.description ?? undefined}
        meta={
          <span className="inline-flex items-center gap-3">
            <StatusPill kind={projectStatusToKind(project!.status)}>{project!.status}</StatusPill>
            <span className="font-mono text-[11px] text-[var(--ink-600)] tabular-nums">
              CREATED {formatDateTime(project!.created_at)}
            </span>
          </span>
        }
      />

      <div id="sec-documents" className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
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

      <section id="sec-items"><ItemsSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-matching"><MatchingSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-attribute-seed"><AttributeSeedSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-speccheck"><SpecCheckSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-anomaly"><AnomalySection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-riskgraph"><RiskGraphSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-decisiontrace"><DecisionTraceSection projectId={id} enabled={projectKnown} /></section>
      <section id="sec-bidlevel"><BidLevelSection projectId={id} enabled={projectKnown} /></section>
    </div>
    <EvidenceDialog target={viewerTarget} onClose={() => setViewerTarget(null)} />
    </EvidenceContext.Provider>
  );
}

// ============================================================================
// Attribute seed — upload the two JSON files that enable SpecCheck.
// ============================================================================

function AttributeSeedSection({ projectId, enabled }: { projectId: string; enabled: boolean }) {
  const queryClient = useQueryClient();
  const [boqFile, setBoqFile] = useState<File | null>(null);
  const [dsFile, setDsFile] = useState<File | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [successResult, setSuccessResult] = useState<AttributeSeedResult | null>(null);

  const mut = useMutation<AttributeSeedResult, Error, { boq: File; ds: File }>({
    mutationFn: ({ boq, ds }) => seedProjectAttributes(projectId, boq, ds),
    onSuccess: (res) => {
      setFormError(null);
      setSuccessResult(res);
      setBoqFile(null);
      setDsFile(null);
      // Attribute-driven downstream views need to re-run their queries.
      void queryClient.invalidateQueries({ queryKey: ["project-boq-items", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["project-quote-items", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["project-compliance-checks", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["project-riskgraph", projectId] });
    },
    onError: (err) => {
      setSuccessResult(null);
      if (err instanceof ApiError && err.status === 400 && err.body
          && typeof err.body === "object"
          && (err.body as { detail?: unknown }).detail) {
        const detail = (err.body as { detail?: unknown }).detail;
        if (detail && typeof detail === "object" && Array.isArray((detail as { errors?: unknown }).errors)) {
          const errors = (detail as { errors: string[] }).errors;
          setFormError(`Attribute file validation failed: ${errors.join("; ")}`);
          return;
        }
        if (typeof detail === "string") {
          setFormError(`${err.status} · ${detail}`);
          return;
        }
      }
      setFormError(err instanceof ApiError ? `${err.status} · ${err.message}` : err.message);
    },
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!boqFile || !dsFile) {
      setFormError("Both files are required: BOQ attributes JSON + datasheets JSON.");
      setSuccessResult(null);
      return;
    }
    setFormError(null);
    setSuccessResult(null);
    mut.mutate({ boq: boqFile, ds: dsFile });
  }

  return (
    <Panel>
      <PanelHeader
        label="ATTRIBUTE SEED"
        meta={mut.isPending ? "SEEDING…" : undefined}
      />
      <PanelBody>
        <p className="mb-4 border-l-2 border-[var(--accent)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--ink-600)]">
          Seeding populates <span className="font-mono">BoqItem.attributes</span> + <span className="font-mono">QuoteItem.attributes</span> so SpecCheck has something to evaluate.
          Seeding <strong>does NOT establish compliance</strong> — the subsequent SpecCheck run decides compliant / non_compliant / unknown per attribute.
          Until seeding is done with at least one mandatory attribute, every supplier's eligibility stays <span className="font-mono">"pending"</span> with reason <span className="font-mono">"no_mandatory_attributes_seeded"</span>, and approvals are refused.
        </p>

        <form onSubmit={handleSubmit} className="grid gap-4 md:grid-cols-2" noValidate aria-label="Attribute seed form">
          <Field label="BOQ ATTRIBUTES JSON" htmlFor="seed-boq-file" required>
            <input
              id="seed-boq-file"
              type="file"
              accept=".json,application/json"
              onChange={(e) => setBoqFile(e.target.files?.[0] ?? null)}
              disabled={!enabled || mut.isPending}
              data-testid="attribute-seed-boq-file"
              className={fileInputClass}
            />
          </Field>
          <Field label="DATASHEETS JSON" htmlFor="seed-ds-file" required>
            <input
              id="seed-ds-file"
              type="file"
              accept=".json,application/json"
              onChange={(e) => setDsFile(e.target.files?.[0] ?? null)}
              disabled={!enabled || mut.isPending}
              data-testid="attribute-seed-ds-file"
              className={fileInputClass}
            />
          </Field>

          <div className="md:col-span-2 space-y-3">
            {formError && <InlineError>{formError}</InlineError>}
            {successResult && (
              <InlineSuccess>
                <div className="font-mono text-[12px]">
                  Seeded — BoqItem updated: <strong>{successResult.boq_updated}</strong> · QuoteItem updated: <strong>{successResult.quote_updated}</strong>.
                </div>
                {successResult.warnings.length > 0 && (
                  <ul className="mt-2 list-disc pl-5 font-mono text-[11px] text-[var(--ink-600)]">
                    {successResult.warnings.map((w, i) => (
                      <li key={i} data-testid={`attribute-seed-warning-${i}`}>{w}</li>
                    ))}
                  </ul>
                )}
                <div className="mt-2 font-mono text-[11px] text-[var(--ink-400)]">
                  Run SpecCheck next to produce authoritative compliance rows. Seeding alone does not establish compliance.
                </div>
              </InlineSuccess>
            )}
            <div>
              <Button
                type="submit"
                disabled={!enabled || mut.isPending}
                data-testid="attribute-seed-submit"
              >
                {mut.isPending ? "Seeding…" : "Seed attributes"}
              </Button>
            </div>
          </div>
        </form>
      </PanelBody>
    </Panel>
  );
}

const fileInputClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] file:mr-3 file:rounded-[2px] file:border file:border-[var(--rule)] file:bg-[var(--surface-sunk)] file:px-3 file:py-1 file:text-[11px] file:uppercase file:tracking-[0.1em] disabled:opacity-60";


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
  busyId,
  onExtract,
  onParse,
  onDelete,
}: {
  documents: DocumentSummary[];
  currentSupplierByDoc: Map<string, { id: string; name: string } | null>;
  busyId: string | null;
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
                {shortId(d.id)}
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
                  {d.parse_status}
                </StatusPill>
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
  }

  const runMutation = useMutation<SpecCheckResult, Error, void>({
    mutationFn: () => runSpecCheck(projectId),
    onSuccess: (res) => {
      setActionError(null);
      setLastActionMsg(
        `SpecCheck complete — compliant: ${res.counts_by_result.compliant ?? 0} · non_compliant: ${res.counts_by_result.non_compliant ?? 0} · unknown: ${res.counts_by_result.unknown ?? 0} · preserved: ${res.rows_preserved_reviewed}.`,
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
  }

  const scanMutation = useMutation<AnomalyScanResult, Error, void>({
    mutationFn: () => runAnomalyScan(projectId, "confirmed"),
    onSuccess: (res) => {
      setActionError(null);
      setLastActionMsg(
        `Scan complete — created ${res.flags_created} · updated ${res.flags_updated} · preserved ${res.flags_preserved_reviewed}. Scanned ${res.groups_scanned} peer group${res.groups_scanned === 1 ? "" : "s"}.`,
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
