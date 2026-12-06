import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";

import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { documentContentUrl, locateEvidence, type EvidenceLocation } from "@/lib/api";

export interface EvidenceViewerTarget {
  projectId: string;
  documentId: string;
  filename: string;
  /** 1-indexed page from source_ref.page_no. Optional — unknown pages still
   *  open the document at page 1. */
  page?: number | null;
  /** Short label for the dialog header, e.g. "QUOTE p.1 L4". */
  label: string;
  /** T26: row text to re-locate in the document's extracted text. When set,
   *  the dialog shows whether it was found (and where) — never assumed. */
  quote?: string | null;
}

const LOCATE_COPY: Record<EvidenceLocation["verification"], string> = {
  located: "Text found in the document",
  not_located: "Text NOT found in the extracted document — check manually",
  unreadable: "Document has no readable text — cannot verify",
  reference_only: "Structured reference only — text not re-checked",
  external_unverified: "External source — not verified",
};

interface Props {
  target: EvidenceViewerTarget | null;
  onClose: () => void;
}

/** Evidence viewer dialog — fetches the PDF, wraps it in a blob URL (keeps
 *  the iframe same-origin), and relies on the browser's built-in PDF viewer
 *  for page navigation via the `#page=N` fragment. */
export default function EvidenceDialog({ target, onClose }: Props) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const currentUrlRef = useRef<string | null>(null);
  const [location, setLocation] = useState<EvidenceLocation | null>(null);
  const [locateFailed, setLocateFailed] = useState(false);

  useEffect(() => {
    setLocation(null);
    setLocateFailed(false);
    if (!target?.quote?.trim()) return;
    const ctrl = new AbortController();
    locateEvidence(target.documentId, target.quote.trim(), target.page, ctrl.signal)
      .then(setLocation)
      .catch(() => { if (!ctrl.signal.aborted) setLocateFailed(true); });
    return () => ctrl.abort();
  }, [target]);

  // Fetch the PDF whenever the target changes; revoke any prior blob URL.
  useEffect(() => {
    if (!target) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    setBlobUrl(null);

    fetch(documentContentUrl(target.projectId, target.documentId))
      .then(async (resp) => {
        if (!resp.ok) {
          let detail: string = resp.statusText;
          try {
            const body = await resp.json();
            detail = typeof body.detail === "string" ? body.detail : resp.statusText;
          } catch {
            /* non-JSON response */
          }
          if (cancelled) return;
          const fileGone =
            resp.status === 410 || detail === "file_missing_after_restart";
          setError(
            fileGone
              ? "The stored file is no longer available — the server restarted and V1 uses ephemeral storage. Please re-upload the document to view it again."
              : resp.status === 404
                ? "Document not found or not part of this project."
                : resp.status === 415
                  ? "Inline preview is not available for this document type."
                  : `Could not load evidence — ${resp.status} ${detail}`,
          );
          setLoading(false);
          return;
        }
        const blob = await resp.blob();
        if (cancelled) return;
        const url = URL.createObjectURL(blob);
        currentUrlRef.current = url;
        setBlobUrl(url);
        setLoading(false);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e instanceof Error ? e.message : String(e));
        setLoading(false);
      });

    return () => {
      cancelled = true;
      if (currentUrlRef.current) {
        URL.revokeObjectURL(currentUrlRef.current);
        currentUrlRef.current = null;
      }
    };
  }, [target]);

  // Esc closes.
  useEffect(() => {
    if (!target) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [target, onClose]);

  if (!target) return null;

  // Prefer the page where the text was actually found.
  const page = location?.verification === "located" && location.page_no ? location.page_no : target.page;
  const iframeSrc = blobUrl
    ? page && page > 0
      ? `${blobUrl}#page=${page}`
      : blobUrl
    : null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Evidence viewer for ${target.filename}`}
      data-testid="evidence-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ink-900)]/60 p-6"
      onClick={onClose}
    >
      <div className="w-full max-w-5xl" onClick={(e) => e.stopPropagation()}>
        <Panel>
          <PanelHeader
            label={target.label}
            meta={
              <span className="inline-flex items-center gap-3">
                <span
                  className="font-mono text-[11px] uppercase tracking-[0.14em] text-[var(--ink-600)]"
                  data-testid="evidence-dialog-source"
                >
                  {target.filename}
                  {page ? ` · PAGE ${page}` : ""}
                </span>
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Close evidence viewer"
                  data-testid="evidence-dialog-close"
                  className="rounded-[2px] p-1 text-[var(--ink-600)] hover:bg-[var(--surface-sunk)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                >
                  <X className="h-4 w-4" />
                </button>
              </span>
            }
          />
          <PanelBody className="p-0">
            {target.quote?.trim() && (
              <div
                className="border-b border-[var(--rule)] px-5 py-2.5 text-[13px]"
                data-testid="evidence-dialog-locate"
                aria-live="polite"
              >
                {location ? (
                  <>
                    <span className={location.verification === "located" ? "text-[var(--ink-900)]" : "text-[var(--flag-risk)]"}>
                      {LOCATE_COPY[location.verification] ?? location.verification}
                      {location.verification === "located" && location.page_no ? ` on page ${location.page_no}` : ""}.
                    </span>
                    {location.excerpt && (
                      <q className="ml-2 text-[var(--ink-600)]">{location.excerpt}</q>
                    )}
                    {location.note && <span className="ml-2 text-[12px] text-[var(--ink-600)]">({location.note})</span>}
                  </>
                ) : locateFailed ? (
                  <span className="text-[var(--ink-600)]">Text check unavailable — verification unknown.</span>
                ) : (
                  <span className="text-[var(--ink-600)]">Checking the text against the document…</span>
                )}
              </div>
            )}
            {loading && (
              <p className="px-5 py-10 text-sm text-[var(--ink-600)]">
                Loading document…
              </p>
            )}
            {error && (
              <p
                className="px-5 py-10 text-sm text-[var(--flag-risk)]"
                data-testid="evidence-dialog-error"
              >
                {error}
              </p>
            )}
            {iframeSrc && (
              <iframe
                src={iframeSrc}
                title={`${target.filename} page ${page ?? 1}`}
                data-testid="evidence-dialog-iframe"
                className="block h-[70vh] w-full border-0"
              />
            )}
          </PanelBody>
        </Panel>
      </div>
    </div>
  );
}
