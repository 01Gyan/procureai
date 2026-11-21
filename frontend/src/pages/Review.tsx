import { ShieldCheck } from "lucide-react";

import EmptyState from "@/components/common/EmptyState";
import PageHeader from "@/components/ui/page-header";

/**
 * Human review / approval workflow — lands on 28 Nov with RiskGraph and
 * DecisionTrace. Kept as a stub here so the route doesn't 404.
 */
export default function Review() {
  return (
    <div className="space-y-6">
      <PageHeader
        kicker="REVIEW & APPROVE"
        title="Human review queue"
        standfirst="Items with cautious flags, unresolved risks or pending approvals will surface here. The review workflow is scheduled for the 28 Nov milestone."
      />
      <div className="mx-auto max-w-2xl">
        <EmptyState
          icon={ShieldCheck}
          title="Not implemented yet"
          description="Scheduled for 28 Nov — RiskGraph + DecisionTrace + human approval. Nothing here can be shown without inventing data."
        />
      </div>
    </div>
  );
}
