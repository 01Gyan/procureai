import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { Building2, ShoppingCart, Truck, Users } from "lucide-react";

import MetricCard from "@/components/common/MetricCard";
import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { getAdminStats, type AdminStats } from "@/lib/api";

/** Platform Admin dashboard — four aggregate counts from the backend.
 *
 * Only metric cards; no charts, tables, or management panels (those
 * land in later Phase 3.6 sub-phases). MetricCard already renders an
 * em-dash + "No data yet" caption while the value is undefined — the
 * same loading / error convention the business Dashboard uses.
 */
export default function AdminHome() {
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

  return (
    <div
      className="mx-auto w-full max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8"
      data-testid="admin-home-root"
    >
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Platform Admin dashboard"
        standfirst="Operational counts for the Platform Admin workspace. Only active organisations and users are counted."
      />
      <Panel>
        <PanelHeader
          label="OVERVIEW"
          actions={
            <Button asChild size="sm" variant="outline" data-testid="admin-home-orgs-link">
              <Link to="/admin/organizations">Manage organizations</Link>
            </Button>
          }
        />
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
    </div>
  );
}
