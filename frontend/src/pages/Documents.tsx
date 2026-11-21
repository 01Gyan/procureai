import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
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
  listProjects,
  uploadDocument,
  ApiError,
  type Document,
  type DocumentType,
  type DocumentUploadInput,
  type Project,
} from "@/lib/api";
import {
  documentParseStatusToKind,
  formatBytes,
  formatDateTime,
  shortId,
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
  const projectsQuery = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });

  const [projectId, setProjectId] = useState<string>("");
  const [docType, setDocType] = useState<DocumentType>("boq");
  const [file, setFile] = useState<File | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [uploaded, setUploaded] = useState<Document[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const uploadMutation = useMutation<Document, Error, DocumentUploadInput>({
    mutationFn: (input) => uploadDocument(input),
    onSuccess: (doc) => {
      setFormError(null);
      setUploaded((prev) => [doc, ...prev]);
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
    onError: (err) => {
      setFormError(
        err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
      );
    },
  });

  const projects = projectsQuery.data ?? [];
  const noProjects = projectsQuery.isSuccess && projects.length === 0;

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
        kicker="DOCUMENTS"
        title="Upload procurement documents"
        standfirst="Attach a BOQ, RFQ, supplier quotation or technical datasheet to a project. Files are stored on the server; parsing is scheduled for the 24 Nov milestone, so uploads land with parse_status = 'pending'."
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader
            label="UPLOADED THIS SESSION"
            meta={`${uploaded.length} FILE${uploaded.length === 1 ? "" : "S"}`}
          />
          <PanelBody className="p-0">
            {uploaded.length === 0 ? (
              <div className="px-5">
                <EmptyState
                  icon={FileText}
                  title="No uploads in this session"
                  description="A GET /documents listing isn't implemented yet. Uploads made in this session are confirmed by their backend record and listed here; previous uploads will appear once the listing endpoint lands."
                />
              </div>
            ) : (
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left">
                    <Th className="w-[12%]">ID</Th>
                    <Th>FILENAME</Th>
                    <Th className="w-[12%]">TYPE</Th>
                    <Th className="w-[14%]">PARSE</Th>
                    <Th className="w-[20%] text-right">UPLOADED</Th>
                  </tr>
                </thead>
                <tbody>
                  {uploaded.map((d) => (
                    <tr
                      key={d.id}
                      className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]"
                    >
                      <Td className="font-mono text-[12px] text-[var(--ink-600)] tabular-nums">
                        {shortId(d.id)}
                      </Td>
                      <Td>
                        <div className="font-medium text-[var(--ink-900)]">{d.filename}</div>
                        <div className="mt-0.5 font-mono text-[11px] text-[var(--ink-400)] tabular-nums">
                          project {shortId(d.project_id)}
                        </div>
                      </Td>
                      <Td className="uppercase font-mono text-[12px] text-[var(--ink-600)]">
                        {d.type}
                      </Td>
                      <Td>
                        <StatusPill kind={documentParseStatusToKind(d.parse_status)}>
                          {d.parse_status}
                        </StatusPill>
                      </Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                        {formatDateTime(d.created_at)}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader label="UPLOAD DOCUMENT" />
          <PanelBody>
            {projectsQuery.isLoading ? (
              <p className="text-sm text-[var(--ink-600)]">Loading projects…</p>
            ) : projectsQuery.isError ? (
              <InlineError>
                Could not load projects —{" "}
                {projectsQuery.error instanceof Error
                  ? projectsQuery.error.message
                  : String(projectsQuery.error)}
              </InlineError>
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
                    accept=".pdf,.xlsx,.xls,.csv,.docx,.doc"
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
                  <InlineSuccess>Upload complete. Parsing is pending.</InlineSuccess>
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
