import { useState, type FormEvent } from "react";
import { useNavigate, useLocation } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import { ApiError, login } from "@/lib/api";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

export default function Login() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError("Enter both username and password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await login(username.trim(), password);
      queryClient.clear();
      const from = (location.state as { from?: string } | null)?.from ?? "/dashboard";
      navigate(from, { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? "Invalid credentials."
          : err instanceof Error
            ? err.message
            : "Login failed.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4">
      <PageHeader
        kicker="SIGN IN"
        title="ProcureAI access"
        standfirst="This is a shared-credential demo deployment. Authentication confirms the session, not an individual reviewer's identity."
      />
      <Panel>
        <PanelHeader label="LOGIN" meta={<ShieldCheck className="h-4 w-4" aria-hidden="true" />} />
        <PanelBody>
          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <Field label="USERNAME" htmlFor="login-username" required>
              <input
                id="login-username"
                type="text"
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="login-username"
              />
            </Field>
            <Field label="PASSWORD" htmlFor="login-password" required>
              <input
                id="login-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="login-password"
              />
            </Field>
            {error && <InlineError>{error}</InlineError>}
            <Button type="submit" disabled={submitting} data-testid="login-submit">
              {submitting ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </PanelBody>
      </Panel>
    </div>
  );
}
