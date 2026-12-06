/** Where each signed-in role lands. The role is ALWAYS the server-signed
 *  value from /auth/me — never a client-chosen value. These redirects are
 *  for convenience only; the backend enforces access on every request. */

import { useQuery } from "@tanstack/react-query";

import { whoami, type WhoAmI } from "@/lib/api";

export type Workspace = "admin" | "supplier" | "buyer";

export const SUPER_ADMIN_ROLE = "platform_super_admin";
/** "Admin" in the role hierarchy — the existing T31 platform role. */
export const ADMIN_ROLE = "support_coordination_admin";
const PLATFORM_ADMIN_ROLES = new Set([SUPER_ADMIN_ROLE, ADMIN_ROLE]);

export function isPlatformAdminRole(role: unknown): boolean {
  return typeof role === "string" && PLATFORM_ADMIN_ROLES.has(role);
}

/** The four choices on the /login page. Sent to the backend, which signs in
 *  only if the user's DB membership matches; the choice proves nothing. */
export const LOGIN_ROLE_OPTIONS = [
  { value: "super_admin", label: "Super Admin" },
  { value: "admin", label: "Admin" },
  { value: "buyer", label: "Buyer" },
  { value: "supplier", label: "Supplier" },
] as const;
export type LoginRoleGroup = (typeof LOGIN_ROLE_OPTIONS)[number]["value"];

/** True only for the signed-in Super Admin. Used to hide actions an Admin may
 *  not perform; the backend refuses them regardless. */
export function useIsSuperAdmin(): boolean {
  const q = useQuery<WhoAmI>({
    queryKey: ["whoami"],
    queryFn: ({ signal }) => whoami(signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });
  return q.data?.role === SUPER_ADMIN_ROLE;
}

const SUPPLIER_ROLES = new Set(["supplier_owner_admin", "supplier_quotation_user"]);

/** Super Admin and Admin → admin; supplier roles → supplier; everything else
 *  (buyer roles, V1 sessions without a role) → the buyer workspace.
 *  Strict equality, same as AdminGate. */
export function workspaceForRole(role: string | null | undefined): Workspace {
  if (isPlatformAdminRole(role)) return "admin";
  if (typeof role === "string" && SUPPLIER_ROLES.has(role)) return "supplier";
  return "buyer";
}

const HOME: Record<Workspace, string> = { admin: "/admin", supplier: "/supplier", buyer: "/dashboard" };

export function homeForRole(role: string | null | undefined): string {
  return HOME[workspaceForRole(role)];
}

/** Path to open after sign-in: the page the user was bounced from, if it is a
 *  same-app path inside their own workspace; otherwise their home. */
export function postLoginPath(role: string | null | undefined, from: string | null | undefined): string {
  const ws = workspaceForRole(role);
  // Only same-origin app paths: "//host" and "/\host" would leave the app.
  if (!from || !from.startsWith("/") || from.startsWith("//") || from.startsWith("/\\")) return HOME[ws];
  if (from === "/login" || from.startsWith("/register") || from.startsWith("/invitations")) return HOME[ws];
  const fromWs: Workspace = from === "/admin" || from.startsWith("/admin/")
    ? "admin"
    : from === "/supplier" || from.startsWith("/supplier/") ? "supplier" : "buyer";
  return fromWs === ws ? from : HOME[ws];
}
