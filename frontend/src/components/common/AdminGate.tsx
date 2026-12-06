import { type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useLocation } from "react-router";

import { ApiError, whoami, type WhoAmI } from "@/lib/api";
import { isPlatformAdminRole, SUPER_ADMIN_ROLE } from "@/lib/roles";
import AdminNav from "@/components/layout/AdminNav";

/** Runs the same /auth/me probe AuthGate uses (shared TanStack cache
 * key "whoami"), then gates rendering on the signed V2 session role.
 *
 * Decision matrix:
 *   loading             → neutral loading pane
 *   query error         → safe error pane (no retry loop)
 *   no session (data=0) → <Navigate to="/login"> (the unified sign-in)
 *   wrong role          → <Navigate to="/">
 *   role is platform_super_admin or support_coordination_admin (strict) → render children
 *
 * The role is read ONLY from the server-signed /auth/me response. The
 * component never reads role / organization_id from localStorage,
 * sessionStorage, URL query, or any other client-controlled source.
 */
export default function AdminGate({ children, superOnly = false }: { children: ReactNode; superOnly?: boolean }) {
  const location = useLocation();

  const query = useQuery<WhoAmI>({
    queryKey: ["whoami"],
    queryFn: ({ signal }) => whoami(signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  if (query.isLoading) {
    return (
      <div
        data-testid="admin-gate-loading"
        className="p-6 font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
      >
        Checking session…
      </div>
    );
  }

  if (query.isError) {
    // A 401 from /auth/me is the backend's "no valid session" answer —
    // bounce to the unified /login page.
    // Any other error (transport failure, 5xx, JSON parse) is unknown;
    // render a safe pane so a bad network does not silently route a
    // caller past the gate.
    const err = query.error;
    if (err instanceof ApiError && err.status === 401) {
      return (
        <Navigate
          to="/login"
          replace
          state={{ from: location.pathname + location.search + location.hash }}
        />
      );
    }
    return (
      <div
        data-testid="admin-gate-error"
        role="alert"
        className="p-6 font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--flag-risk,#9b2a2a)]"
      >
        Unable to verify session. Please reload.
      </div>
    );
  }

  if (!query.data) {
    // Defence-in-depth: TanStack should never land here (success without
    // data), but if it does, treat it as "no session" and bounce.
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search + location.hash }}
      />
    );
  }

  const role = query.data.role;
  // Exact match on the two platform roles: "platform_super_admin" (Super
  // Admin) and "support_coordination_admin" (Admin). Rejects null, undefined,
  // "", "PLATFORM_SUPER_ADMIN", trailing spaces and every other role. What an
  // Admin may DO inside the workspace is enforced per endpoint by the backend.
  const authorized = isPlatformAdminRole(role);

  if (!authorized) {
    return <Navigate to="/" replace />;
  }
  const isSuper = role === SUPER_ADMIN_ROLE;
  // Admin on a Super-Admin-only page → back to the overview (the API would 403 anyway).
  if (superOnly && !isSuper) {
    return <Navigate to="/admin" replace />;
  }

  return (
    <>
      <AdminNav isSuper={isSuper} />
      {children}
    </>
  );
}
