/**
 * Thin fetch wrapper for the ProcureAI backend.
 *
 * Base URL comes from `VITE_API_BASE_URL` (set in `frontend/.env`, defaults to
 * `http://127.0.0.1:8000`). No data is ever invented here: a failed call
 * surfaces as a real `ApiError` so the UI can render an "unknown" state
 * instead of pretending the backend returned something.
 */

const DEFAULT_BASE_URL = "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL?.trim();
  return configured && configured.length > 0 ? configured : DEFAULT_BASE_URL;
}

export class ApiError extends Error {
  readonly status: number;
  readonly url: string;
  readonly body: unknown;

  constructor(message: string, status: number, url: string, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.url = url;
    this.body = body;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, "body"> {
  json?: unknown;
  body?: BodyInit | null;
  signal?: AbortSignal;
}

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const CSRF_COOKIE = "procureai_csrf";
const CSRF_HEADER = "X-CSRF-Token";

function readCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie
    .split(";")
    .map((p) => p.trim())
    .find((p) => p.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : "";
}

/** Cross-origin-safe CSRF token store.
 *
 * In a cross-origin deploy (Vercel frontend → Render backend) document.cookie
 * on the frontend origin cannot read a cookie set by the backend origin, so
 * the backend must deliver the token through the response body of /auth/login
 * and /auth/me. We keep it in module-level memory; it is cleared on logout
 * and on any session-expired event. The same-origin dev/test path still falls
 * back to readCookie(CSRF_COOKIE) if the in-memory value is missing.
 */
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

function resolveCsrfToken(): string {
  return csrfToken ?? readCookie(CSRF_COOKIE);
}

/** Dispatch a 401 globally so AuthGate (or a top-level listener) can redirect
 *  the user to /login without every call site handling it. */
export const SESSION_EXPIRED_EVENT = "procureai:session-expired";

export async function apiRequest<T = unknown>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { json, body, headers, method, ...rest } = options;
  const url = buildUrl(path);
  const upperMethod = (method ?? "GET").toUpperCase();
  const mergedHeaders: Record<string, string> = {
    Accept: "application/json",
    ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
    ...((headers as Record<string, string> | undefined) ?? {}),
  };
  if (UNSAFE_METHODS.has(upperMethod)) {
    const csrf = resolveCsrfToken();
    if (csrf && !(CSRF_HEADER in mergedHeaders)) mergedHeaders[CSRF_HEADER] = csrf;
  }
  const init: RequestInit = {
    ...rest,
    method,
    headers: mergedHeaders,
    body: body ?? (json !== undefined ? JSON.stringify(json) : undefined),
    credentials: "include",
  };

  const response = await fetch(url, init);
  if (!response.ok) {
    let parsed: unknown = undefined;
    try {
      parsed = await response.json();
    } catch {
      /* non-JSON body */
    }
    const detail =
      extractDetail(parsed) ?? `${response.status} ${response.statusText}`;
    // Don't fire on the auth probes themselves — /auth/me's 401 is the
    // expected first-load answer AuthGate consumes directly, and /auth/login
    // signals bad creds, not an expired session.
    if (
      response.status === 401
      && typeof window !== "undefined"
      && !path.startsWith("/auth/")
    ) {
      // Any protected 401 means the session the in-memory token was bound to
      // is gone; drop it so a subsequent login writes a fresh one.
      csrfToken = null;
      window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT, { detail: { path } }));
    }
    throw new ApiError(detail, response.status, url, parsed);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function apiGet<T = unknown>(
  path: string,
  options: Omit<ApiRequestOptions, "method" | "body" | "json"> = {},
): Promise<T> {
  return apiRequest<T>(path, { ...options, method: "GET" });
}

function buildUrl(path: string): string {
  const base = getApiBaseUrl().replace(/\/+$/, "");
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}

/**
 * FastAPI returns `{"detail": "..."}` for most errors and
 * `{"detail": [{loc, msg, type, ...}]}` for 422 validation errors. Normalize
 * both into a single user-readable string.
 */
function extractDetail(body: unknown): string | undefined {
  if (!body || typeof body !== "object") return undefined;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") {
    if (detail === "file_missing_after_restart") {
      return "The stored file is no longer available — the server restarted and V1 uses ephemeral storage. Please re-upload the document.";
    }
    return detail;
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map((e) => {
        if (e && typeof e === "object" && "msg" in e) {
          const loc = Array.isArray((e as { loc?: unknown }).loc)
            ? ((e as { loc: unknown[] }).loc.slice(-1)[0] as string)
            : undefined;
          return loc ? `${loc}: ${(e as { msg: string }).msg}` : (e as { msg: string }).msg;
        }
        return JSON.stringify(e);
      })
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  if (detail && typeof detail === "object") {
    return JSON.stringify(detail);
  }
  return undefined;
}

// ---- Health ----

export interface HealthResponse {
  status: string;
  app_env: string;
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiGet<HealthResponse>("/health", { signal });
}

// ---- Project ----

export type ProjectStatus = "draft" | "in_review" | "approved" | "archived";

export interface Project {
  id: string;
  display_id?: string | null;
  name: string;
  description: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreate {
  name: string;
  description?: string | null;
  status?: ProjectStatus;
}

export function listProjects(signal?: AbortSignal): Promise<Project[]> {
  return apiGet<Project[]>("/projects", { signal });
}

export function createProject(
  payload: ProjectCreate,
  signal?: AbortSignal,
): Promise<Project> {
  return apiRequest<Project>("/projects", {
    method: "POST",
    json: payload,
    signal,
  });
}

export interface ProjectUpdate {
  name: string;
  description: string | null;
  status: ProjectStatus;
}

export function updateProject(
  projectId: string,
  payload: ProjectUpdate,
  signal?: AbortSignal,
): Promise<Project> {
  return apiRequest<Project>(`/projects/${projectId}`, {
    method: "PUT",
    json: payload,
    signal,
  });
}

export function deleteProject(
  projectId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/projects/${projectId}`, { method: "DELETE", signal });
}

// ---- Supplier ----

export interface Supplier {
  id: string;
  display_id?: string | null;
  name: string;
  contact: string | null;
  created_at: string;
  updated_at: string;
}

export interface SupplierCreate {
  name: string;
  contact?: string | null;
}

export function createSupplier(
  payload: SupplierCreate,
  signal?: AbortSignal,
): Promise<Supplier> {
  return apiRequest<Supplier>("/suppliers", {
    method: "POST",
    json: payload,
    signal,
  });
}

export function listSuppliers(signal?: AbortSignal): Promise<Supplier[]> {
  return apiGet<Supplier[]>("/suppliers", { signal });
}

// ---- Auth ----

export interface WhoAmI {
  username: string;
  csrf_token: string;
  shared_credential_warning: string;
  // Populated ONLY on V2 (DB-backed) sessions. V1 legacy sessions omit
  // these fields entirely (the backend uses response_model_exclude_none),
  // so existing V1 call-sites that read only username/csrf_token keep
  // working unchanged.
  role?: string | null;
  organization_id?: string | null;
}

export interface LoginResponse {
  csrf_token: string;
}

export async function login(username: string, password: string): Promise<void> {
  const resp = await apiRequest<LoginResponse>("/auth/login", {
    method: "POST",
    json: { username, password },
  });
  csrfToken = resp?.csrf_token ?? null;
}

// ---- Platform Admin (T31 MVP-3 Phase 3.6a) ----
// Public helper used BEFORE the admin can authenticate: resolves the
// single Platform organization UUID so AdminLogin can POST it to
// /auth/login/org. The backend endpoint is rate-limited and returns 503
// if zero or more than one platform org exists — the caller must handle
// those errors as they would any other ApiError.

export interface PlatformOrgIdResponse {
  organization_id: string;
}

export function getPlatformOrgId(
  signal?: AbortSignal,
): Promise<PlatformOrgIdResponse> {
  return apiGet<PlatformOrgIdResponse>("/auth/platform-org-id", { signal });
}

// Admin stats (Phase 3.6b): dashboard aggregate counts. GET-only,
// gated server-side by require_platform_super_admin. Counts follow
// the approved rules — active-only, platform tenant excluded.

export interface AdminStats {
  organizations_total: number;
  organizations_buyer: number;
  organizations_supplier: number;
  users_total: number;
}

export function getAdminStats(signal?: AbortSignal): Promise<AdminStats> {
  return apiGet<AdminStats>("/admin/stats", { signal });
}

// ---- Platform Admin → Organizations (Phase 3.6c) ----
// All six endpoints are gated server-side by require_platform_super_admin.
// The client never sends status, id, role, membership or any other
// privileged field — the backend's extra="forbid" schemas reject them.

export type OrganizationKind = "buyer" | "supplier";
export type OrganizationStatus = "active" | "suspended";

export interface OrganizationSummary {
  id: string;
  display_id?: string | null;
  name: string;
  kind: string;
  status: string;
  created_at: string;
}

export interface OrganizationListResponse {
  items: OrganizationSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface OrganizationListParams {
  q?: string;
  kind?: OrganizationKind;
  status?: OrganizationStatus;
  page?: number;
  page_size?: number;
}

export function listOrganizations(
  params: OrganizationListParams = {},
  signal?: AbortSignal,
): Promise<OrganizationListResponse> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.kind) qs.set("kind", params.kind);
  if (params.status) qs.set("status", params.status);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  const suffix = qs.toString() ? `?${qs}` : "";
  return apiGet<OrganizationListResponse>(
    `/admin/organizations${suffix}`, { signal },
  );
}

export function getOrganization(
  organizationId: string, signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiGet<OrganizationSummary>(
    `/admin/organizations/${organizationId}`, { signal },
  );
}

export interface OrganizationCreate {
  name: string;
  kind: OrganizationKind;
}

export function createOrganization(
  payload: OrganizationCreate, signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiRequest<OrganizationSummary>("/admin/organizations", {
    method: "POST", json: payload, signal,
  });
}

export function updateOrganization(
  organizationId: string, name: string, signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiRequest<OrganizationSummary>(
    `/admin/organizations/${organizationId}`,
    { method: "PATCH", json: { name }, signal },
  );
}

export function suspendOrganization(
  organizationId: string, signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiRequest<OrganizationSummary>(
    `/admin/organizations/${organizationId}/suspend`,
    { method: "PATCH", signal },
  );
}

export function activateOrganization(
  organizationId: string, signal?: AbortSignal,
): Promise<OrganizationSummary> {
  return apiRequest<OrganizationSummary>(
    `/admin/organizations/${organizationId}/activate`,
    { method: "PATCH", signal },
  );
}

// ---- Platform Admin → Users (Phase 3.6d) ----
// GET /admin/users is Platform Super Admin only, gated server-side.
// Mirrors backend schemas: UserSummary / MembershipSummary / UserListResponse.

export type UserStatus = "active" | "suspended" | "pending_verification";

export type MembershipRole =
  | "platform_super_admin"
  | "support_coordination_admin"
  | "buyer_owner_admin"
  | "procurement_officer"
  | "buyer_approver"
  | "supplier_owner_admin"
  | "supplier_quotation_user";

export interface MembershipSummary {
  organization_id: string;
  organization_name: string;
  organization_kind: string;
  role: string;
}

export interface UserSummary {
  id: string;
  display_id?: string | null;
  email: string;
  status: string;
  created_at: string;
  memberships: MembershipSummary[];
}

export interface UserListResponse {
  items: UserSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface UserListParams {
  q?: string;
  organization_id?: string;
  status?: UserStatus;
  role?: MembershipRole;
  page?: number;
  page_size?: number;
}

export function listUsers(
  params: UserListParams = {},
  signal?: AbortSignal,
): Promise<UserListResponse> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.organization_id) qs.set("organization_id", params.organization_id);
  if (params.status) qs.set("status", params.status);
  if (params.role) qs.set("role", params.role);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  const suffix = qs.toString() ? `?${qs}` : "";
  return apiGet<UserListResponse>(`/admin/users${suffix}`, { signal });
}

// Step 10 mutation helpers. `initial_membership` is deliberately NOT exposed
// here — the dialog UI for it lands in Step 11, so the Step 10 create form
// is email + password only.

export interface UserCreateRequest {
  email: string;
  password: string;
}

export function createUser(
  payload: UserCreateRequest,
  signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>("/admin/users", {
    method: "POST", json: payload, signal,
  });
}

export function updateUser(
  userId: string, email: string, signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>(
    `/admin/users/${userId}`,
    { method: "PATCH", json: { email }, signal },
  );
}

export function suspendUser(
  userId: string, signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>(
    `/admin/users/${userId}/suspend`,
    { method: "PATCH", signal },
  );
}

export function activateUser(
  userId: string, signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>(
    `/admin/users/${userId}/activate`,
    { method: "PATCH", signal },
  );
}

// Role → expected organization kind. Mirrors the backend's authoritative
// _ROLE_KIND matrix in admin.py: used to pre-filter the org dropdown in the
// add-membership UI, NEVER as a replacement for backend validation.
export const ROLE_ORG_KIND: Record<MembershipRole, "platform" | "buyer" | "supplier"> = {
  platform_super_admin: "platform",
  support_coordination_admin: "platform",
  buyer_owner_admin: "buyer",
  procurement_officer: "buyer",
  buyer_approver: "buyer",
  supplier_owner_admin: "supplier",
  supplier_quotation_user: "supplier",
};

export interface MembershipCreateRequest {
  organization_id: string;
  role: MembershipRole;
}

export function addMembership(
  userId: string,
  payload: MembershipCreateRequest,
  signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>(
    `/admin/users/${userId}/memberships`,
    { method: "POST", json: payload, signal },
  );
}

export function removeMembership(
  userId: string, organizationId: string, signal?: AbortSignal,
): Promise<UserSummary> {
  return apiRequest<UserSummary>(
    `/admin/users/${userId}/memberships/${organizationId}`,
    { method: "DELETE", signal },
  );
}

// 204 on success; nothing to return.
export function resetUserPassword(
  userId: string, password: string, signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(
    `/admin/users/${userId}/password-reset`,
    { method: "POST", json: { password }, signal },
  );
}

// loginOrg: V2 DB-backed login. Body shape matches the backend's
// LoginOrgRequest (extra="forbid" rejects anything else). The server
// derives the role from DB membership — the client MUST NOT send a
// role, organization-kind, or any other privileged claim.
//
// organizationId is optional (Phase 3.6h): omit on the first attempt
// and the backend will either (a) sign the user in to their sole
// active membership, or (b) return {select: true, memberships: [...]}.
export interface MembershipOption {
  organization_id: string;
  organization_name: string;
  organization_kind: string;
  role: string;
}

export interface LoginOrgResult {
  csrf_token?: string | null;
  select?: boolean;
  memberships?: MembershipOption[];
}

export async function loginOrg(
  email: string,
  password: string,
  organizationId?: string,
  roleGroup?: "super_admin" | "admin" | "buyer" | "supplier",
): Promise<LoginOrgResult> {
  const body: Record<string, string> = { email, password };
  if (organizationId) body.organization_id = organizationId;
  // The role chosen on /login. The backend signs in only if a DB membership
  // matches it (else 403 role_not_authorized); it is never proof of a role.
  if (roleGroup) body.role_group = roleGroup;
  const resp = await apiRequest<LoginOrgResult>("/auth/login/org", {
    method: "POST",
    json: body,
  });
  if (resp?.csrf_token) csrfToken = resp.csrf_token;
  return resp ?? {};
}

// -- Public self-registration (Phase 3.6h) -----------------------------
export interface RegistrationSubmitInput {
  kind: "buyer" | "supplier";
  organization_name: string;
  full_name: string;
  email: string;
  password: string;
}

export async function submitRegistration(
  input: RegistrationSubmitInput,
  signal?: AbortSignal,
): Promise<{ status: string; message: string }> {
  return apiRequest<{ status: string; message: string }>("/register", {
    method: "POST",
    json: input,
    signal,
  });
}

export interface InvitationPreview {
  organization_id: string;
  organization_name: string;
  organization_kind: string;
  email: string;
  role: string;
  expires_at: string;
}

export function getInvitationPreview(
  token: string, signal?: AbortSignal,
): Promise<InvitationPreview> {
  return apiGet<InvitationPreview>(
    `/register/invitations/${encodeURIComponent(token)}`,
    { signal },
  );
}

export function acceptInvitation(
  token: string, full_name: string, password: string, signal?: AbortSignal,
): Promise<{ status: string; organization_id: string; user_id: string }> {
  return apiRequest(
    `/register/invitations/${encodeURIComponent(token)}/accept`,
    { method: "POST", json: { full_name, password }, signal },
  );
}

// -- Admin registrations + invitations ---------------------------------
export interface AdminRegistration {
  id: string;
  kind: string;
  organization_name: string;
  applicant_full_name: string;
  applicant_email: string;
  status: string;
  rejection_reason: string | null;
  submitted_at: string;
  reviewed_at: string | null;
  approved_organization_id: string | null;
  approved_user_id: string | null;
}

export interface AdminRegistrationList {
  items: AdminRegistration[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export function listRegistrations(
  params: { status?: string; kind?: string; q?: string; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<AdminRegistrationList> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.kind) qs.set("kind", params.kind);
  if (params.q) qs.set("q", params.q);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return apiGet<AdminRegistrationList>(`/admin/registrations${suffix}`, { signal });
}

export function approveRegistration(
  id: string, signal?: AbortSignal,
): Promise<AdminRegistration> {
  return apiRequest<AdminRegistration>(
    `/admin/registrations/${id}/approve`, { method: "POST", signal },
  );
}

export function rejectRegistration(
  id: string, reason: string, signal?: AbortSignal,
): Promise<AdminRegistration> {
  return apiRequest<AdminRegistration>(
    `/admin/registrations/${id}/reject`,
    { method: "POST", json: { reason }, signal },
  );
}

export interface CreateInvitationInput {
  organization_id: string;
  email: string;
  role: string;
}

export interface CreateInvitationResult {
  invitation_id: string;
  token: string;
  expires_at: string;
  organization_id: string;
  email: string;
  role: string;
}

export function createInvitation(
  input: CreateInvitationInput, signal?: AbortSignal,
): Promise<CreateInvitationResult> {
  return apiRequest<CreateInvitationResult>(
    "/admin/invitations", { method: "POST", json: input, signal },
  );
}

export async function logout(): Promise<void> {
  try {
    await apiRequest<void>("/auth/logout", { method: "POST" });
  } finally {
    csrfToken = null;
  }
}

export async function whoami(signal?: AbortSignal): Promise<WhoAmI> {
  const resp = await apiGet<WhoAmI>("/auth/me", { signal });
  if (resp?.csrf_token) csrfToken = resp.csrf_token;
  return resp;
}

// ---- Document ----

export type DocumentType = "boq" | "rfq" | "quotation" | "datasheet";

export interface Document {
  id: string;
  project_id: string;
  type: string;
  filename: string;
  storage_ref: string;
  parse_status: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentUploadInput {
  project_id: string;
  type: DocumentType;
  file: File;
}

export function uploadDocument(
  input: DocumentUploadInput,
  signal?: AbortSignal,
): Promise<Document> {
  const form = new FormData();
  form.append("project_id", input.project_id);
  form.append("type", input.type);
  form.append("file", input.file);
  return apiRequest<Document>("/documents", {
    method: "POST",
    body: form,
    signal,
  });
}

/** Reviewer-explicit supplier linking for a quotation / RFQ document.
 * Calls POST /documents/{id}/supplier. The backend validates document
 * type, supplier existence and that parse-items has run. Never creates
 * a supplier row. */
export interface LinkSupplierResult {
  document_id: string;
  supplier_id: string;
  supplier_name: string;
  quote_items_updated: number;
}

export function linkDocumentSupplier(
  documentId: string,
  supplierId: string,
  signal?: AbortSignal,
): Promise<LinkSupplierResult> {
  return apiRequest<LinkSupplierResult>(
    `/documents/${documentId}/supplier`,
    { method: "POST", json: { supplier_id: supplierId }, signal },
  );
}

// ---- Attribute seeding ----
// Populates BoqItem.attributes + QuoteItem.attributes for a project so
// SpecCheck can evaluate them. Seeding ENABLES evaluation; it does NOT
// establish compliance — the subsequent SpecCheck run decides.

export interface AttributeSeedResult {
  boq_updated: number;
  quote_updated: number;
  warnings: string[];
}

export function seedProjectAttributes(
  projectId: string,
  boqAttributes: File,
  datasheets: File,
  signal?: AbortSignal,
): Promise<AttributeSeedResult> {
  const form = new FormData();
  form.append("boq_attributes", boqAttributes);
  form.append("datasheets", datasheets);
  return apiRequest<AttributeSeedResult>(
    `/projects/${projectId}/attributes/seed`,
    { method: "POST", body: form, signal },
  );
}

/** Per-project document listing. ``storage_ref`` is intentionally not returned. */
export interface DocumentSummary {
  id: string;
  display_id?: string | null;
  project_id: string;
  type: string;
  filename: string;
  parse_status: string;
  created_at: string;
  updated_at: string;
}

export function listProjectDocuments(
  projectId: string,
  signal?: AbortSignal,
): Promise<DocumentSummary[]> {
  return apiGet<DocumentSummary[]>(`/projects/${projectId}/documents`, { signal });
}

export interface DocumentExtractResult {
  id: string;
  parse_status: string;
  page_count: number | null;
  chars_extracted: number | null;
  extraction_error: string | null;
}

export function extractDocument(
  documentId: string,
  signal?: AbortSignal,
): Promise<DocumentExtractResult> {
  return apiRequest<DocumentExtractResult>(`/documents/${documentId}/extract`, {
    method: "POST",
    signal,
  });
}

export interface ParseItemsResult {
  document_id: string;
  document_type: string;
  items_count: number;
  doc_warnings: string[];
  quotation_ref?: string | null;
  currency?: string | null;
}

export function parseDocumentItems(
  documentId: string,
  signal?: AbortSignal,
): Promise<ParseItemsResult> {
  return apiRequest<ParseItemsResult>(`/documents/${documentId}/parse-items`, {
    method: "POST",
    signal,
  });
}

/** DELETE /documents/{id} — removes the row and the on-disk file. Cascades to
 * boq_item / quote_item / item_match / compliance_check / anomaly_flag. */
export function deleteDocument(
  documentId: string,
  signal?: AbortSignal,
): Promise<void> {
  return apiRequest<void>(`/documents/${documentId}`, {
    method: "DELETE",
    signal,
  });
}

/** Absolute URL for the project-scoped PDF content endpoint. The viewer
 * fetches this and converts to a blob URL before pointing the iframe at it,
 * so the `#page=N` fragment is appended to the blob URL, not here. */
export function documentContentUrl(
  projectId: string,
  documentId: string,
): string {
  const base = getApiBaseUrl().replace(/\/+$/, "");
  return `${base}/projects/${projectId}/documents/${documentId}/content`;
}

/** Absolute URL for downloading a project document's original bytes as an
 * attachment (any file type — CSV / XLSX / DOCX / PDF). Unlike the content
 * URL (PDF-only inline preview), this is served with Content-Disposition:
 * attachment, so a plain anchor triggers a download. */
export function documentDownloadUrl(
  projectId: string,
  documentId: string,
): string {
  const base = getApiBaseUrl().replace(/\/+$/, "");
  return `${base}/projects/${projectId}/documents/${documentId}/download`;
}

// ---- BidLevel ----

export const BIDLEVEL_DISCLAIMER =
  "BidLevel is a commercial comparison only. It does not imply technical compliance or supplier eligibility. Uncomparable cells (unit or quantity mismatch, mixed currency, unconfirmed match) are never ranked; unquoted cells are left blank, not zero.";

export interface BidLevelCell {
  quote_item_id: string;
  item_match_id: string;
  match_status: string;
  unit_price: string | null;
  currency: string | null;
  quoted_quantity: string | null;
  quoted_unit: string | null;
  line_quoted_subtotal: string | null;
  line_landed_total: string | null;
  cost_basis: "landed" | "quoted" | "uncomputable";
  missing_landed_fields: string[];
  uncomparable_reasons: string[];
  unit_mismatch: boolean;
  quantity_mismatch: boolean;
  lead_time_weeks: number | null;
  warranty_months: number | null;
  exclusions: string | null;
  source_ref: Record<string, unknown> | null;
}

export interface BidLevelSupplierColumn {
  supplier_id: string;
  supplier_name: string;
  eligibility: "eligible" | "ineligible" | "pending";
  cost_basis_summary: "landed" | "quoted" | "mixed" | "uncomputable";
}

export interface BidLevelLineRow {
  boq_item_id: string;
  line_no: number;
  item_code: string | null;
  description: string | null;
  required_quantity: string | null;
  required_unit: string | null;
  cells: (BidLevelCell | null)[];
  warnings: string[];
}

export interface BidLevelResponse {
  project_id: string;
  suppliers: BidLevelSupplierColumn[];
  lines: BidLevelLineRow[];
  warnings: string[];
  disclaimer: string;
}

export function getBidLevel(
  projectId: string,
  signal?: AbortSignal,
): Promise<BidLevelResponse> {
  return apiGet<BidLevelResponse>(`/projects/${projectId}/bidlevel`, { signal });
}

// ---- Items (BOQ + Quotation) ----

export interface BoqItemRead {
  id: string;
  project_id: string;
  source_document_id: string;
  line_no: number;
  item_code: string | null;
  description: string | null;
  specification: string | null;
  quantity: string | null;
  unit: string | null;
  source_ref: Record<string, unknown> | null;
  warnings: string[] | null;
  created_at: string;
  updated_at: string;
}

export interface QuoteItemRead {
  id: string;
  project_id: string;
  source_document_id: string;
  supplier_id: string | null;
  supplier_name: string | null;
  line_no: number;
  quotation_ref: string | null;
  description: string | null;
  specification: string | null;
  quantity: string | null;
  unit: string | null;
  unit_price: string | null;
  currency: string | null;
  line_total: string | null;
  discount_pct: string | null;
  tax_pct: string | null;
  freight: string | null;
  lead_time_weeks: number | null;
  warranty_months: number | null;
  exclusions: string | null;
  source_ref: Record<string, unknown> | null;
  warnings: string[] | null;
  created_at: string;
  updated_at: string;
}

export function listBoqItems(
  projectId: string,
  signal?: AbortSignal,
): Promise<BoqItemRead[]> {
  return apiGet<BoqItemRead[]>(`/projects/${projectId}/boq-items`, { signal });
}

export function listQuoteItems(
  projectId: string,
  signal?: AbortSignal,
): Promise<QuoteItemRead[]> {
  return apiGet<QuoteItemRead[]>(`/projects/${projectId}/quote-items`, { signal });
}

// ---- Matching ----

export const SIMILARITY_DISCLAIMER =
  "Similarity measures text overlap only — it is NOT proof of technical compliance. SpecCheck and human review are required before any supplier decision.";

export interface ItemMatchRead {
  id: string;
  project_id: string;
  boq_item_id: string;
  quote_item_id: string;
  similarity_score: number;
  confidence_band: string;
  status: "suggested" | "confirmed" | "rejected" | string;
  quantity_mismatch: boolean;
  unit_mismatch: boolean;
  confirmed_by: string | null;
  confirmed_at: string | null;
  rejected_by: string | null;
  rejected_at: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  disclaimer: string;
}

export interface MatchListResult {
  project_id: string;
  matches: ItemMatchRead[];
  disclaimer: string;
}

export function listProjectMatches(
  projectId: string,
  signal?: AbortSignal,
): Promise<MatchListResult> {
  return apiGet<MatchListResult>(`/projects/${projectId}/matches`, { signal });
}

export interface SuggestMatchesResult {
  project_id: string;
  suggestions_created: number;
  suggestions_updated: number;
  confirmed_preserved: number;
  rejected_preserved: number;
  warnings: string[];
  disclaimer: string;
}

export function suggestMatches(
  projectId: string,
  topK = 3,
  signal?: AbortSignal,
): Promise<SuggestMatchesResult> {
  return apiRequest<SuggestMatchesResult>(`/projects/${projectId}/matches/suggest`, {
    method: "POST",
    json: { top_k: topK },
    signal,
  });
}

export interface ReviewMatchInput {
  reviewer: string;
  notes?: string | null;
  /** Required by the backend confirm endpoint when the match's unit_mismatch
   * is true. Sending it does NOT remove the mismatch flag or enable unit
   * conversion — it is an explicit reviewer attestation only. */
  acknowledge_unit_mismatch?: boolean;
}

export function confirmMatch(
  matchId: string,
  payload: ReviewMatchInput,
  signal?: AbortSignal,
): Promise<ItemMatchRead> {
  return apiRequest<ItemMatchRead>(`/matches/${matchId}/confirm`, {
    method: "POST",
    json: payload,
    signal,
  });
}

export function rejectMatch(
  matchId: string,
  payload: ReviewMatchInput,
  signal?: AbortSignal,
): Promise<ItemMatchRead> {
  return apiRequest<ItemMatchRead>(`/matches/${matchId}/reject`, {
    method: "POST",
    json: payload,
    signal,
  });
}

// ---- SpecCheck ----

export const SPECCHECK_DISCLAIMER =
  "SpecCheck compares quoted attribute values against the BOQ's stated requirements. Three outcomes only: compliant, non_compliant, unknown. Missing evidence is never silently 'compliant'. Mandatory failures are persisted so DecisionTrace can enforce hard eligibility gates.";

export interface SpecCheckResult {
  project_id: string;
  mode: string;
  rows_created: number;
  rows_updated: number;
  rows_preserved_reviewed: number;
  counts_by_result: Record<string, number>;
  warnings: string[];
  disclaimer: string;
}

export function runSpecCheck(
  projectId: string,
  mode: "confirmed" | "all" = "confirmed",
  signal?: AbortSignal,
): Promise<SpecCheckResult> {
  return apiRequest<SpecCheckResult>(`/projects/${projectId}/speccheck/run`, {
    method: "POST",
    json: { mode },
    signal,
  });
}

export type ComplianceResult = "compliant" | "non_compliant" | "unknown";

export interface ComplianceCheckRead {
  id: string;
  project_id: string;
  boq_item_id: string;
  quote_item_id: string;
  item_match_id: string;
  attribute: string;
  required_value: string;
  quoted_value: string | null;
  result: ComplianceResult | string;
  override_result: ComplianceResult | null;
  override_reason: string | null;
  effective_result: ComplianceResult | string;
  reason: string;
  mandatory: boolean;
  provisional: boolean;
  rule_applied: string | null;
  required_source_ref: Record<string, unknown> | null;
  quoted_source_ref: Record<string, unknown> | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ComplianceCheckListResult {
  project_id: string;
  checks: ComplianceCheckRead[];
  disclaimer: string;
}

export function listComplianceChecks(
  projectId: string,
  signal?: AbortSignal,
): Promise<ComplianceCheckListResult> {
  return apiGet<ComplianceCheckListResult>(
    `/projects/${projectId}/compliance-checks`,
    { signal },
  );
}

export interface ComplianceOverrideCreate {
  override_result: ComplianceResult | null;
  reviewer: string;
  override_reason?: string | null;
  // Omit entirely to preserve existing notes; null to clear; string to set.
  notes?: string | null;
}

export interface ComplianceOverrideResponse {
  id: string;
  project_id: string;
  attribute: string;
  result: string;
  override_result: string | null;
  effective_result: string;
  override_reason: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  notes: string | null;
  identity_verified: boolean;
  identity_warning: string;
}

export function overrideComplianceCheck(
  checkId: string,
  payload: ComplianceOverrideCreate,
  signal?: AbortSignal,
): Promise<ComplianceOverrideResponse> {
  return apiRequest<ComplianceOverrideResponse>(
    `/compliance-checks/${checkId}/override`,
    { method: "POST", json: payload, signal },
  );
}

// ---- RiskGraph ----

export const RISKGRAPH_DISCLAIMER =
  "RiskGraph aggregates evidence from SpecCheck, anomaly scanning, matching and parse warnings. Every entry carries source refs so a reviewer can trace the finding back to the originating document. Provisional entries (derived from suggested-only matches) never fire the eligibility gate.";

export type EligibilityStatus = "eligible" | "ineligible" | "pending";

export interface EligibilityInfo {
  status: EligibilityStatus | string;
  gate_reasons: Record<string, unknown>[];
  pending_reasons: Record<string, unknown>[];
}

export interface SupplierRisks {
  supplier_id: string;
  supplier_name: string;
  eligibility: EligibilityInfo;
  risks: Record<string, Record<string, unknown>[]>;
}

export interface RiskGraphResponse {
  project_id: string;
  suppliers: SupplierRisks[];
  project_warnings: string[];
  disclaimer: string;
}

export function getRiskGraph(
  projectId: string,
  signal?: AbortSignal,
): Promise<RiskGraphResponse> {
  return apiGet<RiskGraphResponse>(`/projects/${projectId}/riskgraph`, { signal });
}

// ---- DecisionTrace scores ----

export const DECISION_TRACE_DISCLAIMER =
  "DecisionTrace is a decision-support rank, not an automatic award. Ineligible or pending suppliers are never scoreable. Missing components yield an uncomputable weighted score — the system never silently substitutes zeros.";

export interface ScoreComponent {
  value: string | null;
  uncomputable_reason: string | null;
  uncomputable_detail: Record<string, unknown> | null;
}

export interface SupplierScore {
  supplier_id: string;
  supplier_name: string;
  eligibility: EligibilityInfo;
  scoreable: boolean;
  cost: ScoreComponent;
  compliance: ScoreComponent;
  delivery: ScoreComponent;
  warranty: ScoreComponent;
  risk: ScoreComponent;
  weighted_score: string | null;
  incomputable_reasons: string[];
}

export type CostBasis = "landed_cost" | "partial_quoted_cost" | "uncomputable";

export interface ScoresResponse {
  project_id: string;
  cost_basis: CostBasis | string;
  cost_basis_detail: Record<string, unknown> | null;
  suppliers: SupplierScore[];
  weights: Record<string, string>;
  disclaimer: string;
}

export function getScores(
  projectId: string,
  signal?: AbortSignal,
): Promise<ScoresResponse> {
  return apiGet<ScoresResponse>(`/projects/${projectId}/decisions/scores`, { signal });
}

// ---- Review ----

export const REVIEW_IDENTITY_WARNING =
  "The 'reviewer' field in the request body is a client-supplied label and is ignored on write — the persisted reviewer is the signed-in account's username. identity_verified=True proves a valid signed session, not that a specific individual approved; accounts may be shared credentials.";

export type ReviewDecision = "approved" | "rejected" | "needs_more_info";

export interface ReviewRead {
  id: string;
  project_id: string;
  supplier_id: string;
  decision: ReviewDecision | string;
  reviewer: string;
  rationale: string;
  notes: string | null;
  identity_verified: boolean;
  eligibility_snapshot: Record<string, unknown>;
  score_snapshot: Record<string, unknown>;
  risks_snapshot: Record<string, unknown>;
  superseded_snapshots: Record<string, unknown>[];
  created_at: string;
  updated_at: string;
}

export interface ReviewListResponse {
  project_id: string;
  reviews: ReviewRead[];
  identity_warning: string;
}

export function listReviews(
  projectId: string,
  signal?: AbortSignal,
): Promise<ReviewListResponse> {
  return apiGet<ReviewListResponse>(`/projects/${projectId}/reviews`, { signal });
}

export interface ReviewCreateBody {
  decision: ReviewDecision;
  reviewer: string;
  rationale: string;
  notes?: string | null;
}

export interface ReviewCreateResponse {
  review: ReviewRead;
  supersedes_previous_decision: boolean;
  identity_warning: string;
}

export function submitReview(
  projectId: string,
  supplierId: string,
  payload: ReviewCreateBody,
  signal?: AbortSignal,
): Promise<ReviewCreateResponse> {
  return apiRequest<ReviewCreateResponse>(
    `/projects/${projectId}/suppliers/${supplierId}/review`,
    { method: "POST", json: payload, signal },
  );
}

// ---- Anomaly ----

export const ANOMALY_DISCLAIMER =
  "Anomaly flags are prompts for human review. They are NOT evidence of fraud or overpricing, and the system never auto-closes a flag.";

export type AnomalyStatus = "open" | "reviewed_ok" | "reviewed_issue";
export type AnomalyMethod = "mad" | "mad_zero" | "isolation_forest";

export interface AnomalyFlagRead {
  id: string;
  project_id: string;
  boq_item_id: string;
  quote_item_id: string;
  method: AnomalyMethod | string;
  score: string | null;
  reason: string;
  status: AnomalyStatus | string;
  provisional: boolean;
  peer_group_size: number;
  reviewed_by: string | null;
  reviewed_at: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
  // Economic context — may be null when not resolvable.
  unit_price: string | null;
  currency: string | null;
  peer_median_price: string | null;
  peer_price_count: number;
}

export interface AnomalyFlagListResult {
  project_id: string;
  flags: AnomalyFlagRead[];
  disclaimer: string;
}

export function listAnomalyFlags(
  projectId: string,
  signal?: AbortSignal,
): Promise<AnomalyFlagListResult> {
  return apiGet<AnomalyFlagListResult>(`/projects/${projectId}/anomaly-flags`, { signal });
}


// ---- Evaluation summary status -------------------------------------------

export type EvaluationRunStatus =
  | "queued" | "running" | "completed" | "failed" | "retrying";

export interface EvaluationCheckStatus {
  status: EvaluationRunStatus;
  finished_at: string | null;
  error_code: string | null;
}

export interface EvaluationStatusResult {
  speccheck: EvaluationCheckStatus | null;
  price_anomaly: EvaluationCheckStatus | null;
}

export function getProjectEvaluationStatus(
  projectId: string,
  signal?: AbortSignal,
): Promise<EvaluationStatusResult> {
  return apiGet<EvaluationStatusResult>(
    `/projects/${projectId}/evaluation-status`,
    { signal },
  );
}

export interface AnomalyScanResult {
  project_id: string;
  mode: string;
  flags_created: number;
  flags_updated: number;
  flags_preserved_reviewed: number;
  groups_scanned: number;
  warnings: string[];
  disclaimer: string;
}

export function runAnomalyScan(
  projectId: string,
  mode: "confirmed" | "all" = "confirmed",
  signal?: AbortSignal,
): Promise<AnomalyScanResult> {
  return apiRequest<AnomalyScanResult>(`/projects/${projectId}/anomalies/scan`, {
    method: "POST",
    json: { mode },
    signal,
  });
}

export interface AnomalyReviewInput {
  status: "reviewed_ok" | "reviewed_issue";
  reviewer: string;
  notes?: string | null;
}

export function reviewAnomalyFlag(
  flagId: string,
  payload: AnomalyReviewInput,
  signal?: AbortSignal,
): Promise<AnomalyFlagRead> {
  return apiRequest<AnomalyFlagRead>(`/anomalies/${flagId}/review`, {
    method: "POST",
    json: payload,
    signal,
  });
}

// ---------- Audit history (T31 Phase 3.6f) --------------------------------

export interface AuditEventRead {
  id: string;
  occurred_at: string;
  actor_user_id: string | null;
  actor_role: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  event_metadata: Record<string, unknown>;
  request_id: string | null;
}

export interface AuditListParams {
  limit?: number;
  offset?: number;
  entity_type?: string;
  entity_id?: string;
  action?: string;
}

export function listAuditEvents(
  params: AuditListParams = {},
  signal?: AbortSignal,
): Promise<AuditEventRead[]> {
  const qs = new URLSearchParams();
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  if (params.entity_type) qs.set("entity_type", params.entity_type);
  if (params.entity_id) qs.set("entity_id", params.entity_id);
  if (params.action) qs.set("action", params.action);
  const suffix = qs.toString();
  return apiRequest<AuditEventRead[]>(
    `/audit-events${suffix ? `?${suffix}` : ""}`,
    { method: "GET", signal },
  );
}

// ---- Platform Admin workspace (dashboards): overview, invitations, audit, settings ----
// Gating is server-side: overview + invitations for Super Admin and Admin;
// members, audit and settings are Super Admin only (403 for Admin).

function query(params: Record<string, string | number | undefined | null>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export interface PlatformActivityItem {
  occurred_at: string;
  action: string;
  entity_type: string;
  organization_name: string | null;
  actor_role: string | null;
}

export interface PlatformOverview {
  users_by_status: Record<string, number>;
  registrations_by_status: Record<string, number>;
  invitations_by_status: Record<string, number>;
  /** null for Admin — the platform-wide activity feed is Super Admin only. */
  recent_activity: PlatformActivityItem[] | null;
}

export function getPlatformOverview(signal?: AbortSignal): Promise<PlatformOverview> {
  return apiGet<PlatformOverview>("/admin/overview", { signal });
}

export type InvitationStatus = "pending" | "accepted" | "expired" | "revoked";

export interface InvitationRow {
  id: string;
  organization_id: string;
  organization_name: string | null;
  organization_kind: string | null;
  email: string;
  role: string;
  status: InvitationStatus;
  expires_at: string;
  used_at: string | null;
  created_at: string;
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export function listInvitations(
  params: { status?: InvitationStatus | ""; q?: string; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paged<InvitationRow>> {
  return apiGet<Paged<InvitationRow>>(`/admin/invitations${query(params)}`, { signal });
}

export function revokeInvitation(id: string): Promise<InvitationRow> {
  return apiRequest<InvitationRow>(`/admin/invitations/${encodeURIComponent(id)}/revoke`, { method: "POST" });
}

export interface OrganizationMember {
  user_id: string;
  email: string;
  user_status: string;
  role: string;
}

export function listOrganizationMembers(orgId: string, signal?: AbortSignal): Promise<OrganizationMember[]> {
  return apiGet<OrganizationMember[]>(`/admin/organizations/${encodeURIComponent(orgId)}/members`, { signal });
}

export interface PlatformAuditRow {
  id: string;
  occurred_at: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  organization_id: string;
  organization_name: string | null;
  actor_email: string | null;
  actor_role: string | null;
  metadata: Record<string, unknown>;
}

export function listPlatformAudit(
  params: { action?: string; entity_type?: string; organization_id?: string; since?: string; until?: string;
            page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<Paged<PlatformAuditRow>> {
  return apiGet<Paged<PlatformAuditRow>>(`/admin/audit-events${query(params)}`, { signal });
}

export interface PlatformSettings {
  app_env: string;
  session_ttl_seconds: number;
  mcp_http_enabled: boolean;
  mcp_tokens_configured: boolean;
  mcp_token_ttl_seconds: number;
  mcp_required_scopes: string[];
  allowed_origins: string[];
}

export function getPlatformSettings(signal?: AbortSignal): Promise<PlatformSettings> {
  return apiGet<PlatformSettings>("/admin/settings", { signal });
}

export interface SystemHealth {
  database: { ok: boolean };
  ocr: { available: boolean; reason: string; engine: string };
  worker: { last_async_start: string | null; active_runs: number | null; note: string };
  specialists: { name: string; task: string; version: string; local: boolean; model_kind: string;
                 mcp_tool: string | null; writes: boolean }[];
  llm: { used: boolean; note: string };
}

export function getSystemHealth(signal?: AbortSignal): Promise<SystemHealth> {
  return apiGet<SystemHealth>("/platform-ops/system-health", { signal });
}

// ---- T26 evidence location: re-checks a quoted text against the stored extraction ----
export interface EvidenceLocation {
  document_id: string;
  filename: string;
  verification: "located" | "not_located" | "unreadable" | "reference_only" | "external_unverified";
  page_no: number | null;
  excerpt: string | null;
  note: string | null;
}

export function locateEvidence(
  documentId: string, text: string, pageNo?: number | null, signal?: AbortSignal,
): Promise<EvidenceLocation> {
  const qs = new URLSearchParams({ text: text.slice(0, 500) });
  if (pageNo) qs.set("page_no", String(pageNo));
  return apiGet<EvidenceLocation>(`/documents/${encodeURIComponent(documentId)}/locate?${qs}`, { signal });
}

// ---- T20–T25 specialists (buyer, read-only preview; nothing is written) ----
export interface SpecialistInfo {
  name: string;
  task: string;
  version: string;
  description: string;
  method: string;
  model_kind: string;
  local: boolean;
  requires_project: boolean;
  writes: boolean;
  mcp_tool: string | null;
  disclaimer: string;
}

export interface SpecialistEnvelope {
  specialist: string;
  specialist_version: string;
  status: "ok" | "partial" | "failed";
  confidence: string | number | null;
  confidence_note: string | null;
  evidence: { kind: string; label: string | null; source_ref: Record<string, unknown> | null }[];
  warnings: string[];
  unknowns: { field_name: string; reason: string }[];
  human_escalation_required: boolean;
  error: { code: string; message: string } | null;
  disclaimer: string;
  payload: (Record<string, unknown> & {
    assumptions?: string[]; limitations?: string[]; human_review_reasons?: string[];
  }) | null;
}

export function listSpecialists(signal?: AbortSignal): Promise<SpecialistInfo[]> {
  return apiGet<SpecialistInfo[]>("/specialists", { signal });
}

export function previewSpecialist(
  projectId: string, agent: string, params: Record<string, unknown> = {},
): Promise<SpecialistEnvelope> {
  return apiRequest<SpecialistEnvelope>(
    `/projects/${encodeURIComponent(projectId)}/specialists/${encodeURIComponent(agent)}/preview`,
    { method: "POST", json: { params } },
  );
}

// ---- Supplier workspace (own organisation only; server scopes every query) ----
export interface SupplierOpportunity {
  access_id: string;
  project_id: string;
  project_name: string;
  buyer_name: string;
  status: string;
  message: string | null;
  response_due_at: string | null;
  share_compliance_feedback: boolean;
  invited_at: string | null;
  submitted_at: string | null;
}

export function listSupplierOpportunities(signal?: AbortSignal): Promise<SupplierOpportunity[]> {
  return apiGet<SupplierOpportunity[]>("/supplier/opportunities", { signal });
}

export function respondSupplierOpportunity(accessId: string, accept: boolean): Promise<SupplierOpportunity> {
  return apiRequest<SupplierOpportunity>(`/supplier/opportunities/${encodeURIComponent(accessId)}/respond`,
    { method: "POST", json: { accept } });
}

export interface SupplierBoqLine {
  id: string;
  line_no: number;
  item_code: string | null;
  description: string | null;
  specification: string | null;
  quantity: string | null;
  unit: string | null;
  requirements: Record<string, unknown>;
  mandatory: string[];
}

export interface SupplierSubmission { id: string; filename: string; parse_status: string; created_at: string }

export interface SupplierMessage {
  id: string;
  kind: string;
  direction: "supplier_to_buyer" | "buyer_to_supplier";
  subject: string;
  body: string;
  boq_item_id: string | null;
  response: string | null;
  responded_at: string | null;
  created_at: string;
}

export interface DeliveryCommitmentInput {
  boq_item_id: string;
  committed_delivery_date: string;
  lead_time_weeks?: number | null;
  notes?: string | null;
}
export interface DeliveryCommitment extends DeliveryCommitmentInput { id: string }

export interface SupplierFeedback {
  boq_line_no: number | null;
  quote_line_no: number;
  attribute: string;
  required_value: string;
  quoted_value: string | null;
  result: string;
  reason: string;
  mandatory: boolean;
}

export type CredentialCategory = "license" | "certification" | "insurance" | "financial" | "legal" | "safety" | "other";
export interface SupplierCredentialInput {
  category: CredentialCategory;
  title: string;
  issuer?: string | null;
  reference_no?: string | null;
  valid_from?: string | null;
  valid_until?: string | null;
  source_url?: string | null;
  notes?: string | null;
}
export interface SupplierCredential extends SupplierCredentialInput { id: string }

const opp = (id: string) => `/supplier/opportunities/${encodeURIComponent(id)}`;

export const supplierPortal = {
  boq: (id: string, signal?: AbortSignal) => apiGet<SupplierBoqLine[]>(`${opp(id)}/boq`, { signal }),
  submissions: (id: string, signal?: AbortSignal) => apiGet<SupplierSubmission[]>(`${opp(id)}/submissions`, { signal }),
  submit: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiRequest<SupplierSubmission>(`${opp(id)}/submissions`, { method: "POST", body: form });
  },
  messages: (id: string, signal?: AbortSignal) => apiGet<SupplierMessage[]>(`${opp(id)}/messages`, { signal }),
  ask: (id: string, input: { subject: string; body: string; boq_item_id?: string | null }) =>
    apiRequest<SupplierMessage>(`${opp(id)}/clarifications`, { method: "POST", json: input }),
  reply: (messageId: string, response: string) =>
    apiRequest<SupplierMessage>(`/supplier/messages/${encodeURIComponent(messageId)}/respond`,
      { method: "POST", json: { response } }),
  commitments: (id: string, signal?: AbortSignal) => apiGet<DeliveryCommitment[]>(`${opp(id)}/commitments`, { signal }),
  commit: (id: string, input: DeliveryCommitmentInput) =>
    apiRequest<DeliveryCommitment>(`${opp(id)}/commitments`, { method: "PUT", json: input }),
  feedback: (id: string, signal?: AbortSignal) => apiGet<SupplierFeedback[]>(`${opp(id)}/compliance-feedback`, { signal }),
  credentials: (signal?: AbortSignal) => apiGet<SupplierCredential[]>("/supplier/credentials", { signal }),
  addCredential: (input: SupplierCredentialInput) =>
    apiRequest<SupplierCredential>("/supplier/credentials", { method: "POST", json: input }),
  renameOrganization: (name: string) =>
    apiRequest<SupplierProfile>("/supplier/profile", { method: "PATCH", json: { name } }),
};

export interface DashboardSummary { documents: number; open_flags: number }

export function getDashboardSummary(signal?: AbortSignal): Promise<DashboardSummary> {
  return apiGet<DashboardSummary>("/dashboard/summary", { signal });
}

// ---- Super Admin: projects across all Buyer organisations (read-only; 403 for Admin) ----
export type ProjectStatusValue = "draft" | "in_review" | "approved" | "archived";

export interface AdminProjectRow {
  id: string;
  name: string;
  status: string;
  organization_id: string;
  organization_name: string;
  owner_email: string | null;
  created_at: string;
  updated_at: string;
  boq_items: number;
  documents: number;
}

export interface AdminProjectList extends Paged<AdminProjectRow> {
  by_status: Record<string, number>;
}

export function listAdminProjects(
  params: { q?: string; organization_id?: string; status?: ProjectStatusValue | ""; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<AdminProjectList> {
  return apiGet<AdminProjectList>(`/admin/projects${query(params)}`, { signal });
}

export interface AdminProjectDetail {
  id: string;
  name: string;
  description: string | null;
  status: string;
  organization_id: string;
  organization_name: string;
  owner_email: string | null;
  created_at: string;
  updated_at: string;
  counts: Record<string, number>;
  boq: { line_no: number; item_code: string | null; description: string | null; quantity: string | null; unit: string | null }[];
  boq_truncated: boolean;
  documents: { id: string; filename: string; type: string; parse_status: string; uploader_organization_name: string | null; created_at: string }[];
  quotations: { supplier_name: string | null; lines: number; documents: string[] }[];
  compliance_by_result: Record<string, number>;
  compliance_overrides: { attribute: string; result: string; override_result: string | null; override_reason: string | null;
                          reviewed_by: string | null; reviewed_at: string | null }[];
  anomaly_by_status: Record<string, number>;
  anomaly_flags: { method: string; score: number | null; status: string; reason: string | null }[];
  reviews: { supplier_name: string | null; decision: string; reviewer: string | null; notes: string | null; created_at: string }[];
  audit: { occurred_at: string; action: string; entity_type: string; actor_email: string | null; actor_role: string | null }[];
  specialist_runs: { available: boolean; reason?: string;
                     runs?: { agent: string; status: string; confidence: number | null; human_review_required: boolean; finished_at: string | null }[] };
}

export function getAdminProject(id: string, signal?: AbortSignal): Promise<AdminProjectDetail> {
  return apiGet<AdminProjectDetail>(`/admin/projects/${encodeURIComponent(id)}`, { signal });
}

// ---- Buyer ↔ supplier collaboration + schedule inputs (tables from migration 0013; 503 until applied) ----
export interface SupplierAccess {
  id: string;
  project_id: string;
  supplier_organization_id: string;
  supplier_id: string | null;
  status: string;
  message: string | null;
  response_due_at: string | null;
  share_compliance_feedback: boolean;
  responded_at: string | null;
  submitted_at: string | null;
  supplier_name: string | null;
}
export interface ProjectSupplierMessage extends SupplierMessage { access_id: string; project_id: string }
export interface ProjectCommitment {
  id: string; access_id: string; boq_item_id: string; committed_delivery_date: string;
  lead_time_weeks: number | null; notes: string | null; updated_at: string | null;
}
export interface Milestone { id: string; name: string; due_date: string; notes: string | null; boq_item_ids: string[] }
export interface DeliveryRecordInput {
  supplier_id?: string | null; project_id?: string | null; boq_item_id?: string | null; category?: string | null;
  description?: string | null; quantity?: string | null; ordered_on: string; promised_on?: string | null;
  delivered_on?: string | null; notes?: string | null;
}
export interface DeliveryRecord extends DeliveryRecordInput { id: string; source: string }

const proj = (id: string) => `/projects/${encodeURIComponent(id)}`;

export const buyerCollab = {
  supplierOrgs: (signal?: AbortSignal) => apiGet<{ id: string; name: string }[]>("/supplier-organizations", { signal }),
  access: (projectId: string, signal?: AbortSignal) => apiGet<SupplierAccess[]>(`${proj(projectId)}/supplier-access`, { signal }),
  invite: (projectId: string, input: { supplier_organization_id: string; message?: string | null;
    response_due_at?: string | null; share_compliance_feedback?: boolean }) =>
    apiRequest<SupplierAccess>(`${proj(projectId)}/supplier-access`, { method: "POST", json: input }),
  patchAccess: (accessId: string, input: { share_compliance_feedback?: boolean }) =>
    apiRequest<SupplierAccess>(`/supplier-access/${encodeURIComponent(accessId)}`, { method: "PATCH", json: input }),
  messages: (projectId: string, signal?: AbortSignal) =>
    apiGet<ProjectSupplierMessage[]>(`${proj(projectId)}/supplier-messages`, { signal }),
  requestAction: (accessId: string, input: { subject: string; body: string; boq_item_id?: string | null }) =>
    apiRequest<ProjectSupplierMessage>(`/supplier-access/${encodeURIComponent(accessId)}/delivery-actions`,
      { method: "POST", json: input }),
  respond: (messageId: string, response: string) =>
    apiRequest<ProjectSupplierMessage>(`/supplier-messages/${encodeURIComponent(messageId)}/respond`,
      { method: "POST", json: { response } }),
  commitments: (projectId: string, signal?: AbortSignal) =>
    apiGet<ProjectCommitment[]>(`${proj(projectId)}/delivery-commitments`, { signal }),
  milestones: (projectId: string, signal?: AbortSignal) => apiGet<Milestone[]>(`${proj(projectId)}/milestones`, { signal }),
  addMilestone: (projectId: string, input: { name: string; due_date: string; notes?: string | null; boq_item_ids: string[] }) =>
    apiRequest<Milestone>(`${proj(projectId)}/milestones`, { method: "POST", json: input }),
  deliveries: (signal?: AbortSignal) => apiGet<DeliveryRecord[]>("/delivery-records", { signal }),
  addDelivery: (input: DeliveryRecordInput) =>
    apiRequest<DeliveryRecord>("/delivery-records", { method: "POST", json: input }),
};

/** True when the API says the feature's tables (migration 0013) are not in the database yet. */
export function isPendingMigration(err: unknown): boolean {
  return err instanceof ApiError && err.status === 503;
}

export interface SupplierProfile {
  organization_id: string; name: string; status: string; created_at: string; your_role: string; member_count: number;
}
export function getSupplierProfile(signal?: AbortSignal): Promise<SupplierProfile> {
  return apiGet<SupplierProfile>("/supplier/profile", { signal });
}

// ---- §13 Procurement Report ----
// The report composes the authoritative payloads already defined above; it
// adds only a header, a ranking ordering over DecisionTrace scores, honest
// unresolved-item counts and a final summary. Nothing is recomputed client-side.

export interface ReportMeta {
  project_id: string;
  project_name: string;
  generated_at: string;
  source_version: string;
  disclaimer: string;
}

export interface ReportOverview {
  status: string;
  boq_item_count: number;
  supplier_count: number;
  document_count: number;
  match_count: number;
  compliance_check_count: number;
  open_anomaly_count: number;
  review_count: number;
}

export interface SectionAvailability {
  available: boolean;
  reason: string | null;
  detail: string | null;
}

export interface ReportRanking {
  supplier_id: string;
  supplier_name: string;
  eligibility_status: string;
  scoreable: boolean;
  weighted_score: string | null;
  rank: number | null;
  not_ranked_reason: string | null;
}

export interface ReportUnresolved {
  non_compliant_checks: number;
  unknown_checks: number;
  open_anomaly_flags: number;
  suppliers_pending_eligibility: number;
  suppliers_with_uncomputable_score: number;
  suppliers_without_human_review: number;
}

export interface ReportFinalSummary {
  cost_basis: string;
  suppliers_total: number;
  suppliers_eligible: number;
  suppliers_scoreable: number;
  suppliers_ranked: number;
  top_ranked_supplier_id: string | null;
  top_ranked_supplier_name: string | null;
  human_approvals_recorded: number;
  note: string;
}

export interface ProcurementReport {
  meta: ReportMeta;
  overview: ReportOverview;
  requirements: BoqItemRead[];
  suppliers: Supplier[];
  matches: MatchListResult;
  bidlevel: BidLevelResponse;
  compliance: ComplianceCheckListResult;
  schedule: SectionAvailability;
  risk: RiskGraphResponse;
  anomalies: AnomalyFlagListResult;
  scores: ScoresResponse;
  ranking: ReportRanking[];
  reviews: ReviewListResponse;
  unresolved: ReportUnresolved;
  final_summary: ReportFinalSummary;
}

export function getProjectReport(
  projectId: string,
  signal?: AbortSignal,
): Promise<ProcurementReport> {
  return apiGet<ProcurementReport>(`/projects/${projectId}/report`, { signal });
}

// ---- Buyer account & organization (account-level, tenant-scoped) ----
export interface AccountOrganization {
  display_id?: string | null;
  name: string;
  kind: string;
  status: string;
  created_at: string;
  member_count: number;
  can_edit: boolean;
}

export interface AccountProfile {
  display_id?: string | null;
  email: string;
  role: string;
  status: string;
  organization: AccountOrganization;
}

export function getAccountProfile(signal?: AbortSignal): Promise<AccountProfile> {
  return apiGet<AccountProfile>("/account/profile", { signal });
}

export function renameOrganization(
  name: string,
  signal?: AbortSignal,
): Promise<AccountOrganization> {
  return apiRequest<AccountOrganization>("/account/organization", {
    method: "PATCH",
    json: { name },
    signal,
  });
}

// ---- B04: automated BOQ validation (computed on read) ----
export interface BoqFinding {
  code: string;
  severity: "blocking" | "warning";
  message: string;
  field: string | null;
  detail?: unknown;
}

export interface BoqItemValidation {
  boq_item_id: string;
  line_no: number;
  item_code: string | null;
  description: string | null;
  status: "ok" | "review";
  confidence: "high" | "medium" | "low";
  auto_accept: boolean;
  has_source_evidence: boolean;
  source_page: number | null;
  source_line: number | null;
  findings: BoqFinding[];
}

export interface BoqValidation {
  project_id: string;
  total_items: number;
  auto_accepted: number;
  needs_review: number;
  items: BoqItemValidation[];
  project_findings: BoqFinding[];
  disclaimer: string;
}

export function getBoqValidation(
  projectId: string,
  signal?: AbortSignal,
): Promise<BoqValidation> {
  return apiGet<BoqValidation>(`/projects/${projectId}/boq-validation`, { signal });
}
