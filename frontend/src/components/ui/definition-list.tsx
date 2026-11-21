import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface DefinitionItem {
  /** Spec label (e.g. "RATED CURRENT"). */
  label: string;
  /** The value — number, text or node. Renders in Plex Mono by default. */
  value: ReactNode;
  /** Optional secondary caption — typically an evidence anchor. */
  caption?: ReactNode;
}

interface DefinitionListProps {
  items: DefinitionItem[];
  /** Layout: "inline" (label left, value right) or "stacked" (label above). */
  variant?: "inline" | "stacked";
  className?: string;
}

/**
 * Spec-sheet definition list used by SpecCheck, project detail and any
 * screen that presents keyed facts. Each row is separated by a hairline.
 * Values render in Plex Mono so columns align with tabular numerics.
 */
export default function DefinitionList({
  items,
  variant = "inline",
  className,
}: DefinitionListProps) {
  return (
    <dl
      className={cn(
        "divide-y divide-[var(--rule)] border-y border-[var(--rule)]",
        className,
      )}
    >
      {items.map((item) => (
        <div
          key={item.label}
          className={cn(
            "gap-1 py-3",
            variant === "inline"
              ? "grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-6"
              : "flex flex-col",
          )}
        >
          <dt className="font-sans text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--ink-600)]">
            {item.label}
          </dt>
          <dd
            className={cn(
              "font-mono text-[14px] tabular-nums text-[var(--ink-900)]",
              variant === "inline" && "text-right",
            )}
          >
            {item.value}
          </dd>
          {item.caption && (
            <dd
              className={cn(
                "font-sans text-[11px] text-[var(--ink-400)]",
                variant === "inline" && "col-span-2",
              )}
            >
              {item.caption}
            </dd>
          )}
        </div>
      ))}
    </dl>
  );
}
