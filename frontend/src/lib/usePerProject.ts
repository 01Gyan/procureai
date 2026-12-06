import { useQueries, useQuery } from "@tanstack/react-query";

import { listProjects, type Project } from "@/lib/api";

/**
 * Run one org-scoped per-project read for every project the buyer can see.
 * `key` must be the same query key ProjectDetail uses for that read so both
 * screens share one cache entry.
 *
 * shortcut: one request per project (N+1); fine for tens of projects, add an
 * org-wide backend endpoint when a buyer org routinely holds hundreds.
 */
export function usePerProject<T>(
  key: string,
  fetcher: (projectId: string, signal?: AbortSignal) => Promise<T>,
) {
  const projectsQuery = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });
  const projects = projectsQuery.data ?? [];
  const results = useQueries({
    queries: projects.map((p) => ({
      queryKey: [key, p.id],
      queryFn: ({ signal }: { signal?: AbortSignal }) => fetcher(p.id, signal),
    })),
  });
  const rows = projects.map((project, i) => ({ project, query: results[i] }));
  return {
    projectsQuery,
    rows,
    isLoading: projectsQuery.isLoading || results.some((r) => r.isLoading),
    failed: rows.filter((r) => r.query?.isError).map((r) => r.project),
  };
}
