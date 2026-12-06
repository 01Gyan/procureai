import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { Building2, ShoppingCart, Truck, Users } from "lucide-react";

import MetricCard from "@/components/common/MetricCard";
import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { getAdminStats, getPlatformOverview, type AdminStats, type PlatformOverview } from "@/lib/api";
import { useIsSuperAdmin } from "@/lib/roles";

/** Platform Admin dashboard — counts from /admin/stats plus the status
 * breakdowns of /admin/overview. Recent activity is Super Admin only (the
 * API returns null for Admin). MetricCard renders an em-dash + "No data
 * yet" while a value is unknown; nothing is estimated client-side.
 */
export default function AdminHome() {
  const isSuper = useIsSuperAdmin();
  const query = useQuery<AdminStats>({
    queryKey: ["admin-stats"],
    queryFn: ({ signal }) => getAdminStats(signal),
    staleTime: 60_000,
  });

  const data = query.isError ? undefined : query.data;
  // Unknown while loading or failed — MetricCard renders em-dash.
  const total = data?.organizations_total;
  const buyer = data?.organizations_buyer;
  const supplier = data?.organizations_supplier;
  const users = data?.users_total;

  const overview = useQuery<PlatformOverview>({
    queryKey: ["admin-overview"],
    queryFn: ({ signal }) => getPlatformOverview(signal),
    staleTime: 30_000,
  });

  return (
    <div
      className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8"
      data-testid="admin-home-root"
    >
      <PageHeader
        kicker={isSuper ? "PLATFORM ADMIN · SUPER ADMIN" : "PLATFORM ADMIN · ADMIN"}
        title="Platform Admin dashboard"
        standfirst={isSuper
          ? "Operational counts for the Platform Admin workspace. Only active organisations and users are counted."
          : "Operational counts. As Admin you can review registrations and send invitations; organisation and user changes are Super Admin only."}
      />
      <Panel>
        <PanelHeader label="OVERVIEW" />
        <PanelBody>
          <section
            aria-label="Platform Admin metrics"
            className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
          >
            <MetricCard
              label="Total organisations"
              icon={Building2}
              value={total}
              caption={total !== undefined ? "Active Buyer + Supplier tenants." : undefined}
            />
            <MetricCard
              label="Buyer organisations"
              icon={ShoppingCart}
              value={buyer}
              caption={buyer !== undefined ? "Active Buyer tenants." : undefined}
            />
            <MetricCard
              label="Supplier organisations"
              icon={Truck}
              value={supplier}
              caption={supplier !== undefined ? "Active Supplier tenants." : undefined}
            />
            <MetricCard
              label="Registered users"
              icon={Users}
              value={users}
              caption={users !== undefined ? "Active user accounts." : undefined}
            />
          </section>
        </PanelBody>
      </Panel>
      <OverviewPanels query={overview} isSuper={isSuper} />
    </div>
  );
}

const STATUS_ORDER = ["pending", "active", "approved", "accepted", "rejected", "expired", "revoked", "suspended"];

function StatusCounts({ title, counts, testId }: { title: string; counts: Record<string, number>; testId: string }) {
  const keys = Object.keys(counts).sort((a, b) => {
    const ia = STATUS_ORDER.indexOf(a), ib = STATUS_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  return (
    <div data-testid={testId}>
      <h3 className="mb-2 font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">{title}</h3>
      {keys.length === 0 ? (
        <p className="text-[13px] text-[var(--ink-600)]">None recorded.</p>
      ) : (
        <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-[13px]">
          {keys.map((k) => (
            <div key={k} className="contents">
              <dt className="capitalize text-[var(--ink-700,var(--ink-900))]">{k}</dt>
              <dd className="text-right tabular-nums text-[var(--ink-900)]">{counts[k]}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

function OverviewPanels({ query, isSuper }: { query: UseQueryResult<PlatformOverview>; isSuper: boolean }) {
  if (query.isLoading) {
    return <p className="text-[13px] text-[var(--ink-600)]" data-testid="admin-overview-loading">Loading status breakdown…</p>;
  }
  if (query.isError || !query.data) {
    return (
      <p role="alert" className="text-[13px] text-[var(--flag-risk,#9b2a2a)]" data-testid="admin-overview-error">
        Status breakdown unavailable.
      </p>
    );
  }
  const o = query.data;
  return (
    <>
      <Panel>
        <PanelHeader label="STATUS" />
        <PanelBody>
          <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
            <StatusCounts title="Users" counts={o.users_by_status} testId="admin-overview-users" />
            <StatusCounts title="Registrations" counts={o.registrations_by_status} testId="admin-overview-registrations" />
            <StatusCounts title="Invitations" counts={o.invitations_by_status} testId="admin-overview-invitations" />
          </div>
        </PanelBody>
      </Panel>
      {isSuper && o.recent_activity && (
        <Panel>
          <PanelHeader label="RECENT ACTIVITY" />
          <PanelBody>
            {o.recent_activity.length === 0 ? (
              <p className="text-[13px] text-[var(--ink-600)]">No audit events yet.</p>
            ) : (
              <table className="w-full text-left text-[13px]" data-testid="admin-recent-activity">
                <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
                  <tr><th className="py-1.5 pr-4">When</th><th className="pr-4">Action</th><th className="pr-4">Organisation</th><th>Actor role</th></tr>
                </thead>
                <tbody>
                  {o.recent_activity.map((a, i) => (
                    <tr key={`${a.occurred_at}-${i}`} className="border-t border-[var(--rule)]">
                      <td className="py-1.5 pr-4 tabular-nums">{new Date(a.occurred_at).toLocaleString()}</td>
                      <td className="pr-4 font-mono text-[12px]">{a.action}</td>
                      <td className="pr-4">{a.organization_name ?? "—"}</td>
                      <td>{a.actor_role ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </PanelBody>
        </Panel>
      )}
    </>
  );
}
