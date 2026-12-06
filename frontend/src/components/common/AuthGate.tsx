import { useEffect, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, useLocation } from "react-router";

import { SESSION_EXPIRED_EVENT, whoami, type WhoAmI } from "@/lib/api";
import { homeForRole, workspaceForRole, type Workspace } from "@/lib/roles";

/** Runs a /auth/me probe and renders children only when a session is
 *  established. On 401 (or a global SESSION_EXPIRED event mid-session) the
 *  caller is routed to /login. Session-expiry listener clears every cached
 *  query so stale data cannot linger across accounts.
 *
 *  With `workspace`, a signed-in user whose server-signed role belongs to a
 *  different workspace is sent to their own home instead (e.g. a supplier
 *  opening /dashboard lands on /supplier). Without it, any session passes. */
export default function AuthGate({ children, workspace }: { children: ReactNode; workspace?: Workspace }) {
  const location = useLocation();
  const queryClient = useQueryClient();

  const query = useQuery<WhoAmI>({
    queryKey: ["whoami"],
    queryFn: ({ signal }) => whoami(signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  useEffect(() => {
    function onExpired() {
      // A session-expired event is already a 401 from a non-auth route.
      // Reset to an error state without a refetch loop: clear every cached
      // query (stale user data), then mark whoami stale so the next mount
      // re-probes once.
      queryClient.clear();
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired as EventListener);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired as EventListener);
  }, [queryClient]);

  if (query.isLoading) {
    return (
      <div className="p-6 font-mono text-[12px] uppercase tracking-[0.14em] text-[var(--ink-600)]">
        Checking session…
      </div>
    );
  }
  if (query.isError || !query.data) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search + location.hash }} />;
  }
  if (workspace && workspaceForRole(query.data.role) !== workspace) {
    return <Navigate to={homeForRole(query.data.role)} replace />;
  }
  return <>{children}</>;
}
