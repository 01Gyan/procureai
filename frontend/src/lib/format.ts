/** Shared formatters so date/status/size render consistently across screens. */

import type { StatusKind } from "@/components/ui/status-pill";

const DATE_FORMATTER = new Intl.DateTimeFormat(undefined, {
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});

export function formatDateTime(iso: string): string {
  try {
    return DATE_FORMATTER.format(new Date(iso));
  } catch {
    return iso;
  }
}

/** Short ID (first 8 chars of a UUID) for compact table display. */
export function shortId(id: string): string {
  return id.slice(0, 8);
}

export function projectStatusToKind(status: string): StatusKind {
  switch (status) {
    case "approved":
      return "ok";
    case "in_review":
      return "review";
    case "archived":
      return "unknown";
    case "draft":
    default:
      return "neutral";
  }
}

export function documentParseStatusToKind(status: string): StatusKind {
  switch (status) {
    case "parsed":
      return "ok";
    case "failed":
      return "risk";
    case "pending":
      return "review";
    default:
      return "unknown";
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** Backend enum → reader label: "in_review" → "In review". Display only;
 *  never send the result back to the API. */
export function humanize(value: string): string {
  const s = value.replace(/[._]/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** "boq" / "rfq" are acronyms; every other document type reads as a word. */
export function documentTypeLabel(type: string): string {
  return type === "boq" || type === "rfq" ? type.toUpperCase() : humanize(type);
}

/** Pill label for Document.parse_status.
 *
 * The backend's "parsed" only records that EXTRACTION succeeded — the BOQ /
 * quote row count is a separate thing. Showing "EXTRACTED" avoids implying
 * that items are ready; the row count rendered below the pill (where the
 * caller has it) says whether any rows were produced. */
export function documentParseLabel(status: string): string {
  if (status === "parsed") return "extracted";
  return status;
}

/** Translate parse-items doc_warnings codes into a short, user-facing sentence.
 *
 * Returns an empty string when the warnings list is empty. Unknown codes are
 * passed through verbatim (so we never hide a real signal), but SQL-shaped
 * messages are suppressed so raw DB error text cannot reach the UI through
 * this channel. */
export function formatParseWarnings(warnings: string[] | undefined | null): string {
  if (!warnings || warnings.length === 0) return "";
  const parts = warnings.map(humanizeParseWarning).filter(Boolean);
  if (parts.length === 0) return "";
  return `Warnings: ${parts.join("; ")}.`;
}

function humanizeParseWarning(code: string): string {
  // Guard: never relay raw SQL fragments as if they were parser warnings.
  const low = code.toLowerCase();
  if (low.includes("select ") || low.includes("insert ") || low.includes("traceback")) {
    return "";
  }
  if (code.startsWith("unsupported_boq_layout:missing_header_columns:")) {
    const missing = code.slice("unsupported_boq_layout:missing_header_columns:".length);
    return `missing required header columns (${missing})`;
  }
  if (code.startsWith("unsupported_boq_layout:no_header_row_in_sheet:")) {
    const sheet = code.slice("unsupported_boq_layout:no_header_row_in_sheet:".length);
    return `no BOQ header row detected in sheet "${sheet}"`;
  }
  if (code.startsWith("no_boq_sheet_detected")) {
    return "no BOQ-like worksheet detected in the workbook";
  }
  if (code === "no_items_extracted") {
    return "no priced rows were detected";
  }
  if (code === "no_sheets_in_workbook") {
    return "the workbook has no sheets";
  }
  if (code.startsWith("skipped_parent_rows:")) {
    const n = code.slice("skipped_parent_rows:".length);
    return `${n} parent / sub-total row(s) skipped`;
  }
  if (code === "missing_supplier_name") {
    return "no supplier name was found";
  }
  if (code.startsWith("no_matching_supplier:")) {
    return "no registered supplier matched the name on the document";
  }
  if (code.startsWith("ambiguous_supplier_match:")) {
    return "the supplier name matched more than one registered supplier";
  }
  // Pass-through for any code we have not translated yet.
  return code;
}


/** Translate SpecCheck run warnings into a short, user-facing summary.
 *
 * Groups `no_requirements_for_boq_line:N` into a single actionable line that
 * names the specific BOQ lines and points at the attribute-seed step. Returns
 * an empty string when there's nothing to say. Unknown codes pass through so
 * no signal is hidden.
 */
export function formatSpecCheckWarnings(warnings: string[] | undefined | null): string {
  if (!warnings || warnings.length === 0) return "";
  const unseededLines: number[] = [];
  const others: string[] = [];
  for (const w of warnings) {
    if (w.startsWith("no_requirements_for_boq_line:")) {
      const n = Number(w.slice("no_requirements_for_boq_line:".length));
      if (Number.isFinite(n)) unseededLines.push(n);
      continue;
    }
    if (w === "no_confirmed_matches") {
      others.push("no confirmed matches — confirm at least one suggested match first");
      continue;
    }
    if (w === "no_matches_in_project") {
      others.push("no matches at all — run matching before SpecCheck");
      continue;
    }
    others.push(w);
  }
  const parts: string[] = [];
  if (unseededLines.length) {
    const unique = Array.from(new Set(unseededLines)).sort((a, b) => a - b);
    const listed = unique.join(", ");
    const pl = unique.length === 1 ? "" : "s";
    parts.push(
      `BOQ line${pl} ${listed} ${unique.length === 1 ? "has" : "have"} no seeded requirements — upload the attribute-seed files in the SpecCheck preparation panel to evaluate ${unique.length === 1 ? "it" : "them"}`,
    );
  }
  return parts.concat(others).join("; ");
}


/** Translate Anomaly scan warnings into a short, user-facing summary.
 *
 * Groups per-BOQ codes (`insufficient_peers`, `mixed_currencies_in_group`,
 * `mixed_units_in_group`) and aggregates `missing_price:…` row counts so a
 * long warning list stays readable. Unknown codes pass through. Returns an
 * empty string when there's nothing to say. */
export function formatAnomalyWarnings(warnings: string[] | undefined | null): string {
  if (!warnings || warnings.length === 0) return "";
  const insufficient: Array<{ line: number; n: number }> = [];
  const mixedCurrencyLines: number[] = [];
  const mixedUnitLines: number[] = [];
  let missingPriceCount = 0;
  const others: string[] = [];
  for (const w of warnings) {
    let m: RegExpMatchArray | null;
    if ((m = w.match(/^insufficient_peers:boq_line_(\d+):n=(\d+)/))) {
      insufficient.push({ line: Number(m[1]), n: Number(m[2]) });
    } else if ((m = w.match(/^mixed_currencies_in_group:boq_line_(\d+)/))) {
      mixedCurrencyLines.push(Number(m[1]));
    } else if ((m = w.match(/^mixed_units_in_group:boq_line_(\d+)/))) {
      mixedUnitLines.push(Number(m[1]));
    } else if (w.startsWith("missing_price:")) {
      missingPriceCount += 1;
    } else if (w === "no_confirmed_matches") {
      others.push("no confirmed matches — confirm at least one suggested match first");
    } else if (w === "no_matches_in_project") {
      others.push("no matches at all — run matching before scanning");
    } else if (w === "no_usable_matches") {
      others.push("no usable matches — every candidate was excluded by unit or quantity mismatch");
    } else {
      others.push(w);
    }
  }
  const parts: string[] = [];
  if (insufficient.length) {
    const summary = insufficient.map((i) => `line ${i.line} (n=${i.n})`).join(", ");
    parts.push(
      `insufficient peers for ${summary} — need ≥3 confirmed matches with the same unit and currency`,
    );
  }
  if (mixedCurrencyLines.length) {
    const unique = Array.from(new Set(mixedCurrencyLines)).sort((a, b) => a - b);
    const pl = unique.length === 1 ? "" : "s";
    parts.push(`mixed currencies on BOQ line${pl} ${unique.join(", ")} — cannot compare across currencies`);
  }
  if (mixedUnitLines.length) {
    const unique = Array.from(new Set(mixedUnitLines)).sort((a, b) => a - b);
    const pl = unique.length === 1 ? "" : "s";
    parts.push(`mixed units on BOQ line${pl} ${unique.join(", ")} — cannot compare across units`);
  }
  if (missingPriceCount > 0) {
    const pl = missingPriceCount === 1 ? "" : "s";
    parts.push(`${missingPriceCount} quote item${pl} excluded (no unit_price)`);
  }
  return parts.concat(others).join("; ");
}
