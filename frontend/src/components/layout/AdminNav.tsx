import { useQueryClient } from "@tanstack/react-query";
import { NavLink, useNavigate } from "react-router";

import { logout } from "@/lib/api";

/** Platform workspace nav. Super-Admin-only entries are hidden from Admin
 * (the backend refuses them anyway; hiding avoids dead links). */
const LINKS: { to: string; label: string; superOnly?: boolean }[] = [
  { to: "/admin", label: "Overview" },
  { to: "/admin/registrations", label: "Registrations" },
  { to: "/admin/invitations", label: "Invitations" },
  { to: "/admin/organizations", label: "Organisations" },
  { to: "/admin/projects", label: "Projects", superOnly: true },
  { to: "/admin/users", label: "Users", superOnly: true },
  { to: "/admin/audit", label: "Audit", superOnly: true },
  { to: "/admin/settings", label: "Settings", superOnly: true },
];

export default function AdminNav({ isSuper }: { isSuper: boolean }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  async function signOut() {
    try {
      await logout();
    } catch {
      /* best-effort: cookies are cleared server-side when reachable */
    }
    queryClient.clear();
    navigate("/login", { replace: true });
  }

  return (
    <nav
      aria-label="Platform workspace"
      data-testid="admin-nav"
      className="border-b border-[var(--rule)] bg-[var(--surface-paper)]"
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2.5 md:px-6 lg:px-8">
        <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
          ProcureAI · {isSuper ? "Super Admin" : "Admin"}
        </span>
        {LINKS.filter((l) => isSuper || !l.superOnly).map((l) => (
          <NavLink
            key={l.to}
            to={l.to}
            end={l.to === "/admin"}
            className={({ isActive }) =>
              `text-[13px] ${isActive ? "font-semibold text-[var(--ink-900)] underline underline-offset-4" : "text-[var(--ink-600)] hover:text-[var(--ink-900)]"}`
            }
          >
            {l.label}
          </NavLink>
        ))}
        <button
          type="button"
          onClick={signOut}
          data-testid="admin-signout"
          className="ml-auto text-[13px] text-[var(--ink-600)] hover:text-[var(--ink-900)]"
        >
          Sign out
        </button>
      </div>
    </nav>
  );
}
