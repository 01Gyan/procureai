import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface EmptyStateProps {
  title: string;
  description?: string;
  /**
   * Icon prop kept for API compatibility; the editorial empty state is
   * deliberately typography-led and does not render it.
   */
  icon?: LucideIcon;
  action?: ReactNode;
  className?: string;
}

/**
 * Editorial empty note — a serif italic title above a short sans caption.
 * Reads as a margin note in a monograph, not a dashboard "nothing here" tile.
 */
export default function EmptyState({
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-start gap-3 border-t border-[var(--rule)] py-10 pr-6 text-left",
        className,
      )}
      role="status"
      aria-live="polite"
    >
      <p className="font-serif text-[20px] italic leading-[1.2] text-[var(--ink-900)]">
        {title}
      </p>
      {description && (
        <p className="max-w-xl text-[13px] leading-[1.55] text-[var(--ink-600)]">
          {description}
        </p>
      )}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}
