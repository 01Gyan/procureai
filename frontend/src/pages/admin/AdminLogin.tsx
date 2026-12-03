import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import {
  ApiError,
  getPlatformOrgId,
  loginOrg,
  logout,
  whoami,
  type WhoAmI,
} from "@/lib/api";

const PLATFORM_ADMIN_ROLE = "platform_super_admin";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

/** Map an unknown error into a user-facing message. Keeps backend stack
 * traces and detail strings off the UI — only well-known HTTP statuses
 * get their own copy; anything else collapses to a generic fallback. */
function friendlyLoginError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401) return "Invalid credentials.";
    if (err.status === 429) return "Too many attempts. Please try again later.";
    if (err.status === 503) return "Platform Admin is not available right now.";
  }
  if (err instanceof TypeError) {
    // fetch() rejects with TypeError on transport failure (offline, DNS, etc.).
    return "Unable to reach the server. Please check your connection.";
  }
  return "Login failed. Please try again.";
}

function friendlyOrgIdError(err: unknown): string {
  if (err instanceof ApiError && err.status === 429) {
    return "Too many attempts. Please try again later.";
  }
  if (err instanceof ApiError && err.status === 503) {
    return "Platform Admin is not available right now.";
  }
  if (err instanceof TypeError) {
    return "Unable to reach the server. Please check your connection.";
  }
  return "Platform Admin is not available right now.";
}

export default function AdminLogin() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  // Organisation ID is loaded on mount and held only in component state —
  // never in localStorage, sessionStorage, or any other persisted store.
  const [orgId, setOrgId] = useState<string | null>(null);
  const [orgIdError, setOrgIdError] = useState<string | null>(null);
  const [orgIdLoading, setOrgIdLoading] = useState<boolean>(true);

  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const resp = await getPlatformOrgId();
        if (!cancelled) {
          setOrgId(resp.organization_id);
          setOrgIdError(null);
        }
      } catch (e) {
        if (!cancelled) {
          setOrgIdError(friendlyOrgIdError(e));
        }
      } finally {
        if (!cancelled) setOrgIdLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  async function handleSubmit(e: FormEvent): Promise<void> {
    e.preventDefault();
    if (submitting) return;                    // duplicate-submission guard
    if (!orgId) {                              // org-id not loaded → refuse
      setError("Platform Admin is not available right now.");
      return;
    }
    if (!email.trim() || !password) {
      setError("Enter both email and password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await loginOrg(email.trim(), password, orgId);
      // Freshly issued session — invalidate any stale whoami and read the
      // signed role back from the server.
      queryClient.removeQueries({ queryKey: ["whoami"] });
      const me: WhoAmI = await whoami();
      // Strict equality + typeof guard — matches AdminGate.
      if (typeof me.role !== "string" || me.role !== PLATFORM_ADMIN_ROLE) {
        // The credentials were valid but the account lacks admin rights.
        // Do NOT leave the V2 session cookie in place — log out so the
        // caller is not a half-authenticated non-admin.
        try { await logout(); } catch { /* best-effort */ }
        queryClient.clear();
        setError(
          "This account is not authorized for the Platform Admin workspace.",
        );
        return;
      }
      // Seed the shared cache so AdminGate does not have to re-probe.
      queryClient.setQueryData(["whoami"], me);
      navigate("/admin", { replace: true });
    } catch (e) {
      setError(friendlyLoginError(e));
    } finally {
      setSubmitting(false);
    }
  }

  const loginDisabled = submitting || orgIdLoading || !orgId;

  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4">
      <PageHeader
        kicker="PLATFORM ADMIN"
        title="Platform Admin sign in"
        standfirst="Dedicated sign in for the Platform Super Admin. Business users use the regular sign-in page."
      />
      <Panel>
        <PanelHeader label="SIGN IN" meta={<ShieldCheck className="h-4 w-4" aria-hidden="true" />} />
        <PanelBody>
          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            <Field label="EMAIL" htmlFor="admin-login-email" required>
              <input
                id="admin-login-email"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="admin-login-email"
              />
            </Field>
            <Field label="PASSWORD" htmlFor="admin-login-password" required>
              <input
                id="admin-login-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={fieldClass}
                disabled={submitting}
                data-testid="admin-login-password"
              />
            </Field>
            {orgIdError && !error && <InlineError>{orgIdError}</InlineError>}
            {error && <InlineError>{error}</InlineError>}
            <Button
              type="submit"
              disabled={loginDisabled}
              data-testid="admin-login-submit"
            >
              {submitting ? "Signing in…" : "Sign in"}
            </Button>
          </form>
        </PanelBody>
      </Panel>
    </div>
  );
}
