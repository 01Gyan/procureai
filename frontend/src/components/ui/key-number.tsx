import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface KeyNumberProps {
  value: ReactNode;
  /** Optional unit tag (e.g. "USD", "DAYS", "%"). */
  unit?: string;
  /** Optional micro-caps label above the numeric. */
  label?: string;
  /** Optional caption — typically an evidence anchor or short note. */
  caption?: ReactNode;
  className?: string;
}

/**
 * A single editorial headline numeric — large Plex Mono figure with a tiny
 * unit tag. Use sparingly: at most once per screen, for a genuinely headline
 * value. For tile rows, use `Figure` / `FigureRow` instead.
 */
export default function KeyNumber({
  value,
  unit,
  label,
  caption,
  className,
}: KeyNumberProps) {
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      {label && (
        <span className="font-sans text-[10px] font-medium uppercase tracking-[0.18em] text-[var(--ink-600)]">
          {label}
        </span>
      )}
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-[clamp(40px,6vw,56px)] font-medium leading-none tracking-tight tabular-nums text-[var(--ink-900)]">
          {value}
        </span>
        {unit && (
          <span className="font-mono text-[13px] uppercase tracking-[0.14em] text-[var(--ink-400)]">
            {unit}
          </span>
        )}
      </div>
      {caption && (
        <div className="font-sans text-[12px] text-[var(--ink-400)]">
          {caption}
        </div>
      )}
    </div>
  );
}
