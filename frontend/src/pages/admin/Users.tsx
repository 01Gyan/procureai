import { useMemo, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import {
  Search, ChevronLeft, ChevronRight, RotateCcw,
  Plus, Pencil, PowerOff, Power, X, Users as UsersIcon, KeyRound, Trash2,
} from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import {
  ApiError,
  listUsers,
  listOrganizations,
  createUser,
  updateUser,
  suspendUser,
  activateUser,
  addMembership,
  removeMembership,
  resetUserPassword,
  getPlatformOrgId,
  ROLE_ORG_KIND,
  type MembershipRole,
  type MembershipSummary,
  type UserStatus,
  type UserSummary,
  type UserListResponse,
  type OrganizationListResponse,
  type OrganizationSummary,
} from "@/lib/api";
import { useIsSuperAdmin } from "@/lib/roles";

const DEFAULT_PAGE_SIZE = 20;
const PAGE_SIZES = [10, 20, 50, 100];

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

type StatusFilter = UserStatus | "";
type RoleFilter = MembershipRole | "";
type OrgFilter = string;

const ROLE_OPTIONS: { value: MembershipRole; label: string }[] = [
  { value: "platform_super_admin", label: "Super Admin" },
  { value: "support_coordination_admin", label: "Admin" },
  { value: "buyer_owner_admin", label: "Buyer owner admin" },
  { value: "procurement_officer", label: "Procurement officer" },
  { value: "buyer_approver", label: "Buyer approver" },
  { value: "supplier_owner_admin", label: "Supplier owner admin" },
  { value: "supplier_quotation_user", label: "Supplier quotation user" },
];

interface LifecycleDialog {
  user: UserSummary;
  action: "suspend" | "activate";
}

export default function Users() {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [orgId, setOrgId] = useState<OrgFilter>("");
  const [status, setStatus] = useState<StatusFilter>("");
  const [role, setRole] = useState<RoleFilter>("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(DEFAULT_PAGE_SIZE);
  const [createOpen, setCreateOpen] = useState(false);
  const [editOpen, setEditOpen] = useState<UserSummary | null>(null);
  const [confirmOpen, setConfirmOpen] = useState<LifecycleDialog | null>(null);
  const [membershipsOpen, setMembershipsOpen] = useState<UserSummary | null>(null);
  const [resetPwOpen, setResetPwOpen] = useState<UserSummary | null>(null);
  const [flash, setFlash] = useState<string>("");

  const params = useMemo(
    () => ({
      q: q.trim() || undefined,
      organization_id: orgId || undefined,
      status: (status || undefined) as UserStatus | undefined,
      role: (role || undefined) as MembershipRole | undefined,
      page,
      page_size: pageSize,
    }),
    [q, orgId, status, role, page, pageSize],
  );

  // Admin (support_coordination_admin) may view users; only Super Admin may
  // change them. The backend enforces this; the UI just hides the actions.
  const canManage = useIsSuperAdmin();

  const query = useQuery<UserListResponse>({
    queryKey: ["admin-users", params],
    queryFn: ({ signal }) => listUsers(params, signal),
    placeholderData: keepPreviousData,
  });

  // Organizations for the filter dropdown. Platform admin only; one page of
  // up to 100 is enough for the dryrun demo tenant counts. Not shown if the
  // org list itself errors — the user filter still works via status / role.
  const orgsQuery = useQuery<OrganizationListResponse>({
    queryKey: ["admin-orgs", "for-user-filter"],
    queryFn: ({ signal }) => listOrganizations({ page_size: 100 }, signal),
    staleTime: 60_000,
  });

  function refresh() {
    // Preserves current filters/page — the key is derived from params, so
    // invalidating the "admin-users" scope refetches the active page.
    qc.invalidateQueries({ queryKey: ["admin-users"] });
  }

  function setPageTo(next: number) {
    const tp = query.data?.total_pages ?? 1;
    setPage(Math.max(1, Math.min(next, Math.max(1, tp))));
  }

  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;
  const totalPages = query.data?.total_pages ?? 0;
  const filtersActive =
    q !== "" || orgId !== "" || status !== "" || role !== "" || page !== 1
    || pageSize !== DEFAULT_PAGE_SIZE;

  return (
    <div
      className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8"
      data-testid="admin-users-root"
    >
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Users"
        standfirst={canManage
          ? "Search, filter, and manage user accounts across every tenant. To add an Admin, create the user, then add the Admin membership. Password hashes are never shown."
          : "Search and filter user accounts across every tenant. Only the Super Admin can change users. Password hashes are never shown."}
        actions={canManage ? (
          <Button
            data-testid="admin-users-new"
            onClick={() => setCreateOpen(true)}
          >
            <Plus className="h-4 w-4" /> New user
          </Button>
        ) : undefined}
      />

      {flash && (
        <div
          role="status"
          data-testid="admin-users-flash"
          className="rounded-[2px] border border-[var(--rule)] bg-[var(--surface-sunk)] px-4 py-2 text-[13px] text-[var(--ink-900)]"
        >
          {flash}
        </div>
      )}

      <Panel>
        <PanelHeader
          label="USERS"
          meta={total > 0 ? `${total} match${total === 1 ? "" : "es"}` : undefined}
        />
        <PanelBody>
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <label className="flex min-w-[220px] flex-1 flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Search email
              </span>
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-400)]" />
                <input
                  data-testid="admin-users-search"
                  className={`${fieldClass} pl-8`}
                  type="search"
                  placeholder="Email contains…"
                  value={q}
                  onChange={(e) => { setQ(e.target.value); setPage(1); }}
                />
              </div>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Status
              </span>
              <select
                data-testid="admin-users-status"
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
                <option value="pending_verification">Pending verification</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Organization
              </span>
              <select
                data-testid="admin-users-org"
                className={fieldClass}
                value={orgId}
                onChange={(e) => {
                  setOrgId(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All</option>
                {(orgsQuery.data?.items ?? []).map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.name} ({o.kind})
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Role
              </span>
              <select
                data-testid="admin-users-role"
                className={fieldClass}
                value={role}
                onChange={(e) => {
                  setRole(e.target.value as RoleFilter);
                  setPage(1);
                }}
              >
                <option value="">All</option>
                {ROLE_OPTIONS.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Page size
              </span>
              <select
                data-testid="admin-users-page-size"
                className={fieldClass}
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
              >
                {PAGE_SIZES.map((n) => (
                  <option key={n} value={n}>{n}</option>
                ))}
              </select>
            </label>
            <div className="ml-auto">
              <Button
                size="sm"
                variant="outline"
                aria-label="Reset filters"
                title="Reset filters"
                data-testid="admin-users-reset"
                disabled={!filtersActive}
                onClick={() => {
                  setQ("");
                  setOrgId("");
                  setStatus("");
                  setRole("");
                  setPage(1);
                  setPageSize(DEFAULT_PAGE_SIZE);
                }}
              >
                <RotateCcw className="h-4 w-4" />
              </Button>
            </div>
          </div>

          {query.isLoading && (
            <p
              data-testid="admin-users-loading"
              className="py-10 text-center font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
            >
              Loading users…
            </p>
          )}

          {query.isError && (
            <div
              data-testid="admin-users-error"
              role="alert"
              className="flex flex-col items-start gap-2 py-6"
            >
              <p className="text-[13px] text-[var(--flag-risk,#9b2a2a)]">
                Unable to load users.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => query.refetch()}
                data-testid="admin-users-retry"
              >
                Try again
              </Button>
            </div>
          )}

          {!query.isLoading && !query.isError && items.length === 0 && (
            <p
              data-testid="admin-users-empty"
              className="py-10 text-center text-[13px] text-[var(--ink-600)]"
            >
              No users match the current filters.
            </p>
          )}

          {!query.isLoading && items.length > 0 && (
            <div className="overflow-x-auto">
              <table
                data-testid="admin-users-table"
                className="w-full border-collapse text-[13px]"
              >
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                    <th className="py-2 pr-4">Email</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Memberships</th>
                    <th className="py-2 pr-4">Created</th>
                    <th className="py-2 pr-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((u) => (
                    <tr
                      key={u.id}
                      data-testid={`admin-user-row-${u.id}`}
                      className="border-b border-[var(--rule)] last:border-0 align-top"
                    >
                      <td className="py-2 pr-4 font-medium break-all">
                        {u.email}
                        {u.display_id ? (
                          <span className="ml-2 font-mono text-[11px] font-normal text-[var(--ink-400)]">
                            {u.display_id}
                          </span>
                        ) : null}
                      </td>
                      <td className="py-2 pr-4">
                        <StatusPill status={u.status} />
                      </td>
                      <td className="py-2 pr-4">
                        {u.memberships.length === 0 ? (
                          <span className="text-[var(--ink-600)]">—</span>
                        ) : (
                          <ul className="space-y-0.5">
                            {u.memberships.map((m) => (
                              <li
                                key={`${u.id}-${m.organization_id}`}
                                className="text-[12px]"
                              >
                                <span className="font-medium">
                                  {m.organization_name}
                                </span>{" "}
                                <span className="text-[var(--ink-600)]">
                                  ({m.organization_kind}) — {m.role}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </td>
                      <td className="py-2 pr-4 font-mono text-[11px] tabular-nums text-[var(--ink-600)]">
                        {u.created_at.slice(0, 10)}
                      </td>
                      <td className="py-2 pr-4">
                        {canManage && (
                        <div className="flex justify-end gap-1">
                          <Button
                            size="sm" variant="ghost"
                            data-testid={`admin-user-edit-${u.id}`}
                            onClick={() => setEditOpen(u)}
                          >
                            <Pencil className="h-3.5 w-3.5" /> Edit
                          </Button>
                          <Button
                            size="sm" variant="ghost"
                            data-testid={`admin-user-memberships-${u.id}`}
                            onClick={() => setMembershipsOpen(u)}
                          >
                            <UsersIcon className="h-3.5 w-3.5" /> Memberships
                          </Button>
                          <Button
                            size="sm" variant="ghost"
                            data-testid={`admin-user-reset-pw-${u.id}`}
                            onClick={() => setResetPwOpen(u)}
                          >
                            <KeyRound className="h-3.5 w-3.5" /> Reset password
                          </Button>
                          {u.status === "active" ? (
                            <Button
                              size="sm" variant="ghost"
                              data-testid={`admin-user-suspend-${u.id}`}
                              onClick={() =>
                                setConfirmOpen({ user: u, action: "suspend" })
                              }
                            >
                              <PowerOff className="h-3.5 w-3.5" /> Suspend
                            </Button>
                          ) : (
                            <Button
                              size="sm" variant="ghost"
                              data-testid={`admin-user-activate-${u.id}`}
                              onClick={() =>
                                setConfirmOpen({ user: u, action: "activate" })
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
              data-testid="admin-users-pagination"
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
                  data-testid="admin-users-prev"
                >
                  <ChevronLeft className="h-4 w-4" /> Prev
                </Button>
                <Button
                  size="sm" variant="outline"
                  disabled={page >= totalPages}
                  onClick={() => setPageTo(page + 1)}
                  data-testid="admin-users-next"
                >
                  Next <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            </nav>
          )}
        </PanelBody>
      </Panel>

      {createOpen && (
        <CreateUserDialog
          onClose={() => setCreateOpen(false)}
          onCreated={(u) => {
            setCreateOpen(false);
            refresh();
            setFlash(`Created user "${u.email}".`);
          }}
        />
      )}

      {editOpen && (
        <EditUserDialog
          user={editOpen}
          onClose={() => setEditOpen(null)}
          onSaved={(u) => {
            setEditOpen(null);
            refresh();
            setFlash(`Renamed to "${u.email}".`);
          }}
        />
      )}

      {confirmOpen && (
        <LifecycleConfirmDialog
          dialog={confirmOpen}
          onClose={() => setConfirmOpen(null)}
          onDone={(u, action) => {
            setConfirmOpen(null);
            refresh();
            setFlash(
              action === "suspend"
                ? `Suspended "${u.email}".`
                : `Reactivated "${u.email}".`,
            );
          }}
        />
      )}

      {membershipsOpen && (
        <MembershipsDialog
          user={membershipsOpen}
          onClose={() => setMembershipsOpen(null)}
          onChanged={(u, verb, orgName, role) => {
            // Keep the dialog open so the admin can make several edits;
            // but refresh the list so the row memberships update on close.
            setMembershipsOpen(u);
            refresh();
            setFlash(
              verb === "added"
                ? `Added ${role} on "${orgName}".`
                : `Removed membership on "${orgName}".`,
            );
          }}
        />
      )}

      {resetPwOpen && (
        <ResetPasswordDialog
          user={resetPwOpen}
          onClose={() => setResetPwOpen(null)}
          onDone={(email) => {
            setResetPwOpen(null);
            setFlash(`Password reset for "${email}".`);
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
      {status.replace(/_/g, " ")}
    </span>
  );
}

// ---------- Dialogs -------------------------------------------------------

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

function friendlyError(
  err: unknown,
  verb: "create" | "update" | "lifecycle" | "membership_add" | "membership_remove" | "reset_pw",
): string {
  if (err instanceof ApiError) {
    const detail = typeof err.body === "object" && err.body !== null
      ? (err.body as { detail?: unknown }).detail
      : undefined;
    if (err.status === 409) {
      if (detail === "last_platform_admin") {
        return verb === "membership_remove"
          ? "You cannot remove the last active platform super admin."
          : "You cannot suspend the last active platform super admin.";
      }
      if (detail === "membership_exists") {
        return "This user already has a membership in that organization.";
      }
      if (detail === "super_admin_singleton") {
        return "There is exactly one Super Admin. The role cannot be assigned again.";
      }
      return "A user with this email already exists.";
    }
    if (err.status === 404) {
      if (detail === "organization_not_found") return "Organization not found.";
      if (detail === "membership_not_found") return "Membership not found — it may already have been removed.";
      return verb === "lifecycle" || verb === "update" || verb === "membership_add" || verb === "membership_remove" || verb === "reset_pw"
        ? "User not found — the list may be out of date."
        : "Not found.";
    }
    if (err.status === 400) {
      if (detail === "role_organization_kind_mismatch") {
        return "This role cannot be assigned to this organization kind.";
      }
      return "Invalid request.";
    }
    if (err.status === 422) {
      if (detail === "password_required") return "Password cannot be blank.";
      return verb === "reset_pw"
        ? "Password must be at least 5 characters."
        : "Please check the email and password and try again.";
    }
    if (err.status === 403) return "You are not authorized.";
    if (err.status === 429) {
      return verb === "reset_pw"
        ? "Too many password-reset attempts for this user. Please wait a few minutes."
        : "Too many attempts. Please wait a moment.";
    }
  }
  if (err instanceof TypeError) return "Unable to reach the server.";
  return "Something went wrong. Please try again.";
}

function CreateUserDialog({
  onClose, onCreated,
}: {
  onClose: () => void;
  onCreated: (u: UserSummary) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: (payload: { email: string; password: string }) =>
      createUser(payload),
    onSuccess: (u) => {
      setPassword("");
      onCreated(u);
    },
    onError: (err) => setError(friendlyError(err, "create")),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const normEmail = email.trim().toLowerCase();
    if (!normEmail) {
      setError("Email is required.");
      return;
    }
    if (!password || password.trim().length < 5) {
      setError("Password must be at least 5 characters.");
      return;
    }
    setError("");
    mut.mutate({ email: normEmail, password });
  }

  function handleClose() {
    setPassword("");
    onClose();
  }

  return (
    <Dialog labelledBy="admin-user-create-title" onClose={handleClose}>
      <form
        onSubmit={submit}
        data-testid="admin-user-create-form"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-user-create-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          New user
        </h2>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Email
          </span>
          <input
            data-testid="admin-user-create-email"
            className={fieldClass}
            type="email" maxLength={320} value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus required
          />
        </label>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Password
          </span>
          <input
            data-testid="admin-user-create-password"
            className={fieldClass}
            type="password" autoComplete="new-password"
            minLength={5} maxLength={400}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <span className="text-[11px] text-[var(--ink-600)]">
            At least 5 characters. Stored as an Argon2id hash — never shown back.
          </span>
        </label>
        {error && (
          <p
            role="alert"
            data-testid="admin-user-create-error"
            className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
          >
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={mut.isPending}
            data-testid="admin-user-create-submit"
          >
            {mut.isPending ? "Creating…" : "Create"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function EditUserDialog({
  user, onClose, onSaved,
}: {
  user: UserSummary;
  onClose: () => void;
  onSaved: (u: UserSummary) => void;
}) {
  const [email, setEmail] = useState(user.email);
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: (newEmail: string) => updateUser(user.id, newEmail),
    onSuccess: onSaved,
    onError: (err) => setError(friendlyError(err, "update")),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const trimmed = email.trim().toLowerCase();
    if (!trimmed) {
      setError("Email is required.");
      return;
    }
    setError("");
    mut.mutate(trimmed);
  }

  return (
    <Dialog labelledBy="admin-user-edit-title" onClose={onClose}>
      <form
        onSubmit={submit}
        data-testid="admin-user-edit-form"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-user-edit-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          Edit user
        </h2>
        <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1 text-[12px] text-[var(--ink-600)]">
          <dt>ID</dt>
          <dd className="font-mono break-all">{user.id}</dd>
          <dt>Status</dt>
          <dd className="capitalize">{user.status.replace(/_/g, " ")}</dd>
          <dt>Created</dt>
          <dd className="font-mono tabular-nums">{user.created_at.slice(0, 10)}</dd>
        </dl>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Email
          </span>
          <input
            data-testid="admin-user-edit-email"
            className={fieldClass}
            type="email" maxLength={320} value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus required
          />
        </label>
        {error && (
          <p
            role="alert"
            data-testid="admin-user-edit-error"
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
            data-testid="admin-user-edit-submit"
          >
            {mut.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

const ROLE_LABELS: Record<MembershipRole, string> = {
  platform_super_admin: "Super Admin",
  support_coordination_admin: "Admin (platform team)",
  buyer_owner_admin: "Buyer owner admin",
  procurement_officer: "Procurement officer",
  buyer_approver: "Buyer approver",
  supplier_owner_admin: "Supplier owner admin",
  supplier_quotation_user: "Supplier quotation user",
};

function MembershipsDialog({
  user, onClose, onChanged,
}: {
  user: UserSummary;
  onClose: () => void;
  onChanged: (
    updated: UserSummary,
    verb: "added" | "removed",
    orgName: string,
    role: string,
  ) => void;
}) {
  const [role, setRole] = useState<MembershipRole>("buyer_owner_admin");
  const [orgId, setOrgId] = useState<string>("");
  const [addError, setAddError] = useState("");
  const [confirmRemove, setConfirmRemove] = useState<MembershipSummary | null>(null);
  const [removeError, setRemoveError] = useState("");

  const orgsQuery = useQuery<OrganizationListResponse>({
    queryKey: ["admin-orgs", "for-membership-dialog"],
    queryFn: ({ signal }) => listOrganizations({ page_size: 100 }, signal),
    staleTime: 60_000,
  });

  const expectedKind = ROLE_ORG_KIND[role];
  // The Admin role lives on the one Platform organization, which the org list
  // never includes; its id comes from the public platform-org-id endpoint.
  const platformOrgQuery = useQuery({
    queryKey: ["platform-org-id"],
    queryFn: ({ signal }) => getPlatformOrgId(signal),
    enabled: expectedKind === "platform",
    retry: false,
    staleTime: Infinity,
  });
  const eligibleOrgs: Array<Pick<OrganizationSummary, "id" | "name">> =
    expectedKind === "platform"
      ? platformOrgQuery.data
        ? [{ id: platformOrgQuery.data.organization_id, name: "ProcureAI Platform" }]
        : []
      : (orgsQuery.data?.items ?? []).filter((o) => o.kind === expectedKind);

  const addMut = useMutation({
    mutationFn: (payload: { organization_id: string; role: MembershipRole }) =>
      addMembership(user.id, payload),
    onSuccess: (updated) => {
      // Surface the just-added membership by role for the flash label.
      const added = updated.memberships.find(
        (m) => m.organization_id === orgId && m.role === role,
      );
      onChanged(
        updated, "added",
        added?.organization_name ?? "organization",
        ROLE_LABELS[role],
      );
      setOrgId("");
      setAddError("");
    },
    onError: (err) => setAddError(friendlyError(err, "membership_add")),
  });

  const removeMut = useMutation({
    mutationFn: (m: MembershipSummary) => removeMembership(user.id, m.organization_id),
    onSuccess: (updated, m) => {
      onChanged(updated, "removed", m.organization_name, m.role);
      setConfirmRemove(null);
      setRemoveError("");
    },
    onError: (err) => setRemoveError(friendlyError(err, "membership_remove")),
  });

  function submitAdd(e: FormEvent) {
    e.preventDefault();
    if (!orgId) {
      setAddError("Please choose an organization.");
      return;
    }
    setAddError("");
    addMut.mutate({ organization_id: orgId, role });
  }

  return (
    <Dialog labelledBy="admin-user-memberships-title" onClose={onClose}>
      <div
        data-testid="admin-user-memberships"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-user-memberships-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          Memberships — {user.email}
        </h2>

        <section>
          <h3 className="mb-2 text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Current
          </h3>
          {user.memberships.length === 0 ? (
            <p
              data-testid="admin-user-memberships-empty"
              className="text-[13px] text-[var(--ink-600)]"
            >
              This user has no memberships.
            </p>
          ) : (
            <ul
              data-testid="admin-user-memberships-list"
              className="divide-y divide-[var(--rule)] rounded-[2px] border border-[var(--rule)]"
            >
              {user.memberships.map((m) => (
                <li
                  key={m.organization_id}
                  data-testid={`admin-user-membership-${m.organization_id}`}
                  className="flex items-center justify-between gap-2 px-3 py-2 text-[13px]"
                >
                  <div className="min-w-0">
                    <div className="font-medium">{m.organization_name}</div>
                    <div className="text-[12px] text-[var(--ink-600)]">
                      ({m.organization_kind}) — {m.role}
                    </div>
                  </div>
                  <Button
                    size="sm" variant="ghost"
                    data-testid={`admin-user-membership-remove-${m.organization_id}`}
                    onClick={() => { setRemoveError(""); setConfirmRemove(m); }}
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Remove
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section>
          <h3 className="mb-2 text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            Add membership
          </h3>
          <form
            onSubmit={submitAdd}
            data-testid="admin-user-membership-add-form"
            className="space-y-3"
          >
            <label className="block space-y-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Role
              </span>
              <select
                data-testid="admin-user-membership-role"
                className={fieldClass}
                value={role}
                onChange={(e) => {
                  setRole(e.target.value as MembershipRole);
                  setOrgId("");
                }}
              >
                {/* Super Admin is a singleton: never assignable here (the API
                    refuses it with 409 super_admin_singleton). */}
                {(Object.keys(ROLE_LABELS) as MembershipRole[])
                  .filter((r) => r !== "platform_super_admin")
                  .map((r) => (
                    <option key={r} value={r}>{ROLE_LABELS[r]}</option>
                  ))}
              </select>
            </label>
            <label className="block space-y-1">
              <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
                Organization ({expectedKind})
              </span>
              <select
                data-testid="admin-user-membership-org"
                className={fieldClass}
                value={orgId}
                onChange={(e) => setOrgId(e.target.value)}
              >
                <option value="">Select…</option>
                {eligibleOrgs.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}</option>
                ))}
              </select>
              {expectedKind !== "platform" && orgsQuery.isSuccess && eligibleOrgs.length === 0 && (
                <span
                  className="text-[11px] text-[var(--ink-600)]"
                  data-testid="admin-user-membership-no-orgs"
                >
                  No {expectedKind} organizations available in the list.
                </span>
              )}
            </label>
            {addError && (
              <p
                role="alert"
                data-testid="admin-user-membership-add-error"
                className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
              >
                {addError}
              </p>
            )}
            <div className="flex justify-end">
              <Button
                type="submit"
                size="sm"
                disabled={addMut.isPending || !orgId}
                data-testid="admin-user-membership-add-submit"
              >
                {addMut.isPending ? "Adding…" : "Add"}
              </Button>
            </div>
          </form>
        </section>

        <div className="flex justify-end pt-2">
          <Button variant="outline" onClick={onClose}>Close</Button>
        </div>
      </div>

      {confirmRemove && (
        <Dialog
          labelledBy="admin-user-membership-confirm-title"
          onClose={() => setConfirmRemove(null)}
        >
          <div
            data-testid="admin-user-membership-confirm"
            className="space-y-4 p-5"
          >
            <h2
              id="admin-user-membership-confirm-title"
              className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
            >
              Remove membership?
            </h2>
            <p className="text-[13px] text-[var(--ink-600)]">
              {user.email} will lose the <strong>{confirmRemove.role}</strong>{" "}
              role on <strong>{confirmRemove.organization_name}</strong>.
            </p>
            {removeError && (
              <p
                role="alert"
                data-testid="admin-user-membership-remove-error"
                className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
              >
                {removeError}
              </p>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" onClick={() => setConfirmRemove(null)}>
                Cancel
              </Button>
              <Button
                variant="destructive"
                disabled={removeMut.isPending}
                onClick={() => removeMut.mutate(confirmRemove)}
                data-testid="admin-user-membership-remove-submit"
              >
                {removeMut.isPending ? "Removing…" : "Remove"}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </Dialog>
  );
}

function ResetPasswordDialog({
  user, onClose, onDone,
}: {
  user: UserSummary;
  onClose: () => void;
  onDone: (email: string) => void;
}) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: (pwd: string) => resetUserPassword(user.id, pwd),
    onSuccess: () => {
      setPassword("");
      onDone(user.email);
    },
    onError: (err) => setError(friendlyError(err, "reset_pw")),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!password || password.trim().length < 5) {
      setError("Password must be at least 5 characters.");
      return;
    }
    setError("");
    mut.mutate(password);
  }

  function handleClose() {
    setPassword("");
    onClose();
  }

  return (
    <Dialog labelledBy="admin-user-reset-pw-title" onClose={handleClose}>
      <form
        onSubmit={submit}
        data-testid="admin-user-reset-pw-form"
        className="space-y-4 p-5"
      >
        <h2
          id="admin-user-reset-pw-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          Reset password — {user.email}
        </h2>
        <p className="text-[12px] text-[var(--ink-600)]">
          The new password is Argon2id-hashed on the server and never shown
          again. Existing session cookies remain valid until they expire — to
          force logout, suspend then reactivate the account.
        </p>
        <label className="block space-y-1">
          <span className="text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
            New password
          </span>
          <input
            data-testid="admin-user-reset-pw-input"
            className={fieldClass}
            type="password"
            autoComplete="new-password"
            minLength={5} maxLength={400}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required autoFocus
          />
        </label>
        {error && (
          <p
            role="alert"
            data-testid="admin-user-reset-pw-error"
            className="text-[13px] text-[var(--flag-risk,#9b2a2a)]"
          >
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={handleClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={mut.isPending}
            data-testid="admin-user-reset-pw-submit"
          >
            {mut.isPending ? "Resetting…" : "Reset password"}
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
  onDone: (u: UserSummary, action: "suspend" | "activate") => void;
}) {
  const [error, setError] = useState("");
  const mut = useMutation({
    mutationFn: () =>
      dialog.action === "suspend"
        ? suspendUser(dialog.user.id)
        : activateUser(dialog.user.id),
    onSuccess: (u) => onDone(u, dialog.action),
    onError: (err) => setError(friendlyError(err, "lifecycle")),
  });

  const verb = dialog.action === "suspend" ? "Suspend" : "Reactivate";
  return (
    <Dialog labelledBy="admin-user-confirm-title" onClose={onClose}>
      <div data-testid="admin-user-confirm" className="space-y-4 p-5">
        <h2
          id="admin-user-confirm-title"
          className="font-serif text-[20px] font-medium text-[var(--ink-900)]"
        >
          {verb} “{dialog.user.email}”?
        </h2>
        <p className="text-[13px] text-[var(--ink-600)]">
          {dialog.action === "suspend"
            ? "Suspended users cannot sign in. A platform super admin session is re-checked on every request, so suspending one logs them out immediately."
            : "The user will be able to sign in again."}
        </p>
        {error && (
          <p
            role="alert"
            data-testid="admin-user-confirm-error"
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
            data-testid="admin-user-confirm-submit"
          >
            {mut.isPending ? "Working…" : verb}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
