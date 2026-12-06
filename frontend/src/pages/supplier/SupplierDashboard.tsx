import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { Inbox } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Figure, FigureRow } from "@/components/ui/figure";
import StatusPill from "@/components/ui/status-pill";
import EmptyState from "@/components/common/EmptyState";
import PendingMigration from "@/components/common/PendingMigration";
import { getSupplierProfile, whoami } from "@/lib/api";
import { useSupplierOpportunities } from "@/lib/useSupplier";
import { opportunityStatusKind } from "./status";
import { formatDateTime, humanize } from "@/lib/format";

const linkCls = "text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]";

/** Supplier home. Figures come only from real responses: the organisation
 *  profile, and this organisation's invitations once migration 0013 is
 *  applied (until then the invitation figures read as pending, never zero). */
export default function SupplierDashboard() {
  const me = useQuery({ queryKey: ["whoami"], queryFn: ({ signal }) => whoami(signal), retry: false, staleTime: 5 * 60 * 1000 });
  const profile = useQuery({ queryKey: ["supplier-profile"], queryFn: ({ signal }) => getSupplierProfile(signal), retry: false });
  const { query, opportunities, pending } = useSupplierOpportunities();

  const count = (pred: (s: string) => boolean) => pending || query.isError ? undefined : opportunities.filter((o) => pred(o.status)).length;
  const invited = opportunities.filter((o) => o.status === "invited");
  const recent = [...opportunities].sort((a, b) => (b.invited_at ?? "").localeCompare(a.invited_at ?? "")).slice(0, 6);

  return (
    <div className="space-y-8" data-testid="supplier-home-root">
      <PageHeader
        title="Supplier dashboard"
        standfirst="Your organisation's invitations, quotations and commitments at a glance. Every figure is read from the platform; nothing here is estimated."
      />

      <section aria-label="Key figures">
        <FigureRow cols={4}>
          <Figure label="Invitations" value={count(() => true)} caption={pending ? "Pending migration 0013" : "Projects you were invited to"} />
          <Figure label="Awaiting response" value={count((s) => s === "invited")} caption="Not yet accepted or declined" />
          <Figure label="Accepted" value={count((s) => s === "accepted" || s === "submitted")} caption="Projects you are quoting" />
          <Figure label="Submitted" value={count((s) => s === "submitted")} caption="Quotations sent" />
        </FigureRow>
      </section>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader label="Needs your attention" meta={pending ? undefined : `${invited.length}`} />
          <PanelBody className="p-0">
            {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
              : pending ? <PendingMigration feature="Invitations and quotations" />
              : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load invitations.</p>
              : invited.length === 0 ? (
                <div className="px-5"><EmptyState icon={Inbox} title="Nothing waiting" description="No invitation is waiting for a response right now." /></div>
              ) : (
                <ul className="divide-y divide-[var(--rule)]" data-testid="supplier-attention">
                  {invited.map((o) => (
                    <li key={o.access_id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[13px]">
                      <span className="text-[var(--ink-900)]">{o.project_name} · <span className="text-[var(--ink-600)]">{o.buyer_name}</span></span>
                      <Link to="/supplier/invitations" className="shrink-0 text-[12px] text-[var(--ink-600)] underline-offset-4 hover:underline">Respond</Link>
                    </li>
                  ))}
                </ul>
              )}
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader label="Organisation" />
          <PanelBody className="space-y-2 text-[13px]">
            <div className="flex items-center justify-between gap-3">
              <span className="text-[var(--ink-400)]">Name</span>
              <span className="text-[var(--ink-900)]">{profile.data?.name ?? (profile.isError ? "Unavailable" : "…")}</span>
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-[var(--ink-400)]">Status</span>
              {profile.data ? <StatusPill kind={profile.data.status === "active" ? "ok" : "review"}>{humanize(profile.data.status)}</StatusPill> : <span>—</span>}
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-[var(--ink-400)]">Your role</span>
              <span className="text-[var(--ink-900)]">{me.data?.role ? humanize(me.data.role) : "—"}</span>
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-[var(--ink-400)]">Members</span>
              <span className="font-mono tabular-nums text-[var(--ink-900)]">{profile.data?.member_count ?? "—"}</span>
            </div>
            <Link to="/supplier/profile" className={`inline-block pt-1 text-[12px] ${linkCls}`}>Open profile</Link>
          </PanelBody>
        </Panel>
      </div>

      <Panel>
        <PanelHeader label="Recent invitations" actions={<Link to="/supplier/invitations" className="text-[12px] text-[var(--ink-600)] underline-offset-4 hover:underline">All invitations</Link>} />
        <PanelBody className="p-0">
          {query.isLoading ? <p className="px-5 py-6 text-[13px] text-[var(--ink-600)]">Loading…</p>
            : pending ? <PendingMigration feature="Invitations" />
            : query.isError ? <p role="alert" className="px-5 py-6 text-[13px] text-[var(--flag-risk)]">Could not load invitations.</p>
            : recent.length === 0 ? <div className="px-5"><EmptyState icon={Inbox} title="No invitations yet" description="When a buyer invites your organisation to quote, it appears here." /></div>
            : (
              <ul className="divide-y divide-[var(--rule)]">
                {recent.map((o) => (
                  <li key={o.access_id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[13px]">
                    <div className="min-w-0">
                      <span className="text-[var(--ink-900)]">{o.project_name}</span>
                      <div className="font-mono text-[11px] tabular-nums text-[var(--ink-400)]">{o.buyer_name}{o.invited_at ? ` · ${formatDateTime(o.invited_at)}` : ""}</div>
                    </div>
                    <StatusPill kind={opportunityStatusKind(o.status)}>{humanize(o.status)}</StatusPill>
                  </li>
                ))}
              </ul>
            )}
        </PanelBody>
      </Panel>
    </div>
  );
}
