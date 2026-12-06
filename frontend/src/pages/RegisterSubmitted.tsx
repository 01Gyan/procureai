import { Link } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";

export default function RegisterSubmitted() {
  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4" data-testid="register-submitted-root">
      <PageHeader
        kicker="REQUEST SUBMITTED"
        title="Registration received — approval required"
        standfirst="Your organisation cannot sign in yet. A Platform Administrator must review and approve the request first."
      />
      <Panel>
        <PanelHeader label="WHAT HAPPENS NEXT" />
        <PanelBody>
          <ol className="list-decimal space-y-2 pl-5 text-[13px] text-[var(--ink-700)]">
            <li>Your request is queued for review. No access is granted until it is approved.</li>
            <li>A Platform Administrator approves or rejects the request.</li>
            <li>
              Once approved, sign in with the email and password you just registered. Your buyer
              or supplier workspace opens automatically.
            </li>
          </ol>
          <div className="mt-4">
            <Button asChild size="sm" variant="outline" data-testid="register-submitted-login">
              <Link to="/login">Back to sign in</Link>
            </Button>
          </div>
        </PanelBody>
      </Panel>
    </div>
  );
}
