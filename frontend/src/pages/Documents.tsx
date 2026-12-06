import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { FileText } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import { Button } from "@/components/ui/button";
import {
  Field,
  Td,
  Th,
  InlineError,
  InlineSuccess,
} from "@/pages/Projects";
import {
  documentContentUrl,
  listProjectDocuments,
  uploadDocument,
  ApiError,
  type Document,
  type DocumentType,
  type DocumentUploadInput,
} from "@/lib/api";
import { usePerProject } from "@/lib/usePerProject";
import {
  documentParseStatusToKind,
  formatBytes,
  documentTypeLabel,
  formatDateTime,
  humanize,
} from "@/lib/format";

const DOC_TYPES: { value: DocumentType; label: string }[] = [
  { value: "boq", label: "BOQ" },
  { value: "rfq", label: "RFQ" },
  { value: "quotation", label: "Quotation" },
  { value: "datasheet", label: "Datasheet" },
];

const MAX_SIZE_MB = 25; // mirrors backend MAX_FILE_SIZE_BYTES

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

export default function Documents() {
  const queryClient = useQueryClient();
  const { projectsQuery, rows, isLoading, failed } = usePerProject("project-documents", listProjectDocuments);
  const projects = projectsQuery.data ?? [];
  const noProjects = projectsQuery.isSuccess && projects.length === 0;

  const [q, setQ] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>(
    () => new URLSearchParams(window.location.search).get("type") ?? "",
  );
  const [projectFilter, setProjectFilter] = useState("");

  const [projectId, setProjectId] = useState<string>("");
  const [docType, setDocType] = useState<DocumentType>("boq");
  const [file, setFile] = useState<File | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [lastUpload, setLastUpload] = useState<Document | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const uploadMutation = useMutation<Document, Error, DocumentUploadInput>({
    mutationFn: (input) => uploadDocument(input),
    onSuccess: (doc) => {
      setFormError(null);
      setLastUpload(doc);
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      void queryClient.invalidateQueries({ queryKey: ["project-documents", doc.project_id] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard-summary"] });
    },
    onError: (err) => {
      setLastUpload(null);
      setFormError(
        err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
      );
    },
  });

  const needle = q.trim().toLowerCase();
  const all = rows.flatMap(({ project, query }) =>
    (query?.data ?? []).map((d) => ({ ...d, projectName: project.name })),
  );
  const shown = all
    .filter((d) => !typeFilter || d.type === typeFilter)
    .filter((d) => !projectFilter || d.project_id === projectFilter)
    .filter((d) => !needle || d.filename.toLowerCase().includes(needle) || d.projectName.toLowerCase().includes(needle))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!projectId) {
      setFormError("Select a project.");
      return;
    }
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
    uploadMutation.mutate({ project_id: projectId, type: docType, file });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Documents"
        standfirst="Every BOQ, RFQ, supplier quotation and datasheet held by this organisation, across all projects. Open a document to read the source, or go to its project to parse and check it."
        meta={isLoading ? "LOADING…" : `${all.length} FILE${all.length === 1 ? "" : "S"}`}
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader label="DOCUMENT LIBRARY" meta={`${shown.length} shown`} />
          <PanelBody className="p-0">
            <div className="flex flex-wrap items-end gap-3 border-b border-[var(--rule)] px-5 py-3">
              <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-[12px] text-[var(--ink-600)]">
                Search
                <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="File or project name"
                  className={fieldClass} data-testid="documents-search" />
              </label>
              <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">
                Type
                <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)} className={fieldClass} data-testid="documents-type">
                  <option value="">All types</option>
                  {DOC_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">
                Project
                <select value={projectFilter} onChange={(e) => setProjectFilter(e.target.value)} className={fieldClass} data-testid="documents-project">
                  <option value="">All projects</option>
                  {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </label>
            </div>
            {failed.length > 0 && (
              <p role="alert" className="border-b border-[var(--rule)] px-5 py-2 text-[12px] text-[var(--flag-risk)]">
                Documents for {failed.map((p) => p.name).join(", ")} could not be loaded.
              </p>
            )}
            {projectsQuery.isError ? (
              <InlineError>Could not load projects.</InlineError>
            ) : isLoading ? (
              <p className="px-5 py-8 text-[13px] text-[var(--ink-600)]">Loading documents…</p>
            ) : shown.length === 0 ? (
              <div className="px-5">
                <EmptyState
                  icon={FileText}
                  title={all.length === 0 ? "No documents yet" : "No document matches these filters"}
                  description={all.length === 0 ? "Upload a BOQ, RFQ, quotation or datasheet with the form on the right." : "Change the search, type or project filter."}
                />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-[13px]" data-testid="documents-table">
                  <thead>
                    <tr className="border-b border-[var(--rule)] text-left">
                      <Th>FILE</Th>
                      <Th className="w-[12%]">TYPE</Th>
                      <Th className="w-[14%]">PARSE</Th>
                      <Th className="w-[20%] text-right">UPLOADED</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((d) => (
                      <tr key={d.id} className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]">
                        <Td>
                          <a href={documentContentUrl(d.project_id, d.id)} target="_blank" rel="noreferrer"
                            className="font-medium text-[var(--ink-900)] underline-offset-4 hover:underline">
                            {d.filename}
                          </a>
                          <div className="mt-0.5 text-[12px] text-[var(--ink-400)]">
                            <Link to={`/projects/${d.project_id}#sec-documents`} className="underline-offset-4 hover:underline">{d.projectName}</Link>
                          </div>
                        </Td>
                        <Td className="text-[12px] text-[var(--ink-600)]">{documentTypeLabel(d.type)}</Td>
                        <Td>
                          <StatusPill kind={documentParseStatusToKind(d.parse_status)}>{humanize(d.parse_status)}</StatusPill>
                        </Td>
                        <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                          {formatDateTime(d.created_at)}
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </PanelBody>
        </Panel>

        <Panel className="self-start">
          <PanelHeader label="UPLOAD DOCUMENT" />
          <PanelBody>
            {projectsQuery.isLoading ? (
              <p className="text-sm text-[var(--ink-600)]">Loading projects…</p>
            ) : noProjects ? (
              <EmptyState
                title="No projects available"
                description="Create a project first, then return here to upload documents."
              />
            ) : (
              <form onSubmit={handleSubmit} className="space-y-4" noValidate>
                <Field label="PROJECT" htmlFor="doc-project" required>
                  <select
                    id="doc-project"
                    value={projectId}
                    onChange={(e) => setProjectId(e.target.value)}
                    className={fieldClass}
                    disabled={uploadMutation.isPending}
                  >
                    <option value="">— select a project —</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="DOCUMENT TYPE" htmlFor="doc-type" required>
                  <select
                    id="doc-type"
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
                <Field label="FILE" htmlFor="doc-file" required>
                  <input
                    id="doc-file"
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
                    Allowed: PDF, XLSX, XLS, CSV, DOCX. Max {MAX_SIZE_MB} MB.
                  </p>
                </Field>

                {formError && <InlineError>{formError}</InlineError>}
                {lastUpload && !formError && (
                  <InlineSuccess>Uploaded {lastUpload.filename}. Parse it from its project page.</InlineSuccess>
                )}

                <Button type="submit" disabled={uploadMutation.isPending}>
                  {uploadMutation.isPending ? "Uploading…" : "Upload"}
                </Button>
              </form>
            )}
          </PanelBody>
        </Panel>
      </div>
    </div>
  );
}
