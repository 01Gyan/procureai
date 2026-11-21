import * as React from "react";

import { cn } from "@/lib/utils";

/*
 * Panel — the editorial replacement for shadcn's "Card".
 *
 * A 1px hairline border on vellum, no shadow, no rounded corners. Reads as a
 * boxed article in a monograph rather than an elevated SaaS card. Use for
 * grouped data (a comparison matrix, a table of flags, a definition list),
 * not for every container.
 */

type DivProps = React.HTMLAttributes<HTMLDivElement>;

export const Panel = React.forwardRef<HTMLDivElement, DivProps>(
  ({ className, ...props }, ref) => (
    <section
      ref={ref as React.Ref<HTMLElement>}
      className={cn(
        "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-panel)] text-[var(--ink-900)]",
        className,
      )}
      {...props}
    />
  ),
);
Panel.displayName = "Panel";

interface PanelHeaderProps extends DivProps {
  /** Micro-caps section label (e.g. "RECENT ACTIVITY"). */
  label: string;
  /** Right-aligned mono metadata (count, as-of date, source tag). */
  meta?: React.ReactNode;
  /** Right-aligned action buttons / links. */
  actions?: React.ReactNode;
}

export const PanelHeader = React.forwardRef<HTMLDivElement, PanelHeaderProps>(
  ({ className, label, meta, actions, children, ...props }, ref) => (
    <div
      ref={ref}
      className={cn(
        "flex items-center justify-between gap-4 border-b border-[var(--rule)] px-5 py-3",
        className,
      )}
      {...props}
    >
      <div className="flex items-baseline gap-3">
        <span className="font-sans text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--ink-600)]">
          {label}
        </span>
        {children}
      </div>
      <div className="flex items-center gap-4">
        {meta && (
          <span className="font-mono text-[11px] tabular-nums text-[var(--ink-400)]">
            {meta}
          </span>
        )}
        {actions}
      </div>
    </div>
  ),
);
PanelHeader.displayName = "PanelHeader";

export const PanelBody = React.forwardRef<HTMLDivElement, DivProps>(
  ({ className, ...props }, ref) => (
    <div ref={ref} className={cn("p-5", className)} {...props} />
  ),
);
PanelBody.displayName = "PanelBody";

export const PanelFooter = React.forwardRef<HTMLDivElement, DivProps>(
  ({ className, ...props }, ref) => (
    <div
      ref={ref}
      className={cn(
        "flex items-center justify-between gap-4 border-t border-[var(--rule)] px-5 py-3 text-[12px] text-[var(--ink-600)]",
        className,
      )}
      {...props}
    />
  ),
);
PanelFooter.displayName = "PanelFooter";
