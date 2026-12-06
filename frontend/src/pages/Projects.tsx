import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { FolderKanban, X } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import { Button } from "@/components/ui/button";
import {
  createProject,
  deleteProject,
  listProjects,
  updateProject,
  ApiError,
  type Project,
  type ProjectCreate,
  type ProjectStatus,
  type ProjectUpdate,
} from "@/lib/api";
import { formatDateTime, humanize, projectStatusToKind, shortId } from "@/lib/format";

const STATUS_OPTIONS: ProjectStatus[] = ["draft", "in_review", "approved", "archived"];

export default function Projects() {
  const queryClient = useQueryClient();

  const { data, isLoading, isError, error, isFetching } = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [status, setStatus] = useState<ProjectStatus>("draft");
  const [formError, setFormError] = useState<string | null>(null);
  const [successId, setSuccessId] = useState<string | null>(null);

  const createMutation = useMutation<Project, Error, ProjectCreate>({
    mutationFn: (payload) => createProject(payload),
    onSuccess: (proj) => {
      setSuccessId(proj.id);
      setFormError(null);
      setName("");
      setDescription("");
      setStatus("draft");
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (err) => {
      setSuccessId(null);
      setFormError(
        err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
      );
    },
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError("Name is required.");
      return;
    }
    createMutation.mutate({
      name: trimmed,
      description: description.trim() ? description.trim() : null,
      status,
    });
  }

  const projects = data ?? [];
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState<ProjectStatus | "">("");
  const [sort, setSort] = useState<"updated" | "created" | "name">("updated");
  const needle = q.trim().toLowerCase();
  const shown = projects
    .filter((p) => !statusFilter || p.status === statusFilter)
    .filter((p) => !needle || p.name.toLowerCase().includes(needle) || p.id.startsWith(needle) ||
      (p.description ?? "").toLowerCase().includes(needle))
    .sort((a, b) => sort === "name" ? a.name.localeCompare(b.name)
      : sort === "created" ? b.created_at.localeCompare(a.created_at)
      : b.updated_at.localeCompare(a.updated_at));
  const countByStatus = (s: ProjectStatus) => projects.filter((p) => p.status === s).length;

  return (
    <div className="space-y-6">
      <PageHeader
        kicker="PROJECTS"
        title="Procurement projects"
        standfirst="Each project is one procurement exercise — a BOQ, the RFQs that went out, and the supplier quotations that came back. Create a project to anchor its documents and decisions."
        meta={
          isFetching ? "SYNCING…" : `${projects.length} RECORD${projects.length === 1 ? "" : "S"}`
        }
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader label="PROJECT LIST" meta={isFetching ? "SYNCING" : `${shown.length} of ${projects.length}`} />
          <PanelBody className="p-0">
            {projects.length > 0 && (
              <div className="flex flex-wrap items-end gap-3 border-b border-[var(--rule)] px-5 py-3">
                <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-[12px] text-[var(--ink-600)]">
                  Search
                  <input
                    type="search"
                    value={q}
                    onChange={(e) => setQ(e.target.value)}
                    placeholder="Name, description or ID"
                    className={fieldClass}
                    data-testid="projects-search"
                  />
                </label>
                <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">
                  Sort by
                  <select value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} className={fieldClass} data-testid="projects-sort">
                    <option value="updated">Last updated</option>
                    <option value="created">Newest first</option>
                    <option value="name">Name A–Z</option>
                  </select>
                </label>
                <div className="flex w-full flex-wrap gap-1.5" role="group" aria-label="Filter by status">
                  {(["", ...STATUS_OPTIONS] as const).map((s) => (
                    <button
                      key={s || "all"}
                      type="button"
                      aria-pressed={statusFilter === s}
                      onClick={() => setStatusFilter(s)}
                      data-testid={`projects-filter-${s || "all"}`}
                      className={
                        "rounded-[2px] border px-2.5 py-1 text-[12px] " +
                        (statusFilter === s
                          ? "border-[var(--ink-900)] bg-[var(--ink-900)] text-[var(--surface-panel)]"
                          : "border-[var(--rule)] text-[var(--ink-600)] hover:bg-[var(--surface-sunk)]")
                      }
                    >
                      {s ? humanize(s) : "All"} <span className="font-mono tabular-nums">{s ? countByStatus(s) : projects.length}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {isLoading ? (
              <p className="px-5 py-10 text-sm text-[var(--ink-600)]">Loading projects…</p>
            ) : isError ? (
              <ErrorNotice
                title="Could not load projects"
                detail={error instanceof Error ? error.message : String(error)}
              />
            ) : projects.length === 0 ? (
              <div className="px-5">
                <EmptyState
                  icon={FolderKanban}
                  title="No projects yet"
                  description="Create the first project with the form on the right. Nothing in this list is fabricated — rows appear only after the backend confirms the write."
                />
              </div>
            ) : (
              shown.length === 0 ? (
                <p className="px-5 py-8 text-[13px] text-[var(--ink-600)]" data-testid="projects-no-match">
                  No project matches these filters.{" "}
                  <button type="button" className="underline underline-offset-4" onClick={() => { setQ(""); setStatusFilter(""); }}>
                    Clear filters
                  </button>
                </p>
              ) : <ProjectTable projects={shown} />
            )}
            <RowActionFeedback />
          </PanelBody>
        </Panel>

        <Panel id="create" className="scroll-mt-6 self-start">
          <PanelHeader label="CREATE PROJECT" />
          <PanelBody>
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Field label="NAME" htmlFor="project-name" required>
                <input
                  id="project-name"
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={200}
                  autoComplete="off"
                  className={fieldClass}
                  disabled={createMutation.isPending}
                />
              </Field>
              <Field label="DESCRIPTION" htmlFor="project-description">
                <textarea
                  id="project-description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={3}
                  maxLength={10_000}
                  className={fieldClass}
                  disabled={createMutation.isPending}
                />
              </Field>
              <Field label="STATUS" htmlFor="project-status">
                <select
                  id="project-status"
                  value={status}
                  onChange={(e) => setStatus(e.target.value as ProjectStatus)}
                  className={fieldClass}
                  disabled={createMutation.isPending}
                >
                  {STATUS_OPTIONS.map((s) => (
                    <option key={s} value={s}>
                      {s.replace("_", " ")}
                    </option>
                  ))}
                </select>
              </Field>

              {formError && <InlineError>{formError}</InlineError>}
              {successId && (
                <InlineSuccess>
                  Created — id <span className="font-mono">{shortId(successId)}</span>.
                </InlineSuccess>
              )}

              <Button type="submit" disabled={createMutation.isPending}>
                {createMutation.isPending ? "Saving…" : "Create project"}
              </Button>
            </form>
          </PanelBody>
        </Panel>
      </div>
    </div>
  );
}

// Row-level feedback (success/error) is published as DOM events so this stays
// out of the parent's state shape while keeping the ProjectTable self-contained.
const ROW_ACTION_EVENT = "procureai:project-action";
type RowActionKind = "edit-success" | "delete-success" | "edit-error" | "delete-error";
interface RowActionEvent { kind: RowActionKind; projectName: string; detail?: string }
function emitRowAction(ev: RowActionEvent) {
  window.dispatchEvent(new CustomEvent(ROW_ACTION_EVENT, { detail: ev }));
}

function RowActionFeedback() {
  const [msg, setMsg] = useState<RowActionEvent | null>(null);
  useEffect(() => {
    function on(e: Event) {
      setMsg((e as CustomEvent<RowActionEvent>).detail);
      const t = setTimeout(() => setMsg(null), 6000);
      return () => clearTimeout(t);
    }
    window.addEventListener(ROW_ACTION_EVENT, on);
    return () => window.removeEventListener(ROW_ACTION_EVENT, on);
  }, []);
  if (!msg) return null;
  const isErr = msg.kind.endsWith("-error");
  const text =
    msg.kind === "edit-success" ? `Updated: ${msg.projectName}` :
    msg.kind === "delete-success" ? `Deleted: ${msg.projectName}` :
    `${msg.kind === "edit-error" ? "Edit failed" : "Delete blocked"} — ${msg.projectName}${msg.detail ? ` · ${msg.detail}` : ""}`;
  return (
    <div className="px-5 py-3" data-testid="row-action-feedback">
      {isErr ? <InlineError>{text}</InlineError> : <InlineSuccess>{text}</InlineSuccess>}
    </div>
  );
}

function ProjectTable({ projects }: { projects: Project[] }) {
  const [editTarget, setEditTarget] = useState<Project | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  return (
    <>
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-[var(--rule)] text-left">
            <Th className="w-[12%]">ID</Th>
            <Th>NAME</Th>
            <Th className="w-[13%]">STATUS</Th>
            <Th className="w-[18%] text-right">UPDATED</Th>
            <Th className="w-[15%] text-right">ACTION</Th>
          </tr>
        </thead>
        <tbody>
          {projects.map((p) => (
            <tr
              key={p.id}
              data-testid={`project-row-${p.id}`}
              className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]"
            >
              <Td className="font-mono text-[12px] text-[var(--ink-600)] tabular-nums">
                {p.display_id ?? shortId(p.id)}
              </Td>
              <Td>
                <Link
                  to={`/projects/${p.id}`}
                  className="font-medium text-[var(--ink-900)] underline-offset-4 hover:underline hover:text-[var(--accent)]"
                >
                  {p.name}
                </Link>
                {p.description && (
                  <div className="mt-0.5 line-clamp-1 text-[12px] text-[var(--ink-400)]">
                    {p.description}
                  </div>
                )}
              </Td>
              <Td>
                <StatusPill kind={projectStatusToKind(p.status)}>{p.status}</StatusPill>
              </Td>
              <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                {formatDateTime(p.updated_at)}
                <div className="text-[11px] text-[var(--ink-400)]">created {formatDateTime(p.created_at)}</div>
              </Td>
              <Td className="text-right">
                <div className="inline-flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setEditTarget(p)}
                    data-testid={`project-edit-${p.id}`}
                  >
                    Edit
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setDeleteTarget(p)}
                    data-testid={`project-delete-${p.id}`}
                  >
                    Delete
                  </Button>
                </div>
              </Td>
            </tr>
          ))}
        </tbody>
      </table>
      {editTarget && (
        <EditProjectDialog
          project={editTarget}
          onClose={() => setEditTarget(null)}
        />
      )}
      {deleteTarget && (
        <DeleteProjectDialog
          project={deleteTarget}
          onClose={() => setDeleteTarget(null)}
        />
      )}
    </>
  );
}

function DialogShell({
  title,
  onClose,
  children,
  testid,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  testid: string;
}) {
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={title}
      data-testid={testid}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ink-900)]/60 p-6"
      onClick={onClose}
    >
      <div className="w-full max-w-md" onClick={(e) => e.stopPropagation()}>
        <Panel>
          <PanelHeader
            label={title}
            meta={
              <button
                type="button"
                onClick={onClose}
                aria-label="Close dialog"
                data-testid={`${testid}-close`}
                className="rounded-[2px] p-1 text-[var(--ink-600)] hover:bg-[var(--surface-sunk)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
              >
                <X className="h-4 w-4" />
              </button>
            }
          />
          <PanelBody>{children}</PanelBody>
        </Panel>
      </div>
    </div>
  );
}

function EditProjectDialog({
  project,
  onClose,
}: {
  project: Project;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const [status, setStatus] = useState<ProjectStatus>(project.status as ProjectStatus);
  const [err, setErr] = useState<string | null>(null);
  const mut = useMutation<Project, Error, ProjectUpdate>({
    mutationFn: (payload) => updateProject(project.id, payload),
    onSuccess: (p) => {
      emitRowAction({ kind: "edit-success", projectName: p.name });
      void qc.invalidateQueries({ queryKey: ["projects"] });
      onClose();
    },
    onError: (e) => {
      const msg = e instanceof ApiError ? `${e.status} · ${e.message}` : e.message;
      setErr(msg);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setErr("Name is required.");
      return;
    }
    setErr(null);
    mut.mutate({
      name: trimmed,
      description: description.trim() ? description.trim() : null,
      status,
    });
  }

  return (
    <DialogShell title="EDIT PROJECT" onClose={onClose} testid="project-edit-dialog">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field label="NAME" htmlFor="edit-name" required>
          <input
            id="edit-name"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={200}
            autoFocus
            className={fieldClass}
            disabled={mut.isPending}
            data-testid="project-edit-name"
          />
        </Field>
        <Field label="DESCRIPTION" htmlFor="edit-description">
          <textarea
            id="edit-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={3}
            maxLength={10_000}
            className={fieldClass}
            disabled={mut.isPending}
            data-testid="project-edit-description"
          />
        </Field>
        <Field label="STATUS" htmlFor="edit-status">
          <select
            id="edit-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as ProjectStatus)}
            className={fieldClass}
            disabled={mut.isPending}
            data-testid="project-edit-status"
          >
            {STATUS_OPTIONS.map((s) => (
              <option key={s} value={s}>
                {s.replace("_", " ")}
              </option>
            ))}
          </select>
        </Field>
        {err && <InlineError>{err}</InlineError>}
        <div className="flex items-center gap-2">
          <Button type="submit" disabled={mut.isPending} data-testid="project-edit-save">
            {mut.isPending ? "Saving…" : "Save changes"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={mut.isPending}
            data-testid="project-edit-cancel"
          >
            Cancel
          </Button>
        </div>
      </form>
    </DialogShell>
  );
}

function DeleteProjectDialog({
  project,
  onClose,
}: {
  project: Project;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [err, setErr] = useState<string | null>(null);
  const mut = useMutation<void, Error, void>({
    mutationFn: () => deleteProject(project.id),
    onSuccess: () => {
      emitRowAction({ kind: "delete-success", projectName: project.name });
      void qc.invalidateQueries({ queryKey: ["projects"] });
      onClose();
    },
    onError: (e) => {
      // 409 carries a structured body with dependent counts — surface them
      // honestly so the user understands why delete is refused.
      if (e instanceof ApiError && e.status === 409) {
        const body = e.body as { detail?: { dependent_counts?: Record<string, number> } } | undefined;
        const counts = body?.detail?.dependent_counts;
        const parts = counts ? Object.entries(counts).map(([k, v]) => `${k}: ${v}`) : [];
        const detail = parts.length ? `has ${parts.join(", ")}` : "has dependent data";
        setErr(`Cannot delete — project ${detail}. Archive it instead (Edit → status = archived) or remove its documents first.`);
        emitRowAction({ kind: "delete-error", projectName: project.name, detail });
        return;
      }
      const msg = e instanceof ApiError ? `${e.status} · ${e.message}` : e.message;
      setErr(msg);
      emitRowAction({ kind: "delete-error", projectName: project.name, detail: msg });
    },
  });

  return (
    <DialogShell title="DELETE PROJECT" onClose={onClose} testid="project-delete-dialog">
      <div className="space-y-4">
        <p className="text-[13px] text-[var(--ink-900)]">
          Delete <span className="font-mono font-medium">{project.name}</span>?
          <span className="mt-1 block text-[12px] text-[var(--ink-600)]">
            This cannot be undone. If the project has documents, item matches, SpecCheck
            rows, anomaly flags, or reviewer decisions, deletion is refused — archive it
            instead to retire safely.
          </span>
        </p>
        {err && <InlineError>{err}</InlineError>}
        <div className="flex items-center gap-2">
          <Button
            type="button"
            onClick={() => mut.mutate()}
            disabled={mut.isPending}
            data-testid="project-delete-confirm"
          >
            {mut.isPending ? "Deleting…" : "Delete"}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={mut.isPending}
            data-testid="project-delete-cancel"
          >
            Cancel
          </Button>
        </div>
      </div>
    </DialogShell>
  );
}

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

export function Field({
  label,
  htmlFor,
  required,
  children,
}: {
  label: string;
  htmlFor: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label
        htmlFor={htmlFor}
        className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]"
      >
        {label}
        {required && <span className="ml-1 text-[var(--accent)]">*</span>}
      </label>
      {children}
    </div>
  );
}

export function Th({
  children,
  className = "",
  ...rest
}: React.ThHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th
      {...rest}
      className={`px-5 py-2 font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-[var(--ink-600)] ${className}`}
    >
      {children}
    </th>
  );
}

export function Td({
  children,
  className = "",
  ...rest
}: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td {...rest} className={`px-5 py-3 align-top ${className}`}>
      {children}
    </td>
  );
}

export function InlineError({ children }: { children: React.ReactNode }) {
  return (
    <div className="border-l-2 border-[var(--flag-risk)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--flag-risk)]">
      {children}
    </div>
  );
}

export function InlineSuccess({ children }: { children: React.ReactNode }) {
  return (
    <div className="border-l-2 border-[var(--flag-ok)] bg-[var(--surface-sunk)] px-3 py-2 text-[12px] text-[var(--flag-ok)]">
      {children}
    </div>
  );
}

export function ErrorNotice({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="px-5 py-8">
      <p className="font-serif text-[18px] italic text-[var(--flag-risk)]">{title}</p>
      {detail && (
        <p className="mt-2 font-mono text-[12px] text-[var(--ink-600)]">{detail}</p>
      )}
    </div>
  );
}
