import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface EvidenceLinkProps {
  /** Short, typeset reference shown inline, e.g. "BOQ p.4 L23". */
  reference: string;
  /** Callback for opening the evidence (e.g. a document viewer modal). */
  onClick?: () => void;
  /** href if the evidence is a navigable URL (document download, page link). */
  href?: string;
  /** Optional alternative label content. */
  children?: ReactNode;
  className?: string;
  "data-testid"?: string;
}

/**
 * Evidence anchor — a small copper-underlined mark that links a derived
 * value (a match, a flag, a compliance result) to the source document it
 * came from. This is the trust primitive: every ML output and every number
 * in a dense table should be able to carry one.
 */
export default function EvidenceLink({
  reference,
  onClick,
  href,
  children,
  className,
  "data-testid": dataTestId,
}: EvidenceLinkProps) {
  const classes = cn(
    "inline-flex items-center gap-1 font-mono text-[11px] uppercase tracking-[0.1em]",
    "text-[var(--ink-900)] underline decoration-[var(--accent)] decoration-1 underline-offset-[3px]",
    "hover:decoration-2",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:ring-offset-2",
    className,
  );

  const marker = (
    <span aria-hidden className="text-[var(--accent)]">
      ↳
    </span>
  );

  if (href) {
    return (
      <a href={href} className={classes} aria-label={`Evidence: ${reference}`} data-testid={dataTestId}>
        {marker}
        <span>{children ?? reference}</span>
      </a>
    );
  }
  return (
    <button
      type="button"
      onClick={onClick}
      className={classes}
      aria-label={`Evidence: ${reference}`}
      data-testid={dataTestId}
    >
      {marker}
      <span>{children ?? reference}</span>
    </button>
  );
}
