import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import { ApiError, submitRegistration } from "@/lib/api";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

function friendlyError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429) return "Too many attempts. Please try again later.";
    if (err.status === 422) return "Check the form values and try again.";
  }
  if (err instanceof TypeError) return "Unable to reach the server.";
  return "Registration failed. Please try again.";
}

export default function Register() {
  const navigate = useNavigate();
  const [kind, setKind] = useState<"buyer" | "supplier">("buyer");
  const [orgName, setOrgName] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const orgN = orgName.trim();
    const fullN = fullName.trim();
    const emailN = email.trim();
    if (!orgN || !fullN || !emailN || !password) {
      setError("All fields are required.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+$/.test(emailN)) {
      setError("Enter a valid email address.");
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
      await submitRegistration({
        kind,
        organization_name: orgN,
        full_name: fullN,
        email: emailN,
        password,
      });
      navigate("/register/submitted", { replace: true });
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4" data-testid="register-root">
      <PageHeader
        kicker="CREATE ACCOUNT"
        title="Request a ProcureAI workspace"
        standfirst="A Platform Administrator reviews every new buyer or supplier account before it goes live."
      />
      <Panel>
        <PanelHeader label="REGISTRATION" />
        <PanelBody>
          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <Field label="ACCOUNT TYPE" htmlFor="reg-kind" required>
              <select
                id="reg-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as "buyer" | "supplier")}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-kind"
              >
                <option value="buyer">Buyer organisation</option>
                <option value="supplier">Supplier organisation</option>
              </select>
            </Field>
            <Field label="ORGANISATION NAME" htmlFor="reg-org" required>
              <input
                id="reg-org"
                type="text"
                maxLength={200}
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-org"
              />
            </Field>
            <Field label="FULL NAME" htmlFor="reg-name" required>
              <input
                id="reg-name"
                type="text"
                maxLength={200}
                autoComplete="name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-name"
              />
            </Field>
            <Field label="EMAIL" htmlFor="reg-email" required>
              <input
                id="reg-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-email"
              />
            </Field>
            <Field label="PASSWORD" htmlFor="reg-pw" required>
              <input
                id="reg-pw"
                type="password"
                autoComplete="new-password"
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-password"
              />
            </Field>
            <Field label="CONFIRM PASSWORD" htmlFor="reg-pw2" required>
              <input
                id="reg-pw2"
                type="password"
                autoComplete="new-password"
                minLength={8}
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="register-confirm"
              />
            </Field>
            {error && <InlineError>{error}</InlineError>}
            <Button type="submit" disabled={submitting} data-testid="register-submit">
              {submitting ? "Submitting…" : "Request access"}
            </Button>
            <div className="pt-2 text-[12px] text-[var(--ink-500)]">
              Have an account?{" "}
              <Link to="/login" className="text-[var(--accent)] underline">
                Sign in
              </Link>
              .
            </div>
          </form>
        </PanelBody>
      </Panel>
    </div>
  );
}
