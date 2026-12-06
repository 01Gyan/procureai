import { useState, type FormEvent } from "react";
import { useNavigate, useLocation, Link, Navigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";

import PageHeader from "@/components/ui/page-header";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";
import { Button } from "@/components/ui/button";
import { Field, InlineError } from "@/pages/Projects";
import {
  ApiError,
  loginOrg,
  whoami,
  type LoginOrgResult,
  type MembershipOption,
  type WhoAmI,
} from "@/lib/api";
import { LOGIN_ROLE_OPTIONS, postLoginPath, type LoginRoleGroup } from "@/lib/roles";

const fieldClass =
  "w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-[13px] text-[var(--ink-900)] placeholder:text-[var(--ink-400)] focus:outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60";

function friendlyError(err: unknown, roleGroup: LoginRoleGroup | ""): string {
  if (err instanceof ApiError) {
    if (err.status === 403) {
      const label = LOGIN_ROLE_OPTIONS.find((o) => o.value === roleGroup)?.label ?? "the selected role";
      return `This account is not authorized to sign in as ${label}. Choose the role assigned to your account.`;
    }
    if (err.status === 401) return "Invalid email or password, or your account has no active workspace yet.";
    if (err.status === 422) return "Enter a valid email address and password.";
    if (err.status === 429) return "Too many attempts. Please try again later.";
  }
  if (err instanceof TypeError) {
    return "Unable to reach the server. Please check your connection.";
  }
  return "Login failed. Please try again.";
}

export default function Login() {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [roleGroup, setRoleGroup] = useState<LoginRoleGroup | "">("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [memberships, setMemberships] = useState<MembershipOption[] | null>(null);
  const from = (location.state as { from?: string } | null)?.from;

  // Already signed in? Skip the form and go to the workspace for the
  // server-signed role. A 401 here is the normal "not signed in" answer.
  const session = useQuery<WhoAmI>({
    queryKey: ["whoami"],
    queryFn: ({ signal }) => whoami(signal),
    retry: false,
    staleTime: 5 * 60 * 1000,
  });

  async function navigateAfterLogin() {
    queryClient.clear();
    // One sign-in page for every role: read the signed role back from the
    // server and open that role's workspace. The client never picks a role.
    let role: string | null | undefined;
    try {
      const me = await whoami();
      queryClient.setQueryData(["whoami"], me);
      role = me.role;
    } catch {
      role = undefined; // the workspace gate re-checks and redirects
    }
    navigate(postLoginPath(role, from), { replace: true });
  }

  async function submitLogin(organizationId?: string) {
    setSubmitting(true);
    setError(null);
    try {
      const resp: LoginOrgResult = await loginOrg(email.trim(), password, organizationId, roleGroup || undefined);
      if (resp.select && resp.memberships && resp.memberships.length > 0) {
        setMemberships(resp.memberships);
      } else {
        await navigateAfterLogin();
      }
    } catch (err) {
      setError(friendlyError(err, roleGroup));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter email and password.");
      return;
    }
    if (!/^[^\s@]+@[^\s@]+$/.test(email.trim())) {
      setError("Enter a valid email address.");
      return;
    }
    if (!roleGroup) {
      setError("Select the role you are signing in as.");
      return;
    }
    await submitLogin();
  }

  async function pickOrg(organizationId: string) {
    await submitLogin(organizationId);
  }

  if (session.data && !submitting) {
    return <Navigate to={postLoginPath(session.data.role, from)} replace />;
  }

  return (
    <div className="mx-auto mt-12 max-w-md space-y-6 px-4">
      <PageHeader
        kicker="SIGN IN"
        title="ProcureAI access"
        standfirst="One sign-in for buyers, suppliers and platform administrators. Choose the role assigned to your account."
      />
      <Panel>
        <PanelHeader label="LOGIN" meta={<ShieldCheck className="h-4 w-4" aria-hidden="true" />} />
        <PanelBody>
          {memberships == null ? (
            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Field label="EMAIL" htmlFor="login-email" required>
                <input
                  id="login-email"
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={fieldClass}
                  disabled={submitting}
                  data-testid="login-email"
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
              <Field label="SIGN IN AS" htmlFor="login-role" required>
                <select
                  id="login-role"
                  value={roleGroup}
                  onChange={(e) => setRoleGroup(e.target.value as LoginRoleGroup | "")}
                  className={fieldClass}
                  disabled={submitting}
                  data-testid="login-role"
                >
                  <option value="">Select role…</option>
                  {LOGIN_ROLE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
              </Field>
              {error && <InlineError>{error}</InlineError>}
              <Button type="submit" disabled={submitting} data-testid="login-submit">
                {submitting ? "Signing in…" : "Sign in"}
              </Button>
              <div className="pt-2 text-[12px] text-[var(--ink-500)]">
                New here?{" "}
                <Link to="/register" className="text-[var(--accent)] underline" data-testid="login-register-link">
                  Register
                </Link>{" "}
                your buyer or supplier organisation.
              </div>
            </form>
          ) : (
            <div className="space-y-3" data-testid="login-picker">
              <p className="text-[13px] text-[var(--ink-700)]">
                You belong to several workspaces. Choose one to continue.
              </p>
              <ul className="space-y-2">
                {memberships.map((m) => (
                  <li key={m.organization_id}>
                    <button
                      type="button"
                      onClick={() => pickOrg(m.organization_id)}
                      disabled={submitting}
                      data-testid={`login-picker-org-${m.organization_id}`}
                      className="w-full rounded-[2px] border border-[var(--rule)] bg-[var(--surface-paper)] px-3 py-2 text-left text-[13px] text-[var(--ink-900)] hover:bg-[var(--surface-paper-hover)] disabled:opacity-60"
                    >
                      <span className="font-medium">{m.organization_name}</span>
                      <span className="ml-2 text-[11px] uppercase text-[var(--ink-500)]">
                        {m.organization_kind} · {m.role.replaceAll("_", " ")}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              {error && <InlineError>{error}</InlineError>}
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setMemberships(null);
                  setError(null);
                }}
              >
                Back
              </Button>
            </div>
          )}
        </PanelBody>
      </Panel>
    </div>
  );
}
