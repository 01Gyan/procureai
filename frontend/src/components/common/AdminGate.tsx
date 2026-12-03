import { type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useLocation } from "react-router";

import { ApiError, whoami, type WhoAmI } from "@/lib/api";

/** Role string that admits a caller to the Platform Admin workspace.
 * Strict equality only — a value with trailing whitespace, a different
 * case, or any other role name is rejected. */
const PLATFORM_ADMIN_ROLE = "platform_super_admin";

/** Runs the same /auth/me probe AuthGate uses (shared TanStack cache
 * key "whoami"), then gates rendering on the signed V2 session role.
 *
 * Decision matrix:
 *   loading             → neutral loading pane
 *   query error         → safe error pane (no retry loop)
 *   no session (data=0) → <Navigate to="/admin/login">
 *   wrong role          → <Navigate to="/">
 *   role === "platform_super_admin" (strict) → render children
 *
 * The role is read ONLY from the server-signed /auth/me response. The
 * component never reads role / organization_id from localStorage,
 * sessionStorage, URL query, or any other client-controlled source.
 */
export default function AdminGate({ children }: { children: ReactNode }) {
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
    // bounce to the admin login (Step 6 will wire the real page).
    // Any other error (transport failure, 5xx, JSON parse) is unknown;
    // render a safe pane so a bad network does not silently route a
    // caller past the gate.
    const err = query.error;
    if (err instanceof ApiError && err.status === 401) {
      return (
        <Navigate
          to="/admin/login"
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
        to="/admin/login"
        replace
        state={{ from: location.pathname + location.search + location.hash }}
      />
    );
  }

  const role = query.data.role;
  // Strict equality + typeof guard. Rejects null, undefined, "",
  // "PLATFORM_SUPER_ADMIN", "platform_super_admin " (trailing space),
  // and any value that is not exactly the server-recognised role string.
  const authorized = typeof role === "string" && role === PLATFORM_ADMIN_ROLE;

  if (!authorized) {
    return <Navigate to="/" replace />;
  }

  return <>{children}</>;
}
