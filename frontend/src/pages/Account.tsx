import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, User as UserIcon } from "lucide-react";

import EmptyState from "@/components/common/EmptyState";
import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import StatusPill, { type StatusKind } from "@/components/ui/status-pill";
import { Button } from "@/components/ui/button";
import {
  getAccountProfile,
  renameOrganization,
  type AccountOrganization,
  type AccountProfile,
} from "@/lib/api";
import { ErrorNotice, Field, InlineError, InlineSuccess } from "@/pages/Projects";
import { formatDateTime } from "@/lib/format";

const ROLE_LABELS: Record<string, string> = {
  buyer_owner_admin: "Owner / admin",
  procurement_officer: "Procurement officer",
  buyer_approver: "Approver",
};

const KIND_LABELS: Record<string, string> = {
  buyer: "Buyer organization",
  supplier: "Supplier organization",
  platform: "Platform",
};

const inputClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

function statusKind(status: string): StatusKind {
  if (status === "active") return "ok";
  if (status === "pending" || status === "pending_verification") return "review";
  if (status === "suspended") return "risk";
  return "neutral";
}

function DefRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 px-5 py-3 text-[13px]">
      <span className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
        {label}
      </span>
      <span className="text-right text-[var(--ink-900)]">{children}</span>
    </div>
  );
}

export default function Account() {
  const profileQuery = useQuery<AccountProfile>({
    queryKey: ["account-profile"],
    queryFn: ({ signal }) => getAccountProfile(signal),
    retry: false,
  });

  return (
    <div className="space-y-6">
      <PageHeader
        kicker="ACCOUNT"
        title="Profile & organization"
        standfirst="Your account details and your organization's information. These are scoped to your organization only — nothing here is shared across organizations."
      />

      {profileQuery.isLoading ? (
        <Panel>
          <PanelBody>
            <p className="text-[13px] text-[var(--ink-600)]">Loading your account…</p>
          </PanelBody>
        </Panel>
      ) : profileQuery.isError ? (
        <ErrorNotice
          title="Could not load your account"
          detail={
            profileQuery.error instanceof Error
              ? profileQuery.error.message
              : String(profileQuery.error)
          }
        />
      ) : !profileQuery.data ? (
        <Panel>
          <PanelBody>
            <EmptyState title="No account information" description="Your account details are unavailable." />
          </PanelBody>
        </Panel>
      ) : (
        <>
          <ProfilePanel profile={profileQuery.data} />
          <OrganizationPanel org={profileQuery.data.organization} />
        </>
      )}
    </div>
  );
}

function ProfilePanel({ profile }: { profile: AccountProfile }) {
  return (
    <Panel>
      <PanelHeader label="YOUR PROFILE" />
      <PanelBody className="p-0">
        <div className="flex items-center gap-2.5 border-b border-[var(--rule)] px-5 py-3 text-[13px] text-[var(--ink-900)]">
          <UserIcon className="h-4 w-4 text-[var(--ink-400)]" aria-hidden />
          <span className="truncate" title={profile.email}>{profile.email}</span>
        </div>
        <div className="divide-y divide-[var(--rule)]">
          {profile.display_id ? (
            <DefRow label="ID"><span className="font-mono">{profile.display_id}</span></DefRow>
          ) : null}
          <DefRow label="Role">{ROLE_LABELS[profile.role] ?? profile.role}</DefRow>
          <DefRow label="Account status">
            <StatusPill kind={statusKind(profile.status)}>{profile.status}</StatusPill>
          </DefRow>
        </div>
      </PanelBody>
    </Panel>
  );
}

function OrganizationPanel({ org }: { org: AccountOrganization }) {
  return (
    <Panel>
      <PanelHeader label="ORGANISATION" />
      <PanelBody className="p-0">
        <div className="flex items-center gap-2.5 border-b border-[var(--rule)] px-5 py-3 text-[13px] text-[var(--ink-900)]">
          <Building2 className="h-4 w-4 text-[var(--ink-400)]" aria-hidden />
          <span className="truncate" title={org.name}>{org.name}</span>
        </div>
        <div className="divide-y divide-[var(--rule)]">
          {org.display_id ? (
            <DefRow label="ID"><span className="font-mono">{org.display_id}</span></DefRow>
          ) : null}
          <DefRow label="Type">{KIND_LABELS[org.kind] ?? org.kind}</DefRow>
          <DefRow label="Status">
            <StatusPill kind={statusKind(org.status)}>{org.status}</StatusPill>
          </DefRow>
          <DefRow label="Members">{org.member_count}</DefRow>
          <DefRow label="Created">{formatDateTime(org.created_at)}</DefRow>
        </div>
        {org.can_edit ? (
          <RenameForm org={org} />
        ) : (
          <p className="border-t border-[var(--rule)] px-5 py-3 text-[12px] text-[var(--ink-400)]">
            Only your organization's owner / admin can change the organization name.
          </p>
        )}
      </PanelBody>
    </Panel>
  );
}

function RenameForm({ org }: { org: AccountOrganization }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(org.name);
  const [success, setSuccess] = useState<string | null>(null);

  // Keep the field in step if the org name changes under us (e.g. refetch).
  useEffect(() => setName(org.name), [org.name]);

  const mut = useMutation<AccountOrganization, Error, string>({
    mutationFn: (next) => renameOrganization(next.trim()),
    onSuccess: (updated) => {
      setSuccess(`Organization renamed to "${updated.name}".`);
      void queryClient.invalidateQueries({ queryKey: ["account-profile"] });
      void queryClient.invalidateQueries({ queryKey: ["whoami"] });
    },
    onError: () => setSuccess(null),
  });

  const trimmed = name.trim();
  const unchanged = trimmed === org.name;
  const invalid = trimmed.length === 0 || trimmed.length > 200;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setSuccess(null);
    if (invalid || unchanged) return;
    mut.mutate(trimmed);
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3 border-t border-[var(--rule)] px-5 py-4">
      <Field label="Organization name" htmlFor="org-name" required>
        <input
          id="org-name"
          data-testid="org-name-input"
          className={inputClass}
          value={name}
          maxLength={200}
          onChange={(e) => {
            setName(e.target.value);
            setSuccess(null);
          }}
        />
      </Field>
      {trimmed.length === 0 && name.length > 0 && (
        <InlineError>Name cannot be empty.</InlineError>
      )}
      {mut.isError && (
        <InlineError>
          {mut.error instanceof Error ? mut.error.message : "Could not rename the organization."}
        </InlineError>
      )}
      {success && <InlineSuccess>{success}</InlineSuccess>}
      <Button type="submit" data-testid="org-rename-save" disabled={invalid || unchanged || mut.isPending}>
        {mut.isPending ? "Saving…" : "Save name"}
      </Button>
    </form>
  );
}
