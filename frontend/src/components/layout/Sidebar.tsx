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
  Package,
  ChevronDown,
  ChevronRight,
  LogOut,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { listProjects, logout, type Project } from "@/lib/api";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  implemented: boolean;
}

// The Projects group is rendered inline below; everything else keeps its flat row.
const FLAT_NAV: NavItem[] = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, implemented: true },
  { to: "/documents", label: "Documents", icon: FileText, implemented: true },
  { to: "/suppliers", label: "Suppliers", icon: Users, implemented: true },
  { to: "/review", label: "Review & approve", icon: ShieldCheck, implemented: true },
];

// Anchors must match the `id` on each section wrapper in ProjectDetail.tsx.
export const PROJECT_SECTIONS: { slug: string; label: string }[] = [
  { slug: "documents", label: "Documents" },
  { slug: "items", label: "BOQ & Quotations" },
  { slug: "matching", label: "Matching" },
  { slug: "attribute-seed", label: "Attribute Seed" },
  { slug: "speccheck", label: "SpecCheck" },
  { slug: "anomaly", label: "Anomaly Detection" },
  { slug: "riskgraph", label: "RiskGraph" },
  { slug: "bidlevel", label: "BidLevel" },
  { slug: "decisiontrace", label: "DecisionTrace" },
];

const flatRowClasses = (isActive: boolean) =>
  cn(
    "group flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors",
    "hover:bg-[var(--color-accent)]",
    isActive
      ? "bg-[var(--color-accent)] text-[var(--color-foreground)] font-medium"
      : "text-[var(--color-muted-foreground)]",
  );

export default function Sidebar() {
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

      <nav className="flex-1 space-y-1 overflow-y-auto p-3">
        {FLAT_NAV.slice(0, 1).map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) => flatRowClasses(isActive)}
          >
            <item.icon className="h-4 w-4" aria-hidden="true" />
            <span>{item.label}</span>
          </NavLink>
        ))}

        {/* Projects group — collapsible */}
        <div>
          <div className="flex items-center">
            <button
              type="button"
              aria-expanded={projectsOpen}
              aria-controls="sidebar-projects-list"
              onClick={() => setProjectsOpen((v) => !v)}
              data-testid="sidebar-projects-toggle"
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]"
            >
              {projectsOpen ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>
            <NavLink
              to="/projects"
              end
              className={({ isActive }) =>
                cn(flatRowClasses(isActive), "flex-1 min-w-0")
              }
            >
              <FolderKanban className="h-4 w-4" aria-hidden="true" />
              <span>Projects</span>
            </NavLink>
          </div>
          {projectsOpen && (
            <ul id="sidebar-projects-list" className="mt-1 space-y-0.5 pl-6">
              {projectsQuery.isLoading && (
                <li className="px-2 py-1 text-[11px] text-[var(--color-muted-foreground)]">
                  Loading…
                </li>
              )}
              {projectsQuery.isError && (
                <li className="px-2 py-1 text-[11px] text-[var(--flag-risk,#9b2a2a)]">
                  Could not load projects
                </li>
              )}
              {projectsQuery.isSuccess && projects.length === 0 && (
                <li className="px-2 py-1 text-[11px] text-[var(--color-muted-foreground)]">
                  No projects yet
                </li>
              )}
              {projects.map((p) => {
                const expanded = expandedProjects.has(p.id);
                const isActiveProject = activeProjectId === p.id;
                return (
                  <li key={p.id} data-testid={`sidebar-project-${p.id}`}>
                    <div className="flex items-center">
                      <button
                        type="button"
                        aria-expanded={expanded}
                        aria-controls={`sidebar-project-sections-${p.id}`}
                        onClick={() => toggleProject(p.id)}
                        data-testid={`sidebar-project-toggle-${p.id}`}
                        className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]"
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
                        className={({ isActive }) =>
                          cn(
                            "flex-1 min-w-0 truncate rounded px-2 py-1 text-[12px]",
                            isActive || isActiveProject
                              ? "bg-[var(--color-accent)] text-[var(--color-foreground)] font-medium"
                              : "text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]",
                          )
                        }
                        title={p.name}
                      >
                        {p.name}
                      </NavLink>
                    </div>
                    {expanded && (
                      <ul
                        id={`sidebar-project-sections-${p.id}`}
                        className="mt-0.5 space-y-0.5 pl-5 border-l border-[var(--color-border)]"
                      >
                        {PROJECT_SECTIONS.map((sec) => {
                          const sectionPath = `/projects/${p.id}`;
                          const sectionHash = `#sec-${sec.slug}`;
                          const isActiveSection =
                            isActiveProject && activeHash === sectionHash;
                          return (
                            <li key={sec.slug}>
                              <NavLink
                                to={`${sectionPath}${sectionHash}`}
                                data-testid={`sidebar-section-${p.id}-${sec.slug}`}
                                className={cn(
                                  "block rounded px-2 py-1 text-[11px] uppercase tracking-[0.1em]",
                                  isActiveSection
                                    ? "bg-[var(--color-accent)] text-[var(--color-foreground)] font-medium"
                                    : "text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]",
                                )}
                              >
                                {sec.label}
                              </NavLink>
                            </li>
                          );
                        })}
                        <li>
                          <NavLink
                            to={`/review?project=${p.id}`}
                            data-testid={`sidebar-section-${p.id}-review`}
                            className={({ isActive }) =>
                              cn(
                                "block rounded px-2 py-1 text-[11px] uppercase tracking-[0.1em]",
                                isActive
                                  ? "bg-[var(--color-accent)] text-[var(--color-foreground)] font-medium"
                                  : "text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]",
                              )
                            }
                          >
                            Review & Approval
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

        {FLAT_NAV.slice(1).map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            className={({ isActive }) => flatRowClasses(isActive)}
          >
            <item.icon className="h-4 w-4" aria-hidden="true" />
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="border-t border-[var(--color-border)] p-3 space-y-3">
        <button
          type="button"
          onClick={handleLogout}
          data-testid="sidebar-logout"
          className="inline-flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)]"
        >
          <LogOut className="h-4 w-4" aria-hidden="true" />
          <span>Log out</span>
        </button>
        <p className="text-xs leading-relaxed text-[var(--color-muted-foreground)]">
          Decisions are <strong className="text-[var(--color-foreground)]">human-reviewed</strong>.
          Suppliers are never auto-approved.
        </p>
      </div>
    </aside>
  );
}
