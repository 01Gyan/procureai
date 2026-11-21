import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface PageHeaderProps {
  /** Micro-caps module label (e.g. "BIDLEVEL", "SPECCHECK"). */
  kicker?: string;
  /** Fraunces display title. */
  title: string;
  /** One-line standfirst in sans secondary ink. */
  standfirst?: ReactNode;
  /** Right-aligned mono metadata (as-of date, project ref, status). */
  meta?: ReactNode;
  /** Right-aligned primary / secondary actions. */
  actions?: ReactNode;
  className?: string;
}

/**
 * Editorial page masthead: kicker · display title · standfirst, with a
 * right-aligned metadata + actions block. One per screen; replaces the
 * generic "big h1 at the top" pattern that reads as a dashboard template.
 */
export default function PageHeader({
  kicker,
  title,
  standfirst,
  meta,
  actions,
  className,
}: PageHeaderProps) {
  return (
    <header className={cn("border-b border-[var(--rule)] pb-6", className)}>
      <div className="flex flex-col gap-6 md:flex-row md:items-start md:justify-between">
        <div className="min-w-0 flex-1">
          {kicker && (
            <p className="mb-2 font-sans text-[11px] font-semibold uppercase tracking-[0.18em] text-[var(--accent)]">
              {kicker}
            </p>
          )}
          <h1 className="font-serif text-[clamp(28px,4vw,40px)] font-medium leading-[1.05] tracking-[-0.01em] text-[var(--ink-900)]">
            {title}
          </h1>
          {standfirst && (
            <p className="mt-3 max-w-3xl text-[15px] leading-[1.55] text-[var(--ink-600)]">
              {standfirst}
            </p>
          )}
        </div>
        {(actions || meta) && (
          <div className="flex shrink-0 flex-col items-start gap-3 md:items-end">
            {actions && <div className="flex gap-2">{actions}</div>}
            {meta && (
              <div className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-400)]">
                {meta}
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  );
}
