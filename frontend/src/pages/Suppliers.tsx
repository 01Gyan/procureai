import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { Users } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelHeader, PanelBody } from "@/components/ui/panel";
import EmptyState from "@/components/common/EmptyState";
import { Button } from "@/components/ui/button";
import {
  Field,
  Td,
  Th,
  InlineError,
  InlineSuccess,
} from "@/pages/Projects";
import {
  createSupplier,
  ApiError,
  type Supplier,
  type SupplierCreate,
} from "@/lib/api";
import { formatDateTime, shortId } from "@/lib/format";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

export default function Suppliers() {
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [recent, setRecent] = useState<Supplier[]>([]);

  const createMutation = useMutation<Supplier, Error, SupplierCreate>({
    mutationFn: (payload) => createSupplier(payload),
    onSuccess: (supplier) => {
      setFormError(null);
      setRecent((prev) => [supplier, ...prev]);
      setName("");
      setContact("");
    },
    onError: (err) => {
      setFormError(
        err instanceof ApiError ? `${err.status} · ${err.message}` : err.message,
      );
    },
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError("Name is required.");
      return;
    }
    createMutation.mutate({
      name: trimmed,
      contact: contact.trim() ? contact.trim() : null,
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        kicker="SUPPLIERS"
        title="Suppliers"
        standfirst="Register vendors so their quotations can be matched to BOQ lines. A GET /suppliers listing endpoint is not implemented yet, so this page shows only suppliers added during the current session — nothing is fabricated."
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <PanelHeader
            label="CREATED THIS SESSION"
            meta={`${recent.length} RECORD${recent.length === 1 ? "" : "S"}`}
          />
          <PanelBody className="p-0">
            {recent.length === 0 ? (
              <div className="px-5">
                <EmptyState
                  icon={Users}
                  title="No suppliers created in this session"
                  description="Use the form on the right. Previously-created suppliers aren't shown here because listing is not an API yet — they live in the database and will appear once GET /suppliers lands."
                />
              </div>
            ) : (
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr className="border-b border-[var(--rule)] text-left">
                    <Th className="w-[15%]">ID</Th>
                    <Th>NAME</Th>
                    <Th>CONTACT</Th>
                    <Th className="w-[25%] text-right">CREATED</Th>
                  </tr>
                </thead>
                <tbody>
                  {recent.map((s) => (
                    <tr
                      key={s.id}
                      className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--surface-sunk)]"
                    >
                      <Td className="font-mono text-[12px] text-[var(--ink-600)] tabular-nums">
                        {shortId(s.id)}
                      </Td>
                      <Td className="font-medium text-[var(--ink-900)]">{s.name}</Td>
                      <Td className="text-[var(--ink-600)]">{s.contact ?? "—"}</Td>
                      <Td className="text-right font-mono text-[12px] tabular-nums text-[var(--ink-600)]">
                        {formatDateTime(s.created_at)}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </PanelBody>
        </Panel>

        <Panel>
          <PanelHeader label="ADD SUPPLIER" />
          <PanelBody>
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Field label="NAME" htmlFor="supplier-name" required>
                <input
                  id="supplier-name"
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={200}
                  autoComplete="off"
                  className={fieldClass}
                  disabled={createMutation.isPending}
                />
              </Field>
              <Field label="CONTACT" htmlFor="supplier-contact">
                <textarea
                  id="supplier-contact"
                  value={contact}
                  onChange={(e) => setContact(e.target.value)}
                  rows={3}
                  maxLength={5_000}
                  placeholder="Email, phone, address — optional."
                  className={fieldClass}
                  disabled={createMutation.isPending}
                />
              </Field>

              {formError && <InlineError>{formError}</InlineError>}
              {createMutation.isSuccess && !formError && (
                <InlineSuccess>Supplier created and added above.</InlineSuccess>
              )}

              <Button type="submit" disabled={createMutation.isPending}>
                {createMutation.isPending ? "Saving…" : "Add supplier"}
              </Button>
            </form>
          </PanelBody>
        </Panel>
      </div>
    </div>
  );
}
