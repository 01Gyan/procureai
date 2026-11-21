import { useQuery } from "@tanstack/react-query";

import { getApiBaseUrl, getHealth, type HealthResponse } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * Backend health status, drawn as a small industrial status mark + a Plex Mono
 * micro-caps label. Three honest states:
 *   - loading → "BACKEND · CHECKING"      (neutral)
 *   - ok      → "BACKEND · <STATUS · ENV>" (moss mark)
 *   - error   → "BACKEND · UNREACHABLE"   (oxblood mark)
 * It never claims the backend is up while a request is pending or failing.
 */
export default function HealthIndicator({ className }: { className?: string }) {
  const { data, isLoading, isError, error, isFetching } = useQuery<HealthResponse>({
    queryKey: ["health"],
    queryFn: ({ signal }) => getHealth(signal),
    refetchInterval: 15_000,
    retry: 0,
  });

  const baseUrl = getApiBaseUrl();

  let state: "loading" | "ok" | "error" = "loading";
  if (data && !isError) state = "ok";
  else if (isError) state = "error";

  const dotClass =
    state === "ok"
      ? "bg-[var(--flag-ok)]"
      : state === "error"
        ? "bg-[var(--flag-risk)]"
        : "bg-[var(--ink-400)]";

  const label =
    state === "loading"
      ? "CHECKING"
      : state === "ok" && data
        ? `${data.status.toUpperCase()} · ${data.app_env.toUpperCase()}`
        : "UNREACHABLE";

  return (
    <span
      className={cn("inline-flex items-center gap-2", className)}
      role="status"
      aria-live="polite"
      title={isError ? (error as Error | undefined)?.message : baseUrl}
    >
      <span
        className={cn(
          "h-2.5 w-2.5 rounded-[1px] border border-black/10",
          dotClass,
          (isLoading || isFetching) && "animate-pulse",
        )}
        aria-hidden="true"
      />
      <span className="font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--ink-600)]">
        <span className="text-[var(--ink-400)]">BACKEND · </span>
        {label}
      </span>
    </span>
  );
}
