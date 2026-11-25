import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { FolderKanban } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import { Button } from "@/components/ui/button";
import {
  createProject,
  listProjects,
  ApiError,
  type Project,
  type ProjectCreate,
  type ProjectStatus,
} from "@/lib/api";
import { formatDateTime, projectStatusToKind, shortId } from "@/lib/format";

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
          <PanelHeader label="PROJECT LIST" meta={isFetching ? "SYNCING" : undefined} />
          <PanelBody className="p-0">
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
              <ProjectTable projects={projects} />
            )}
          </PanelBody>
        </Panel>

        <Panel>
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

function ProjectTable({ projects }: { projects: Project[] }) {
  return (
    <table className="w-full border-collapse text-[13px]">
      <thead>
        <tr className="border-b border-[var(--rule)] text-left">
          <Th className="w-[15%]">ID</Th>
          <Th>NAME</Th>
          <Th className="w-[15%]">STATUS</Th>
          <Th className="w-[25%] text-right">CREATED</Th>
        </tr>
      </thead>
      <tbody>
        {projects.map((p) => (
          <tr
            key={p.id}
            className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]"
          >
            <Td className="font-mono text-[12px] text-[var(--ink-600)] tabular-nums">
              {shortId(p.id)}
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
              {formatDateTime(p.created_at)}
            </Td>
          </tr>
        ))}
      </tbody>
    </table>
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
