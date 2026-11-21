import { cn } from "@/lib/utils";

export type MarkTone = "ok" | "review" | "risk" | "unknown";

interface StatusMarkProps {
  tone: MarkTone;
  /** Optional micro-caps label shown beside the mark. */
  label?: string;
  pulse?: boolean;
  className?: string;
}

const TONES: Record<MarkTone, string> = {
  ok:      "bg-[var(--flag-ok)]",
  review:  "bg-[var(--flag-review)]",
  risk:    "bg-[var(--flag-risk)]",
  unknown: "bg-[var(--ink-400)]",
};

/**
 * A small 10px square status mark — used wherever a data point carries a
 * review / risk / ok / unknown state. Industrial, not a chat-app dot.
 */
export default function StatusMark({
  tone,
  label,
  pulse,
  className,
}: StatusMarkProps) {
  return (
    <span
      className={cn("inline-flex items-center gap-2", className)}
      role="status"
      aria-live="polite"
    >
      <span
        className={cn(
          "h-2.5 w-2.5 rounded-[1px] border border-black/10",
          TONES[tone],
          pulse && "animate-pulse",
        )}
        aria-hidden="true"
      />
      {label && (
        <span className="font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--ink-600)]">
          {label}
        </span>
      )}
    </span>
  );
}
