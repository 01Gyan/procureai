import { cn } from "@/lib/utils";

interface RuleProps {
  /** Optional micro-caps label inset at left, e.g. "RECENT ACTIVITY". */
  label?: string;
  className?: string;
}

/**
 * A horizontal hairline divider. With `label`, acts as a section rule — a
 * micro-caps label followed by the rule, like a journal section break.
 * Without, it's a simple separator.
 */
export default function Rule({ label, className }: RuleProps) {
  if (!label) {
    return <hr className={cn("border-0 border-t border-[var(--rule)]", className)} />;
  }
  return (
    <div
      className={cn("flex items-center gap-4", className)}
      role="separator"
      aria-label={label}
    >
      <span className="font-sans text-[10px] font-medium uppercase tracking-[0.18em] text-[var(--ink-600)]">
        {label}
      </span>
      <span className="h-px flex-1 bg-[var(--rule)]" aria-hidden />
    </div>
  );
}
