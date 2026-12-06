import { useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";
import {
  LayoutDashboard,
  FolderKanban,
  FileText,
  Users,
  ShieldCheck,
  ChevronDown,
  ChevronRight,
  LogOut,
  History,
  Receipt,
  TriangleAlert,
  X,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { listProjects, logout, whoami, type Project } from "@/lib/api";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
}

// Grouped by where the buyer is in the procurement workflow. Every entry is a
// real route; project-scoped work (comparison, AI insights, schedule,
// supplier collaboration) lives in each project's workspace, not as a
// top-level page that would duplicate it.
const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Procurement",
    items: [
      { to: "/suppliers", label: "Suppliers", icon: Users },
      { to: "/quotations", label: "Quotations", icon: Receipt },
      { to: "/documents", label: "Documents", icon: FileText },
    ],
  },
  {
    label: "Evaluation",
    items: [
      { to: "/exceptions", label: "Risk & compliance", icon: TriangleAlert },
      { to: "/review", label: "Review & approve", icon: ShieldCheck },
    ],
  },
  {
    label: "Records",
    items: [{ to: "/audit", label: "Audit history", icon: History }],
  },
];

// The four primary project areas. Anchors must match the `id` on each group
// wrapper in ProjectDetail.tsx. Technical steps (matching, attribute seed,
// compliance, anomalies, risk, decision trace, schedule) are consolidated
// inside these groups, not exposed as separate navigation.
export const PROJECT_SECTIONS: { slug: string; label: string }[] = [
  { slug: "overview", label: "Overview" },
  { slug: "requirements", label: "Requirements & documents" },
  { slug: "suppliers", label: "Suppliers & quotations" },
  { slug: "evaluation", label: "Evaluation & decision" },
];

const ROLE_LABELS: Record<string, string> = {
  buyer_owner_admin: "Buyer owner",
  procurement_officer: "Procurement officer",
  buyer_approver: "Approver",
};

const rowClasses = (isActive: boolean) =>
  cn(
    "group flex items-center gap-2.5 rounded-[2px] px-3 py-1.5 text-[13px] transition-colors",
    "hover:bg-[var(--color-accent)] hover:text-[var(--ink-900)]",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
    isActive
      ? "bg-[var(--color-accent)] text-[var(--ink-900)] font-medium"
      : "text-[var(--ink-600)]",
  );

const subRowClasses = (isActive: boolean) =>
  cn(
    "block rounded-[2px] px-2 py-1 text-[12px]",
    isActive
      ? "bg-[var(--color-accent)] text-[var(--ink-900)] font-medium"
      : "text-[var(--ink-600)] hover:bg-[var(--color-accent)]",
  );

function GroupLabel({ children }: { children: string }) {
  return (
    <p className="px-3 pb-1 pt-4 font-sans text-[10px] font-medium uppercase tracking-[0.14em] text-[var(--ink-400)]">
      {children}
    </p>
  );
}

interface SidebarProps {
  /** Mobile drawer state; on md+ the sidebar is always visible. */
  open?: boolean;
  onClose?: () => void;
}

export default function Sidebar({ open = false, onClose }: SidebarProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [projectsOpen, setProjectsOpen] = useState(true);
  const [expandedProjects, setExpandedProjects] = useState<Set<string>>(new Set());

  async function handleLogout() {
    try {
      await logout();
    } catch {
      /* best-effort; 401 is fine — we're logging out anyway */
    }
    queryClient.clear();
    navigate("/login", { replace: true });
  }

  const projectsQuery = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
    enabled: projectsOpen,
  });
  const projects = projectsQuery.data ?? [];
  // Same key AuthGate uses, so this is a cache read, not a second request.
  const me = useQuery({ queryKey: ["whoami"], queryFn: ({ signal }) => whoami(signal), retry: false });

  const projectRouteMatch = location.pathname.match(/^\/projects\/([^/]+)/);
  const activeProjectId = projectRouteMatch ? projectRouteMatch[1] : null;
  const activeHash = location.hash;

  function toggleProject(id: string) {
    setExpandedProjects((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const link = (item: NavItem) => (
    <NavLink key={item.to} to={item.to} onClick={onClose} className={({ isActive }) => rowClasses(isActive)}>
      <item.icon className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span>{item.label}</span>
    </NavLink>
  );

  return (
    <aside
      className={cn(
        "w-64 shrink-0 flex-col border-r border-[var(--rule)] bg-[var(--surface-panel)]",
        open ? "fixed inset-y-0 left-0 z-40 flex" : "hidden",
        "md:static md:z-auto md:flex",
      )}
      aria-label="Primary navigation"
    >
      <div className="flex h-14 items-center justify-between border-b border-[var(--rule)] px-4">
        <div className="flex items-baseline gap-2">
          <span className="font-serif text-[19px] font-medium tracking-[-0.01em] text-[var(--ink-900)]">ProcureAI</span>
          <span className="font-sans text-[10px] uppercase tracking-[0.14em] text-[var(--ink-400)]">Buyer</span>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close navigation"
            className="rounded-[2px] p-1 text-[var(--ink-600)] hover:bg-[var(--color-accent)] md:hidden"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>

      <nav className="flex-1 overflow-y-auto px-3 pb-4" aria-label="Buyer workspace">
        <GroupLabel>Workspace</GroupLabel>
        <div className="space-y-0.5">
          {link({ to: "/dashboard", label: "Dashboard", icon: LayoutDashboard })}

          <div>
            <div className="flex items-center">
              <NavLink
                to="/projects"
                end
                onClick={onClose}
                className={({ isActive }) => cn(rowClasses(isActive), "min-w-0 flex-1")}
              >
                <FolderKanban className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Projects</span>
              </NavLink>
              <button
                type="button"
                aria-expanded={projectsOpen}
                aria-controls="sidebar-projects-list"
                aria-label={projectsOpen ? "Hide project list" : "Show project list"}
                onClick={() => setProjectsOpen((v) => !v)}
                data-testid="sidebar-projects-toggle"
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[2px] text-[var(--ink-400)] hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
              >
                {projectsOpen ? (
                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                )}
              </button>
            </div>
            {projectsOpen && (
              <ul id="sidebar-projects-list" className="ml-[19px] mt-0.5 space-y-0.5 border-l border-[var(--rule)] pl-2">
                {projectsQuery.isLoading && (
                  <li className="px-2 py-1 text-[12px] text-[var(--ink-400)]">Loading…</li>
                )}
                {projectsQuery.isError && (
                  <li className="px-2 py-1 text-[12px] text-[var(--flag-risk)]">Could not load projects</li>
                )}
                {projectsQuery.isSuccess && projects.length === 0 && (
                  <li className="px-2 py-1 text-[12px] text-[var(--ink-400)]">No projects yet</li>
                )}
                {projects.map((p) => {
                  const expanded = expandedProjects.has(p.id);
                  const isActiveProject = activeProjectId === p.id;
                  return (
                    <li key={p.id} data-testid={`sidebar-project-${p.id}`}>
                      <div className="flex items-center gap-0.5">
                        <button
                          type="button"
                          aria-expanded={expanded}
                          aria-controls={`sidebar-project-sections-${p.id}`}
                          aria-label={`${expanded ? "Hide" : "Show"} sections of ${p.name}`}
                          onClick={() => toggleProject(p.id)}
                          data-testid={`sidebar-project-toggle-${p.id}`}
                          className="flex h-5 w-5 shrink-0 items-center justify-center rounded-[2px] text-[var(--ink-400)] hover:bg-[var(--color-accent)]"
                        >
                          {expanded ? (
                            <ChevronDown className="h-3 w-3" aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-3 w-3" aria-hidden="true" />
                          )}
                        </button>
                        <NavLink
                          to={`/projects/${p.id}`}
                          end
                          onClick={onClose}
                          className={({ isActive }) =>
                            cn("min-w-0 flex-1 truncate", subRowClasses(isActive || isActiveProject))
                          }
                          title={p.name}
                        >
                          {p.name}
                        </NavLink>
                      </div>
                      {expanded && (
                        <ul id={`sidebar-project-sections-${p.id}`} className="ml-2.5 mt-0.5 space-y-0.5 border-l border-[var(--rule)] pl-2">
                          {PROJECT_SECTIONS.map((sec) => {
                            const sectionHash = `#sec-${sec.slug}`;
                            const isActiveSection = isActiveProject && activeHash === sectionHash;
                            return (
                              <li key={sec.slug}>
                                <NavLink
                                  to={`/projects/${p.id}${sectionHash}`}
                                  onClick={onClose}
                                  data-testid={`sidebar-section-${p.id}-${sec.slug}`}
                                  className={subRowClasses(isActiveSection)}
                                >
                                  {sec.label}
                                </NavLink>
                              </li>
                            );
                          })}
                          <li>
                            <NavLink
                              to={`/review?project=${p.id}`}
                              onClick={onClose}
                              data-testid={`sidebar-section-${p.id}-review`}
                              className={({ isActive }) => subRowClasses(isActive)}
                            >
                              Review & approval
                            </NavLink>
                          </li>
                        </ul>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        {NAV_GROUPS.map((g) => (
          <div key={g.label}>
            <GroupLabel>{g.label}</GroupLabel>
            <div className="space-y-0.5">{g.items.map(link)}</div>
          </div>
        ))}
      </nav>

      <div className="space-y-2 border-t border-[var(--rule)] px-3 py-3">
        {me.data && (
          <NavLink
            to="/account"
            onClick={onClose}
            data-testid="sidebar-account"
            className={({ isActive }) =>
              cn(
                "block rounded-[2px] px-3 py-1.5 transition-colors hover:bg-[var(--surface-sunk)]",
                isActive && "bg-[var(--surface-sunk)]",
              )
            }
          >
            <p className="truncate text-[13px] text-[var(--ink-900)]" title={me.data.username}>{me.data.username}</p>
            {me.data.role && (
              <p className="text-[12px] text-[var(--ink-600)]">{ROLE_LABELS[me.data.role] ?? me.data.role}</p>
            )}
          </NavLink>
        )}
        <button
          type="button"
          onClick={handleLogout}
          data-testid="sidebar-logout"
          className={cn(rowClasses(false), "w-full")}
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          <span>Log out</span>
        </button>
        <p className="px-3 text-[11px] leading-relaxed text-[var(--ink-400)]">
          Every supplier decision is human-reviewed. Nothing is auto-approved.
        </p>
      </div>
    </aside>
  );
}
