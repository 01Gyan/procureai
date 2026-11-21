import { NavLink } from "react-router";
import type { LucideIcon } from "lucide-react";
import {
  LayoutDashboard,
  FolderKanban,
  FileText,
  Users,
  ShieldCheck,
  Package,
} from "lucide-react";

import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  implemented: boolean;
}

const NAV: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, implemented: true },
  { to: "/projects", label: "Projects", icon: FolderKanban, implemented: false },
  { to: "/documents", label: "Documents", icon: FileText, implemented: false },
  { to: "/suppliers", label: "Suppliers", icon: Users, implemented: false },
  { to: "/review", label: "Review & approve", icon: ShieldCheck, implemented: false },
];

export default function Sidebar() {
  return (
    <aside
      className="hidden w-60 shrink-0 flex-col border-r border-[var(--color-border)] bg-[var(--color-card)] md:flex"
      aria-label="Primary navigation"
    >
      <div className="flex h-14 items-center gap-2 border-b border-[var(--color-border)] px-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[var(--color-primary)] text-[var(--color-primary-foreground)]">
          <Package className="h-4 w-4" aria-hidden="true" />
        </div>
        <div className="flex flex-col leading-tight">
          <span className="text-sm font-semibold">ProcureAI</span>
          <span className="text-[10px] uppercase tracking-wider text-[var(--color-muted-foreground)]">
            Decision support
          </span>
        </div>
      </div>

      <nav className="flex-1 space-y-1 p-3">
        {NAV.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) =>
              cn(
                "group flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors",
                "hover:bg-[var(--color-accent)]",
                isActive
                  ? "bg-[var(--color-accent)] text-[var(--color-foreground)] font-medium"
                  : "text-[var(--color-muted-foreground)]",
              )
            }
          >
            <item.icon className="h-4 w-4" aria-hidden="true" />
            <span>{item.label}</span>
            {!item.implemented && (
              <span className="ml-auto rounded bg-[var(--color-muted)] px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-[var(--color-muted-foreground)]">
                soon
              </span>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="border-t border-[var(--color-border)] p-3 text-xs text-[var(--color-muted-foreground)]">
        <p className="leading-relaxed">
          Decisions are <strong className="text-[var(--color-foreground)]">human-reviewed</strong>.
          Suppliers are never auto-approved.
        </p>
      </div>
    </aside>
  );
}
