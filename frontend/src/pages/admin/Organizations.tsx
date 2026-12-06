import { useMemo, useState, type FormEvent } from "react";
import { useQuery, useMutation, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import {
  Plus, Search, Pencil, PowerOff, Power,
  ChevronLeft, ChevronRight, X, RotateCcw, Users,
} from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  listOrganizations,
  createOrganization,
  updateOrganization,
  suspendOrganization,
  activateOrganization,
  listOrganizationMembers,
  type OrganizationKind,
  type OrganizationStatus,
  type OrganizationSummary,
  type OrganizationListResponse,
} from "@/lib/api";
import { useIsSuperAdmin } from "@/lib/roles";

const PAGE_SIZE = 20;

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

type KindFilter = OrganizationKind | "";
type StatusFilter = OrganizationStatus | "";

interface LifecycleDialog {
  org: OrganizationSummary;
  action: "suspend" | "activate";
}

export default function Organizations() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<KindFilter>("");
  const [status, setStatus] = useState<StatusFilter>("");
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [editOpen, setEditOpen] = useState<OrganizationSummary | null>(null);
  const [membersOf, setMembersOf] = useState<OrganizationSummary | null>(null);
  const [confirmOpen, setConfirmOpen] = useState<LifecycleDialog | null>(null);
  const [flash, setFlash] = useState<string>("");

  const params = useMemo(
    () => ({
      q: q.trim() || undefined,
      kind: kind || undefined,
      status: status || undefined,
      page,
      page_size: PAGE_SIZE,
    }),
    [q, kind, status, page],
  );

  const query = useQuery<OrganizationListResponse>({
    queryKey: ["admin-orgs", params],
    queryFn: ({ signal }) => listOrganizations(params, signal),
    placeholderData: keepPreviousData,
  });

  function refresh() {
    qc.invalidateQueries({ queryKey: ["admin-orgs"] });
  }

  function setPageTo(next: number) {
    const tp = query.data?.total_pages ?? 1;
    setPage(Math.max(1, Math.min(next, Math.max(1, tp))));
  }

  // Admin may view organizations; only Super Admin may change them (backend-enforced).
  const canManage = useIsSuperAdmin();
  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const totalPages = query.data?.total_pages ?? 0;

  return (
    <div
      className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8"
      data-testid="admin-orgs-root"
    >
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Organizations"
        standfirst={canManage
          ? "Create and manage Buyer and Supplier tenants. The Platform tenant is never shown here."
          : "Buyer and Supplier tenants. Only the Super Admin can change organizations."}
        actions={canManage ? (
          <Button
            data-testid="admin-orgs-new"
            onClick={() => setCreateOpen(true)}
          >
            <Plus className="h-4 w-4" /> New organization
          </Button>
        ) : undefined}
      />

      {flash && (
        <div
          role="status"
          data-testid="admin-orgs-flash"
          className="rounded-[2px] border border-[var(--rule)] bg-[var(--surface-sunk)] px-4 py-2 text-[13px] text-[var(--ink-900)]"
        >
          {flash}
        </div>
      )}

      <Panel>
        <PanelHeader
          label="ORGANIZATIONS"
          meta={total > 0 ? `${total} match${total === 1 ? "" : "es"}` : undefined}
        />
        <PanelBody>
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <label className="flex min-w-[220px] flex-1 flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Search
              </span>
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-400)]" />
                <input
                  data-testid="admin-orgs-search"
                  className={`${fieldClass} pl-8`}
                  type="search"
                  placeholder="Name contains…"
                  value={q}
                  onChange={(e) => { setQ(e.target.value); setPage(1); }}
                />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Kind
              </span>
              <select
                data-testid="admin-orgs-kind"
                className={fieldClass}
                value={kind}
                onChange={(e) => {
                  setKind(e.target.value as KindFilter);
                  setPage(1);
                }}
              >
                <option value="">All</option>
                <option value="buyer">Buyer</option>
                <option value="supplier">Supplier</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Status
              </span>
              <select
                data-testid="admin-orgs-status"
                className={fieldClass}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value as StatusFilter);
                  setPage(1);
                }}
              >
                <option value="">All</option>
                <option value="active">Active</option>
                <option value="suspended">Suspended</option>
              </select>
            </label>
            <div className="ml-auto">
              <Button
                size="sm"
                variant="outline"
                aria-label="Reset filters"
                title="Reset filters"
                data-testid="admin-orgs-reset"
                disabled={q === "" && kind === "" && status === "" && page === 1}
                onClick={() => {
                  setQ("");
                  setKind("");
                  setStatus("");
                  setPage(1);
                }}
              >
                <RotateCcw className="h-4 w-4" />
              </Button>
            </div>
          </div>

          {query.isLoading && (
            <p
              data-testid="admin-orgs-loading"
              className="py-10 text-center font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
            >
              Loading organizations…
            </p>
          )}

          {query.isError && (
            <div
              data-testid="admin-orgs-error"
              role="alert"
              className="flex flex-col items-start gap-2 py-6"
            >
              <p className="text-[13px] text-[var(--flag-risk,#9b2a2a)]">
                Unable to load organizations.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => query.refetch()}
                data-testid="admin-orgs-retry"
              >
                Try again
              </Button>
            </div>
          )}

          {!query.isLoading && !query.isError && items.length === 0 && (
            <p
              data-testid="admin-orgs-empty"
              className="py-10 text-center text-[13px] text-[var(--ink-600)]"
            >
              No organizations match the current filters.
            </p>
          )}

          {!query.isLoading && items.length > 0 && (
            <div className="overflow-x-auto">
              <table
                data-testid="admin-orgs-table"
                className="w-full border-collapse text-[13px]"
              >
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                    <th className="py-2 pr-4">Name</th>
                    <th className="py-2 pr-4">ID</th>
                    <th className="py-2 pr-4">Kind</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Created</th>
                    <th className="py-2 pr-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((org) => (
                    <tr
                      key={org.id}
                      data-testid={`admin-org-row-${org.id}`}
                      className="border-b border-[var(--rule)] last:border-0"
                    >
                      <td className="py-2 pr-4 font-medium">{org.name}</td>
                      <td className="py-2 pr-4 font-mono text-[11px] text-[var(--ink-600)]">
                        {org.display_id ?? `${org.id.slice(0, 8)}…`}
                      </td>
                      <td className="py-2 pr-4 capitalize">{org.kind}</td>
                      <td className="py-2 pr-4">
                        <StatusPill status={org.status} />
                      </td>
                      <td className="py-2 pr-4 font-mono text-[11px] tabular-nums text-[var(--ink-600)]">
                        {org.created_at.slice(0, 10)}
                      </td>
                      <td className="py-2 pr-4">
                        {canManage && (
                        <div className="flex justify-end gap-1">
                          <Button
                            size="sm" variant="ghost"
                            data-testid={`admin-org-members-${org.id}`}
                            onClick={() => setMembersOf(org)}
                          >
                            <Users className="h-3.5 w-3.5" /> Members
                          </Button>
                          <Button
                            size="sm" variant="ghost"
                            data-testid={`admin-org-edit-${org.id}`}
                            onClick={() => setEditOpen(org)}
                          >
                            <Pencil className="h-3.5 w-3.5" /> Edit
                          </Button>
                          {org.status === "active" ? (
                            <Button
                              size="sm" variant="ghost"
                              data-testid={`admin-org-suspend-${org.id}`}
                              onClick={() =>
                                setConfirmOpen({ org, action: "suspend" })
                              }
                            >
                              <PowerOff className="h-3.5 w-3.5" /> Suspend
                            </Button>
                          ) : (
                            <Button
                              size="sm" variant="ghost"
                              data-testid={`admin-org-activate-${org.id}`}
                              onClick={() =>
                                setConfirmOpen({ org, action: "activate" })
                              }
                            >
                              <Power className="h-3.5 w-3.5" /> Reactivate
                            </Button>
                          )}
                        </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {totalPages > 1 && (
            <nav
              aria-label="Pagination"
              data-testid="admin-orgs-pagination"
              className="mt-4 flex items-center justify-between text-[12px] text-[var(--ink-600)]"
            >
              <span>
                Page {page} of {totalPages} · {total} total
              </span>
              <div className="flex gap-1">
                <Button
                  size="sm" variant="outline"
                  disabled={page <= 1}
                  onClick={() => setPageTo(page - 1)}
                  data-testid="admin-orgs-prev"
                >
                  <ChevronLeft className="h-4 w-4" /> Prev
                </Button>
                <Button
                  size="sm" variant="outline"
                  disabled={page >= totalPages}
                  onClick={() => setPageTo(page + 1)}
                  data-testid="admin-orgs-next"
                >
                  Next <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            </nav>
          )}
        </PanelBody>
      </Panel>

      {createOpen && (
        <CreateDialog
          onClose={() => setCreateOpen(false)}
          onCreated={(org) => {
            setCreateOpen(false);
            refresh();
            setFlash(`Created ${org.kind} "${org.name}".`);
          }}
        />
      )}

      {membersOf && <MembersDialog org={membersOf} onClose={() => setMembersOf(null)} />}
      {editOpen && (
        <EditDialog
          org={editOpen}
          onClose={() => setEditOpen(null)}
          onSaved={(org) => {
            setEditOpen(null);
            refresh();
            setFlash(`Renamed to "${org.name}".`);
          }}
        />
      )}

      {confirmOpen && (
        <LifecycleConfirmDialog
          dialog={confirmOpen}
          onClose={() => setConfirmOpen(null)}
          onDone={(org, action) => {
            setConfirmOpen(null);
            refresh();
            setFlash(
              action === "suspend"
                ? `Suspended "${org.name}".`
                : `Reactivated "${org.name}".`,
            );
          }}
        />
      )}
    </div>
  );
}

function StatusPill({ status }: { status: string }) {
  const tone =
    status === "active"
      ? "text-[var(--ink-900)] bg-[var(--surface-sunk)]"
      : "text-[var(--ink-600)] bg-[var(--surface-sunk)]";
  return (
    <span
      className={`rounded-[2px] px-2 py-0.5 text-[11px] font-medium uppercase tracking-[0.1em] ${tone}`}
    >
      {status}
    </span>
  );
}

// ---------- Dialogs ---------------------------------------------------------

function Dialog({
  children, labelledBy, onClose,
}: {
  children: React.ReactNode; labelledBy: string; onClose: () => void;
}) {
  return (
    <div
      role="dialog" aria-modal="true" aria-labelledby={labelledBy}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-md rounded-[2px] border border-[var(--rule)] bg-[var(--surface-panel)]"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button" aria-label="Close" onClick={onClose}
          className="absolute right-2 top-2 rounded-[2px] p-1 text-[var(--ink-600)] hover:bg-[var(--surface-sunk)]"
        >
          <X className="h-4 w-4" />
        </button>
        {children}
      </div>
    </div>
  );
}

function friendlyError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 409) {
      return "An organization with this name already exists for this kind.";
    }
    if (err.status === 422) return "Please check the name and try again.";
    if (err.status === 404) return "Organization not found.";
    if (err.status === 403) return "You are not authorized.";
  }
  if (err instanceof TypeError) return "Unable to reach the server.";
  return "Something went wrong. Please try again.";
}

function CreateDialog({
  onClose, onCreated,
}: {
  onClose: () => void;
  onCreated: (org: OrganizationSummary) => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<OrganizationKind>("buyer");
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: (payload: { name: string; kind: OrganizationKind }) =>
      createOrganization(payload),
    onSuccess: onCreated,
    onError: (err) => setError(friendlyError(err)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Organization name is required.");
      return;
    }
    setError("");
    mut.mutate({ name: trimmed, kind });
  }

  return (
    <Dialog labelledBy="admin-org-create-title" onClose={onClose}>
      <form
        onSubmit={submit}
        data-testid="admin-org-create-form"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-org-create-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          New organization
        </h2>
        <fieldset className="space-y-2">
          <legend className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Kind
          </legend>
          <div className="flex gap-4 text-[13px]">
            {(["buyer", "supplier"] as OrganizationKind[]).map((k) => (
              <label key={k} className="flex items-center gap-2">
                <input
                  type="radio" name="kind" value={k}
                  checked={kind === k}
                  onChange={() => setKind(k)}
                  data-testid={`admin-org-create-kind-${k}`}
                />
                <span className="capitalize">{k}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Name
          </span>
          <input
            data-testid="admin-org-create-name"
            className={fieldClass}
            type="text" maxLength={200} value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus required
          />
        </label>
        {error && (
          <p
            role="alert"
            data-testid="admin-org-create-error"
            className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
          >
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={mut.isPending}
            data-testid="admin-org-create-submit"
          >
            {mut.isPending ? "Creating…" : "Create"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function EditDialog({
  org, onClose, onSaved,
}: {
  org: OrganizationSummary;
  onClose: () => void;
  onSaved: (org: OrganizationSummary) => void;
}) {
  const [name, setName] = useState(org.name);
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: (newName: string) => updateOrganization(org.id, newName),
    onSuccess: onSaved,
    onError: (err) => setError(friendlyError(err)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Organization name is required.");
      return;
    }
    setError("");
    mut.mutate(trimmed);
  }

  return (
    <Dialog labelledBy="admin-org-edit-title" onClose={onClose}>
      <form
        onSubmit={submit}
        data-testid="admin-org-edit-form"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-org-edit-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          Edit organization
        </h2>
        <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1 text-[12px] text-[var(--ink-600)]">
          <dt>ID</dt>
          <dd className="font-mono">{org.id}</dd>
          <dt>Kind</dt>
          <dd className="capitalize">{org.kind}</dd>
          <dt>Status</dt>
          <dd className="capitalize">{org.status}</dd>
          <dt>Created</dt>
          <dd className="font-mono tabular-nums">{org.created_at.slice(0, 10)}</dd>
        </dl>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Name
          </span>
          <input
            data-testid="admin-org-edit-name"
            className={fieldClass}
            type="text" maxLength={200} value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus required
          />
        </label>
        {error && (
          <p
            role="alert"
            data-testid="admin-org-edit-error"
            className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
          >
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={mut.isPending}
            data-testid="admin-org-edit-submit"
          >
            {mut.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function LifecycleConfirmDialog({
  dialog, onClose, onDone,
}: {
  dialog: LifecycleDialog;
  onClose: () => void;
  onDone: (org: OrganizationSummary, action: "suspend" | "activate") => void;
}) {
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      dialog.action === "suspend"
        ? suspendOrganization(dialog.org.id)
        : activateOrganization(dialog.org.id),
    onSuccess: (org) => onDone(org, dialog.action),
    onError: (err) => setError(friendlyError(err)),
  });

  const verb = dialog.action === "suspend" ? "Suspend" : "Reactivate";
  return (
    <Dialog labelledBy="admin-org-confirm-title" onClose={onClose}>
      <div data-testid="admin-org-confirm" className="space-y-4 p-5">
        <h2
          id="admin-org-confirm-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          {verb} “{dialog.org.name}”?
        </h2>
        <p className="text-[13px] text-[var(--ink-600)]">
          {dialog.action === "suspend"
            ? "Suspended organizations stop participating in Platform Admin workflows. You can reactivate them later."
            : "The organization will return to active status."}
        </p>
        {error && (
          <p
            role="alert"
            data-testid="admin-org-confirm-error"
            className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
          >
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            variant={dialog.action === "suspend" ? "destructive" : "default"}
            disabled={mut.isPending}
            onClick={() => { setError(""); mut.mutate(); }}
            data-testid="admin-org-confirm-submit"
          >
            {mut.isPending ? "Working…" : verb}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

/** Read-only member list (Super Admin; the API refuses Admin). */
function MembersDialog({ org, onClose }: { org: OrganizationSummary; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["admin-org-members", org.id],
    queryFn: ({ signal }) => listOrganizationMembers(org.id, signal),
  });
  return (
    <Dialog labelledBy="org-members-title" onClose={onClose}>
      <div className="space-y-3 p-5" data-testid="admin-org-members-dialog">
        <h2 id="org-members-title" className="text-[15px] font-semibold">Members · {org.name}</h2>
        {q.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
          : q.isError || !q.data ? <p role="alert" className="text-[13px] text-[var(--flag-risk,#9b2a2a)]">Could not load members.</p>
          : q.data.length === 0 ? <p className="text-[13px] text-[var(--ink-600)]">No members.</p>
          : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]">
              {q.data.map((m) => (
                <li key={`${m.user_id}-${m.role}`} className="flex justify-between gap-3 py-1.5">
                  <span className="truncate">{m.email}</span>
                  <span className="shrink-0 text-[var(--ink-600)]">{m.role.replaceAll("_", " ")} · {m.user_status}</span>
                </li>
              ))}
            </ul>
          )}
      </div>
    </Dialog>
  );
}
