import { Clock } from "lucide-react";

/** Honest "not available yet" state for a feature whose database tables are
 *  added by the deferred migration 20261207_0013. Never shows fabricated data. */
export default function PendingMigration({ feature, testId }: { feature: string; testId?: string }) {
  return (
    <div className="flex items-start gap-3 px-5 py-6 text-[13px]" data-testid={testId ?? "pending-migration"}>
      <Clock className="mt-0.5 h-4 w-4 shrink-0 text-[var(--flag-review)]" aria-hidden="true" />
      <div className="space-y-1">
        <p className="text-[var(--ink-900)]">{feature} is not available yet.</p>
        <p className="text-[var(--ink-600)]">
          The platform database update that adds it (migration 20261207_0013) has not been applied. Nothing is shown here until it is — no placeholder data.
        </p>
      </div>
    </div>
  );
}
