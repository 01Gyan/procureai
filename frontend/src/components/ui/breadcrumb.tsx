import { Fragment } from "react";
import { Link } from "react-router";

import { cn } from "@/lib/utils";

export interface Crumb {
  label: string;
  /** Omit for the current page's crumb (rendered as non-interactive). */
  to?: string;
}

interface BreadcrumbProps {
  items: Crumb[];
  className?: string;
}

/**
 * Micro-caps breadcrumb path — sits above the PageHeader to anchor the
 * current screen in the information hierarchy without the usual dashboard
 * "Home > Section > Page" cliché.
 */
export default function Breadcrumb({ items, className }: BreadcrumbProps) {
  if (items.length === 0) return null;
  return (
    <nav
      aria-label="Breadcrumb"
      className={cn(
        "flex items-center gap-2 font-sans text-[11px] font-medium uppercase tracking-[0.14em]",
        className,
      )}
    >
      {items.map((item, idx) => {
        const isLast = idx === items.length - 1;
        return (
          <Fragment key={`${item.label}-${idx}`}>
            {idx > 0 && (
              <span aria-hidden className="text-[var(--ink-400)]">
                /
              </span>
            )}
            {isLast || !item.to ? (
              <span
                className={
                  isLast ? "text-[var(--ink-900)]" : "text-[var(--ink-600)]"
                }
              >
                {item.label}
              </span>
            ) : (
              <Link
                to={item.to}
                className="text-[var(--ink-600)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]"
              >
                {item.label}
              </Link>
            )}
          </Fragment>
        );
      })}
    </nav>
  );
}
