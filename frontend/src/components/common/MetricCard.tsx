import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface MetricCardProps {
  label: string;
  /** Undefined / null while real value is unknown — renders em-dash. */
  value?: ReactNode;
  caption?: string;
  /** Icon prop retained for API compatibility; not rendered in editorial style. */
  icon?: LucideIcon;
  className?: string;
}

/**
 * Editorial "figure" — a spec-sheet entry with a micro-caps label, a Plex
 * Mono numeric and a sub-caption. Renders em-dash + "No data yet" when the
 * underlying value is absent, matching the honesty rule (unknown ≠ zero).
 *
 * Replaces the earlier dashboard metric tile; keeps the same component name
 * and props so existing screens continue to work.
 */
export default function MetricCard({
  label,
  value,
  caption,
  className,
}: MetricCardProps) {
  const hasValue = value !== undefined && value !== null && value !== "";
  return (
    <div
      className={cn(
        "flex flex-col gap-1.5 border-t border-[var(--rule)] py-3 pr-4",
        className,
      )}
    >
      <span className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
        {label}
      </span>
      <span
        className={cn(
          "font-mono text-[28px] font-medium leading-none tabular-nums",
          hasValue ? "text-[var(--ink-900)]" : "text-[var(--ink-400)]",
        )}
        aria-label={hasValue ? undefined : "No value"}
      >
        {hasValue ? value : "—"}
      </span>
      <p className="text-[11px] leading-[1.4] text-[var(--ink-400)]">
        {hasValue ? caption : "No data yet"}
      </p>
    </div>
  );
}
