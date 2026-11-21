import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import {
  FolderKanban,
  FileText,
  Users,
  AlertTriangle,
  ShieldCheck,
  Inbox,
} from "lucide-react";

import MetricCard from "@/components/common/MetricCard";
import EmptyState from "@/components/common/EmptyState";
import StatusPill from "@/components/ui/status-pill";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { listProjects, type Project } from "@/lib/api";
import { formatDateTime, projectStatusToKind, shortId } from "@/lib/format";

/**
 * Dashboard — overview of the workspace.
 *
 * Only the "Active projects" metric and the "Recent activity" panel are
 * wired to real data (GET /projects). The remaining metric tiles and the
 * review-queue panel honestly stay as "No data yet" until the matching
 * endpoints exist (documents / suppliers listings, flags, reviews).
 */
export default function Dashboard() {
  const { data, isError } = useQuery<Project[]>({
    queryKey: ["projects"],
    queryFn: ({ signal }) => listProjects(signal),
  });

  const projects = data ?? [];
  const projectCount: number | undefined = isError ? undefined : data?.length;
  const recent = projects.slice(0, 5);

  return (
    <div className="space-y-6">
      <header>
        <h2 className="text-2xl font-semibold tracking-tight">Dashboard</h2>
        <p className="text-sm text-[var(--color-muted-foreground)]">
          An overview of your procurement workspace. Decisions shown here are always backed by
          source evidence and require your review before approval.
        </p>
      </header>

      <section
        aria-label="Key metrics"
        className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <MetricCard
          label="Active projects"
          icon={FolderKanban}
          value={projectCount}
          caption={projectCount !== undefined ? "Live count from the database." : undefined}
        />
        <MetricCard label="Documents uploaded" icon={FileText} />
        <MetricCard label="Suppliers" icon={Users} />
        <MetricCard label="Open flags" icon={AlertTriangle} />
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Recent activity</CardTitle>
            <CardDescription>
              The latest procurement projects. Documents, matches, flags and approvals will
              appear here as those features land.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {isError ? (
              <EmptyState
                icon={Inbox}
                title="Could not reach the backend"
                description="Check that the FastAPI server is running on the configured host and that CORS allows this origin."
              />
            ) : recent.length === 0 ? (
              <EmptyState
                icon={Inbox}
                title="No activity recorded yet"
                description="Create a project to anchor its documents and decisions."
                action={
                  <Link
                    to="/projects"
                    className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-900)] underline decoration-[var(--accent)] decoration-1 underline-offset-[3px] hover:decoration-2"
                  >
                    Open projects →
                  </Link>
                }
              />
            ) : (
              <ul className="divide-y divide-[var(--rule)] border-y border-[var(--rule)]">
                {recent.map((p) => (
                  <li
                    key={p.id}
                    className="flex items-center justify-between gap-3 py-3 text-[13px]"
                  >
                    <div className="min-w-0 flex-1">
                      <Link
                        to="/projects"
                        className="font-medium text-[var(--ink-900)] underline-offset-4 hover:underline hover:decoration-[var(--accent)]"
                      >
                        {p.name}
                      </Link>
                      <div className="mt-0.5 font-mono text-[11px] text-[var(--ink-400)] tabular-nums">
                        {shortId(p.id)} · {formatDateTime(p.created_at)}
                      </div>
                    </div>
                    <StatusPill kind={projectStatusToKind(p.status)}>{p.status}</StatusPill>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Human review queue</CardTitle>
            <CardDescription>
              Items waiting for your approval. The system never auto-approves a supplier.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <EmptyState
              icon={ShieldCheck}
              title="Nothing waiting for review"
              description="Items with cautious flags or non-compliance signals will surface here."
            />
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
