import { useQueries, useQuery } from "@tanstack/react-query";

import { isPendingMigration, listSupplierOpportunities, type SupplierOpportunity } from "@/lib/api";

/** The supplier's own invitations/engagements. Server-scoped to the session
 *  organisation. Until migration 0013 is applied the endpoint answers 503,
 *  surfaced here as `pending` so every section can show one honest state. */
export function useSupplierOpportunities() {
  const query = useQuery<SupplierOpportunity[]>({
    queryKey: ["supplier-opportunities"],
    queryFn: ({ signal }) => listSupplierOpportunities(signal),
    retry: false,
  });
  return {
    query,
    opportunities: query.data ?? [],
    pending: isPendingMigration(query.error),
    accepted: (query.data ?? []).filter((o) => o.status === "accepted" || o.status === "submitted"),
  };
}

export const ENGAGED_STATUSES = ["accepted", "submitted"];

/** Run one per-opportunity read for each engaged project and fold the results
 *  back together, so a cross-project section (quotations, clarifications,
 *  delivery commitments) reads every engaged project at once.
 *  shortcut: one request per engaged project; a supplier has few, so N+1 is
 *  acceptable; add a cross-project endpoint if that stops holding. */
export function usePerOpportunity<T>(
  accepted: SupplierOpportunity[],
  fetcher: (accessId: string, signal?: AbortSignal) => Promise<T>,
  keyPrefix: string,
) {
  const results = useQueries({
    queries: accepted.map((o) => ({
      queryKey: [keyPrefix, o.access_id],
      queryFn: ({ signal }: { signal?: AbortSignal }) => fetcher(o.access_id, signal),
      retry: false,
    })),
  });
  const rows = accepted.map((opportunity, i) => ({ opportunity, query: results[i] }));
  return {
    rows,
    isLoading: results.some((r) => r.isLoading),
    pending: results.some((r) => isPendingMigration(r.error)),
    failed: rows.filter((r) => r.query?.isError && !isPendingMigration(r.query.error)).map((r) => r.opportunity),
  };
}
