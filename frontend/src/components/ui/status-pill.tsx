import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type StatusKind =
  | "ok"       // compliant, confirmed, approved
  | "review"   // needs human review, pending
  | "risk"     // non-compliant, high risk, failed
  | "unknown"  // missing evidence — NEVER rendered as ok
  | "neutral"; // informational

interface StatusPillProps {
  kind: StatusKind;
  children: ReactNode;
  className?: string;
  /** Optional rendered element — defaults to a <span>. */
  as?: "span" | "div";
}

const STYLES: Record<StatusKind, string> = {
  ok:      "border-[var(--flag-ok)] text-[var(--flag-ok)]",
  review:  "border-[var(--flag-review)] text-[var(--flag-review)]",
  risk:    "border-[var(--flag-risk)] text-[var(--flag-risk)]",
  unknown: "border-[var(--ink-400)] text-[var(--ink-600)]",
  neutral: "border-[var(--rule)] text-[var(--ink-600)]",
};

/**
 * Outlined status pill (no fill) for compliance / review / risk states.
 * Kept small and typographic — a label, not a badge decoration.
 *
 * Use `unknown` whenever evidence is missing. Never map unknown to `ok`.
 */
export default function StatusPill({
  kind,
  children,
  className,
  as: Tag = "span",
}: StatusPillProps) {
  return (
    <Tag
      className={cn(
        "inline-flex items-center gap-1.5 rounded-[2px] border bg-transparent px-1.5 py-0.5",
        "font-sans text-[10px] font-medium uppercase tracking-[0.14em]",
        STYLES[kind],
        className,
      )}
      data-status={kind}
    >
      {children}
    </Tag>
  );
}
