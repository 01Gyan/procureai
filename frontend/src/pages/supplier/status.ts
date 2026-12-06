import type { StatusKind } from "@/components/ui/status-pill";

/** Supplier invitation/engagement status → pill kind. A decline is a choice,
 *  not a failure, so it reads neutral; a missing/expired window is unknown. */
export function opportunityStatusKind(status: string): StatusKind {
  switch (status) {
    case "accepted": return "ok";
    case "submitted": return "neutral";
    case "invited": return "review";
    case "declined": case "withdrawn": return "neutral";
    case "expired": case "closed": return "unknown";
    default: return "neutral";
  }
}
