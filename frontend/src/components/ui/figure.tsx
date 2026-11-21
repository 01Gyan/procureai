import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface FigureProps {
  /** Micro-caps label (e.g. "SUPPLIERS", "OPEN FLAGS"). */
  label: string;
  /** Numeric or textual value. Pass undefined/null when honestly unknown. */
  value?: ReactNode;
  /** Optional unit chip (e.g. "USD", "DAYS"). */
  unit?: string;
  /** Optional sub-caption (often an EvidenceLink or short note). */
  caption?: ReactNode;
  /** Small right-aligned trend value, e.g. "+3 WK" — rendered in Plex Mono. */
  trend?: ReactNode;
  className?: string;
}

/**
 * Editorial "figure" — a single spec-sheet entry. Replaces the oversized
 * metric tile pattern. Stackable horizontally via `<FigureRow>` below.
 */
export function Figure({
  label,
  value,
  unit,
  caption,
  trend,
  className,
}: FigureProps) {
  const hasValue = value !== undefined && value !== null && value !== "";
  return (
    <div
      className={cn(
        "flex flex-col gap-1.5 border-t border-[var(--rule)] pt-3 pr-6",
        className,
      )}
    >
      <div className="flex items-center justify-between gap-3">
        <span className="font-sans text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--ink-600)]">
          {label}
        </span>
        {trend && (
          <span className="font-mono text-[11px] tabular-nums text-[var(--ink-400)]">
            {trend}
          </span>
        )}
      </div>
      <div className="flex items-baseline gap-2">
        <span
          className={cn(
            "font-mono text-[28px] font-medium leading-none tabular-nums",
            hasValue ? "text-[var(--ink-900)]" : "text-[var(--ink-400)]",
          )}
          aria-label={hasValue ? undefined : "No value"}
        >
          {hasValue ? value : "—"}
        </span>
        {hasValue && unit && (
          <span className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-400)]">
            {unit}
          </span>
        )}
      </div>
      <div className="font-sans text-[12px] leading-[1.4] text-[var(--ink-400)]">
        {hasValue ? caption : "No data yet"}
      </div>
    </div>
  );
}

interface FigureRowProps {
  children: ReactNode;
  /** Desktop column count. Mobile stacks; tablet uses two columns. */
  cols?: 2 | 3 | 4 | 5;
  className?: string;
}

export function FigureRow({ children, cols = 4, className }: FigureRowProps) {
  const desktop = {
    2: "md:grid-cols-2",
    3: "md:grid-cols-3",
    4: "md:grid-cols-4",
    5: "md:grid-cols-5",
  }[cols];
  return (
    <div
      className={cn(
        "grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2",
        desktop,
        className,
      )}
    >
      {children}
    </div>
  );
}
