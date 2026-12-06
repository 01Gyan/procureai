import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams, useNavigate } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import {
  ApiError,
  acceptInvitation,
  getInvitationPreview,
  type InvitationPreview,
} from "@/lib/api";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

function friendlyError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 404) {
      return "This invitation link is invalid, has expired, or has already been used. Ask your administrator for a new invitation.";
    }
    if (err.status === 409) return "This invitation has already been accepted — you are already a member of that workspace. Sign in instead.";
    if (err.status === 429) return "Too many attempts. Please try again later.";
    if (err.status === 422) return "Check the form values and try again.";
  }
  if (err instanceof TypeError) return "Unable to reach the server. Please check your connection.";
  return "Failed to accept the invitation. Please try again.";
}

export default function InviteAccept() {
  const { token = "" } = useParams<{ token: string }>();
  const navigate = useNavigate();
  const [preview, setPreview] = useState<InvitationPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const p = await getInvitationPreview(token);
        if (!cancelled) setPreview(p);
      } catch (err) {
        if (!cancelled) setError(friendlyError(err));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [token]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!fullName.trim() || !password) {
      setError("Full name and password are required.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await acceptInvitation(token, fullName.trim(), password);
      setSuccess(true);
      setTimeout(() => navigate("/login", { replace: true }), 1500);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4" data-testid="invite-accept-root">
      <PageHeader
        kicker="INVITATION"
        title="Join a ProcureAI workspace"
        standfirst="Confirm your details and set a password to activate your account."
      />
      <Panel>
        <PanelHeader label="INVITATION" />
        <PanelBody>
          {loading ? (
            <p className="text-[13px] text-[var(--ink-500)]">Loading invitation…</p>
          ) : preview == null ? (
            <InlineError>{error ?? "Invitation not available."}</InlineError>
          ) : success ? (
            <p className="text-[13px] text-[var(--ink-700)]" data-testid="invite-success">
              Invitation accepted. Redirecting to sign-in…
            </p>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <div className="rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] p-3 text-[12px] text-[var(--ink-700)]">
                <div>Organisation: <strong>{preview.organization_name}</strong></div>
                <div>Workspace: {preview.organization_kind}</div>
                <div>Role: {preview.role.replaceAll("_", " ")}</div>
                <div>Email: {preview.email}</div>
              </div>
              <Field label="FULL NAME" htmlFor="inv-name" required>
                <input
                  id="inv-name"
                  type="text"
                  maxLength={200}
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className={fieldClass}
                  disabled={submitting}
                  data-testid="invite-name"
                />
              </Field>
              <Field label="PASSWORD" htmlFor="inv-pw" required>
                <input
                  id="inv-pw"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={fieldClass}
                  disabled={submitting}
                  data-testid="invite-password"
                />
              </Field>
              <Field label="CONFIRM PASSWORD" htmlFor="inv-pw2" required>
                <input
                  id="inv-pw2"
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  className={fieldClass}
                  disabled={submitting}
                  data-testid="invite-confirm"
                />
              </Field>
              {error && <InlineError>{error}</InlineError>}
              <p className="text-[12px] text-[var(--ink-500)]">
                Already have a ProcureAI account with this email? Your existing password stays
                unchanged — after accepting, sign in with it.
              </p>
              <Button type="submit" disabled={submitting} data-testid="invite-submit">
                {submitting ? "Accepting…" : "Accept invitation"}
              </Button>
            </form>
          )}
        </PanelBody>
      </Panel>
      <p className="text-[12px] text-[var(--ink-500)]">
        <Link to="/login" className="text-[var(--accent)] underline" data-testid="invite-login-link">
          Back to sign in
        </Link>
      </p>
    </div>
  );
}
