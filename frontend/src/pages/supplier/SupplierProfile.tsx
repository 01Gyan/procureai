import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import StatusPill from "@/components/ui/status-pill";
import { getSupplierProfile, isPendingMigration, supplierPortal, whoami, type CredentialCategory } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";

const CATEGORIES: CredentialCategory[] = ["license", "certification", "insurance", "financial", "legal", "safety", "other"];
const field = "rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-2.5 py-1.5 text-[13px] focus:outline-none focus:ring-2 focus:ring-[var(--accent)]";

/** Supplier organisation profile and declared credentials. Only the owner may
 *  add credentials (the server enforces it); a quotation user sees them
 *  read-only. Credentials are the supplier's own claims, not verified facts. */
export default function SupplierProfile() {
  const me = useQuery({ queryKey: ["whoami"], queryFn: ({ signal }) => whoami(signal), retry: false, staleTime: 5 * 60 * 1000 });
  const profile = useQuery({ queryKey: ["supplier-profile"], queryFn: ({ signal }) => getSupplierProfile(signal), retry: false });
  const canAdd = me.data?.role === "supplier_owner_admin";

  return (
    <div className="space-y-6">
      <PageHeader title="Organisation profile" standfirst="Your supplier organisation on ProcureAI, and the licences and certifications you declare to buyers." />

      <Panel>
        <PanelHeader label="ORGANISATION" />
        <PanelBody>
          {profile.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
            : profile.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load the organisation profile.</p>
            : profile.data ? (
              <dl className="grid grid-cols-[max-content_1fr] gap-x-8 gap-y-2.5 text-[13px]" data-testid="supplier-profile">
                <dt className="text-[var(--ink-400)]">Name</dt><dd className="text-[var(--ink-900)]">{profile.data.name}</dd>
                <dt className="text-[var(--ink-400)]">Status</dt><dd><StatusPill kind={profile.data.status === "active" ? "ok" : "review"}>{humanize(profile.data.status)}</StatusPill></dd>
                <dt className="text-[var(--ink-400)]">Your role</dt><dd className="text-[var(--ink-900)]">{me.data?.role ? humanize(me.data.role) : "—"}</dd>
                <dt className="text-[var(--ink-400)]">Members</dt><dd className="font-mono tabular-nums text-[var(--ink-900)]">{profile.data.member_count}</dd>
                <dt className="text-[var(--ink-400)]">Organisation created</dt><dd className="font-mono text-[12px] tabular-nums text-[var(--ink-900)]">{formatDateTime(profile.data.created_at)}</dd>
              </dl>
            ) : null}
          {profile.data && (canAdd
            ? <RenameOrg currentName={profile.data.name} />
            : <p className="mt-3 border-t border-[var(--rule)] pt-3 text-[12px] text-[var(--ink-400)]">Only your organisation's owner / admin can change the organisation name.</p>)}
        </PanelBody>
      </Panel>

      <Credentials canAdd={canAdd} />
    </div>
  );
}

function RenameOrg({ currentName }: { currentName: string }) {
  const qc = useQueryClient();
  const [name, setName] = useState(currentName);
  const [done, setDone] = useState(false);
  const mut = useMutation({
    mutationFn: () => supplierPortal.renameOrganization(name.trim()),
    onSuccess: () => {
      setDone(true);
      void qc.invalidateQueries({ queryKey: ["supplier-profile"] });
      void qc.invalidateQueries({ queryKey: ["whoami"] });
    },
    onError: () => setDone(false),
  });
  const trimmed = name.trim();
  const blocked = trimmed.length === 0 || trimmed.length > 200 || trimmed === currentName;
  return (
    <form
      className="mt-3 flex flex-wrap items-end gap-2 border-t border-[var(--rule)] pt-3"
      onSubmit={(e: FormEvent) => { e.preventDefault(); setDone(false); if (!blocked) mut.mutate(); }}
    >
      <label className="flex flex-col gap-1 text-[12px] text-[var(--ink-600)]">Organisation name
        <input className={field} maxLength={200} value={name}
          onChange={(e) => { setName(e.target.value); setDone(false); }} data-testid="supplier-org-name" />
      </label>
      <Button type="submit" size="sm" disabled={blocked || mut.isPending} data-testid="supplier-org-rename">
        {mut.isPending ? "Saving…" : "Save name"}
      </Button>
      {mut.isError && <span role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not rename the organisation.</span>}
      {done && <span className="text-[13px] text-[var(--flag-ok)]">Saved.</span>}
    </form>
  );
}

function Credentials({ canAdd }: { canAdd: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["supplier-credentials"], queryFn: ({ signal }) => supplierPortal.credentials(signal), retry: false });
  const [category, setCategory] = useState<CredentialCategory>("certification");
  const [title, setTitle] = useState("");
  const [issuer, setIssuer] = useState("");
  const [validUntil, setValidUntil] = useState("");
  const add = useMutation({
    mutationFn: () => supplierPortal.addCredential({ category, title: title.trim(), issuer: issuer.trim() || null, valid_until: validUntil || null }),
    onSuccess: () => { setTitle(""); setIssuer(""); setValidUntil(""); void qc.invalidateQueries({ queryKey: ["supplier-credentials"] }); },
  });
  const pending = isPendingMigration(q.error);

  return (
    <Panel>
      <PanelHeader label="COMPANY CREDENTIALS" />
      <PanelBody className="space-y-3">
        <p className="text-[12px] text-[var(--ink-600)]">Licences and certifications you declare. Buyers treat them as your claims until they verify them — nothing is marked verified here.</p>
        {canAdd && !pending && (
          <form className="flex flex-wrap items-end gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); add.mutate(); }}>
            <select className={field} aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value as CredentialCategory)}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
            </select>
            <input className={field} aria-label="Title" placeholder="e.g. ISO 9001:2015" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="cred-title" />
            <input className={field} aria-label="Issuer" placeholder="Issuer" maxLength={200} value={issuer} onChange={(e) => setIssuer(e.target.value)} />
            <label className="flex items-center gap-1 text-[12px]">Valid until
              <input type="date" className={field} value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
            </label>
            <Button type="submit" size="sm" disabled={!title.trim() || add.isPending} data-testid="cred-add">Add</Button>
          </form>
        )}
        {add.isError && <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not save the credential.</p>}
        {q.isLoading ? <p className="text-[13px] text-[var(--ink-600)]">Loading…</p>
          : pending ? <p className="text-[13px] text-[var(--ink-600)]" data-testid="credentials-pending">Credentials are not available until migration 20261207_0013 is applied.</p>
          : q.isError ? <p role="alert" className="text-[13px] text-[var(--flag-risk)]">Could not load credentials.</p>
          : (q.data ?? []).length === 0 ? <p className="text-[13px] text-[var(--ink-600)]">No credentials declared yet.</p>
          : (
            <ul className="divide-y divide-[var(--rule)] text-[13px]" data-testid="supplier-credentials">
              {q.data!.map((c) => (
                <li key={c.id} className="flex justify-between gap-3 py-1.5">
                  <span className="text-[var(--ink-900)]">{c.title}{c.issuer ? ` · ${c.issuer}` : ""}</span>
                  <span className="text-[var(--ink-600)]">{humanize(c.category)}{c.valid_until ? ` · valid until ${c.valid_until}` : ""}</span>
                </li>
              ))}
            </ul>
          )}
      </PanelBody>
    </Panel>
  );
}
