import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import {
  LayoutDashboard, Mail, FolderOpen, Receipt, MessagesSquare, Truck, Building2, LogOut, Menu, X,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { logout, whoami } from "@/lib/api";
import HealthIndicator from "@/components/common/HealthIndicator";

const NAV: { to: string; label: string; icon: LucideIcon; end?: boolean }[] = [
  { to: "/supplier", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/supplier/invitations", label: "Project invitations", icon: Mail },
  { to: "/supplier/projects", label: "Active projects", icon: FolderOpen },
  { to: "/supplier/quotations", label: "Quotations", icon: Receipt },
  { to: "/supplier/clarifications", label: "Clarifications", icon: MessagesSquare },
  { to: "/supplier/commitments", label: "Delivery commitments", icon: Truck },
  { to: "/supplier/profile", label: "Organisation profile", icon: Building2 },
];

const ROLE_LABELS: Record<string, string> = {
  supplier_owner_admin: "Organisation owner",
  supplier_quotation_user: "Quotation user",
};

const rowClasses = (isActive: boolean) =>
  cn(
    "group flex items-center gap-2.5 rounded-[2px] px-3 py-1.5 text-[13px] transition-colors",
    "hover:bg-[var(--color-accent)] hover:text-[var(--ink-900)]",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
    isActive ? "bg-[var(--color-accent)] text-[var(--ink-900)] font-medium" : "text-[var(--ink-600)]",
  );

/** The supplier workspace chrome: a seven-section sidebar, a topbar and the
 *  routed section in <Outlet />. Distinct from the buyer shell but built from
 *  the same tokens and components. */
export default function SupplierShell() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  useEffect(() => setOpen(false), [pathname]);

  const me = useQuery({ queryKey: ["whoami"], queryFn: ({ signal }) => whoami(signal), retry: false, staleTime: 5 * 60 * 1000 });

  async function signOut() {
    try { await logout(); } catch { /* best-effort */ }
    qc.clear();
    navigate("/login", { replace: true });
  }

  return (
    <div className="flex h-full min-h-screen bg-[var(--color-background)] text-[var(--color-foreground)]">
      <aside
        className={cn(
          "w-64 shrink-0 flex-col border-r border-[var(--rule)] bg-[var(--surface-panel)]",
          open ? "fixed inset-y-0 left-0 z-40 flex" : "hidden",
          "md:static md:z-auto md:flex",
        )}
        aria-label="Supplier navigation"
      >
        <div className="flex h-14 items-center justify-between border-b border-[var(--rule)] px-4">
          <div className="flex items-baseline gap-2">
            <span className="font-serif text-[19px] font-medium tracking-[-0.01em] text-[var(--ink-900)]">ProcureAI</span>
            <span className="font-sans text-[10px] uppercase tracking-[0.14em] text-[var(--ink-400)]">Supplier</span>
          </div>
          <button type="button" onClick={() => setOpen(false)} aria-label="Close navigation"
            className="rounded-[2px] p-1 text-[var(--ink-600)] hover:bg-[var(--color-accent)] md:hidden">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-3" aria-label="Supplier workspace">
          <div className="space-y-0.5">
            {NAV.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} onClick={() => setOpen(false)}
                className={({ isActive }) => rowClasses(isActive)}>
                <item.icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </div>
        </nav>

        <div className="space-y-2 border-t border-[var(--rule)] px-3 py-3">
          {me.data && (
            <div className="px-3" data-testid="supplier-account">
              <p className="truncate text-[13px] text-[var(--ink-900)]" title={me.data.username}>{me.data.username}</p>
              {me.data.role && <p className="text-[12px] text-[var(--ink-600)]">{ROLE_LABELS[me.data.role] ?? me.data.role}</p>}
            </div>
          )}
          <button type="button" onClick={signOut} data-testid="supplier-signout" className={cn(rowClasses(false), "w-full")}>
            <LogOut className="h-4 w-4" aria-hidden="true" />
            <span>Sign out</span>
          </button>
          <p className="px-3 text-[11px] leading-relaxed text-[var(--ink-400)]">
            You see only your own organisation's projects and never another supplier's bid.
          </p>
        </div>
      </aside>

      {open && <div aria-hidden className="fixed inset-0 z-30 bg-[var(--ink-900)]/30 md:hidden" onClick={() => setOpen(false)} />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-[var(--rule)] bg-[var(--surface-panel)] px-4">
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => setOpen(true)} aria-label="Open navigation" data-testid="supplier-menu"
              className="rounded-[2px] p-1.5 text-[var(--ink-600)] hover:bg-[var(--color-accent)] md:hidden">
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>
            <span className="text-[13px] text-[var(--ink-600)]">Supplier workspace</span>
          </div>
          <HealthIndicator />
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-7xl px-4 py-6 md:px-6 lg:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
