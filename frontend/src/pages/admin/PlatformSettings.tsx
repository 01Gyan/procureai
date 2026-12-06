import { useQuery } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { InlineError } from "@/pages/Projects";
import { getPlatformSettings, getSystemHealth } from "@/lib/api";

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-[var(--ink-600)]">{label}</dt>
      <dd className="text-[var(--ink-900)]">{value}</dd>
    </div>
  );
}

const yesNo = (b: boolean) => (b ? "Yes" : "No");

/** Read-only platform configuration + system health (Super Admin only).
 * Nothing here is editable: these values are deployment settings changed in
 * the server environment, never through the API, and no secret is returned. */
export default function PlatformSettings() {
  const settings = useQuery({ queryKey: ["admin-settings"], queryFn: ({ signal }) => getPlatformSettings(signal) });
  const health = useQuery({ queryKey: ["admin-system-health"], queryFn: ({ signal }) => getSystemHealth(signal) });

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6 px-4 py-6 md:px-6" data-testid="admin-settings-root">
      <PageHeader
        kicker="PLATFORM ADMIN · SUPER ADMIN"
        title="Platform settings"
        standfirst="Read-only. These values come from the server deployment; change them in the server environment, not here."
      />
      <Panel>
        <PanelHeader label="CONFIGURATION" />
        <PanelBody>
          {settings.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
            : settings.isError || !settings.data ? <InlineError>Could not load settings.</InlineError>
            : (
              <dl className="grid grid-cols-[14rem_1fr] gap-x-6 gap-y-2 text-[13px]" data-testid="settings-list">
                <Row label="Environment" value={settings.data.app_env} />
                <Row label="Session lifetime" value={`${Math.round(settings.data.session_ttl_seconds / 3600)} h`} />
                <Row label="MCP over HTTP enabled" value={yesNo(settings.data.mcp_http_enabled)} />
                <Row label="MCP token signing configured" value={yesNo(settings.data.mcp_tokens_configured)} />
                <Row label="MCP token lifetime" value={`${Math.round(settings.data.mcp_token_ttl_seconds / 60)} min`} />
                <Row label="MCP required scopes" value={settings.data.mcp_required_scopes.join(", ") || "none"} />
                <Row label="Allowed browser origins" value={settings.data.allowed_origins.join(", ") || "none"} />
              </dl>
            )}
        </PanelBody>
      </Panel>
      <Panel>
        <PanelHeader label="SYSTEM HEALTH" />
        <PanelBody>
          {health.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
            : health.isError || !health.data ? <InlineError>Could not load system health.</InlineError>
            : (
              <div className="space-y-5">
                <dl className="grid grid-cols-[14rem_1fr] gap-x-6 gap-y-2 text-[13px]" data-testid="health-list">
                  <Row label="Database" value={health.data.database.ok ? "Reachable" : "Unreachable"} />
                  <Row label="OCR (T29)" value={health.data.ocr.available ? "Available"
                    : `Unavailable: ${health.data.ocr.reason.replaceAll("_", " ")}`} />
                  <Row label="Background worker (T28)" value={
                    <>
                      {health.data.worker.active_runs ?? "—"} active ·{" "}
                      last start {health.data.worker.last_async_start
                        ? new Date(health.data.worker.last_async_start).toLocaleString() : "never recorded"}
                      <div className="text-[12px] text-[var(--ink-600)]">{health.data.worker.note}</div>
                    </>
                  } />
                  <Row label="LLM used" value={`${yesNo(health.data.llm.used)}. ${health.data.llm.note}`} />
                </dl>
                <table className="w-full text-left text-[13px]" data-testid="health-specialists">
                  <thead className="font-mono text-[11px] uppercase tracking-[0.1em] text-[var(--ink-600)]">
                    <tr><th className="py-1.5 pr-4">Specialist</th><th className="pr-4">Version</th><th className="pr-4">Method</th><th className="pr-4">MCP tool</th><th>Writes</th></tr>
                  </thead>
                  <tbody>
                    {health.data.specialists.map((s) => (
                      <tr key={s.name} className="border-t border-[var(--rule)]">
                        <td className="py-1.5 pr-4">{s.task}</td>
                        <td className="pr-4 font-mono text-[12px]">{s.version}</td>
                        <td className="pr-4">{s.model_kind}{s.local ? " · local" : ""}</td>
                        <td className="pr-4 font-mono text-[12px]">{s.mcp_tool ?? "—"}</td>
                        <td>{yesNo(s.writes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </PanelBody>
      </Panel>
    </div>
  );
}
