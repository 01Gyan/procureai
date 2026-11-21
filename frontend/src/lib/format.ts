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
