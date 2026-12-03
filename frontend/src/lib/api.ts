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

// loginOrg: V2 DB-backed login. Body shape matches the backend's
// LoginOrgRequest exactly (extra="forbid" rejects anything else). The
// server derives the role from DB membership — the client MUST NOT
// send a role, organization-kind, or any other privileged claim.
// Session cookie is handled by apiRequest's credentials:"include"; the
// CSRF token from the response body is stored only in module memory
// (never localStorage / sessionStorage).
export async function loginOrg(
  email: string,
  password: string,
  organizationId: string,
): Promise<void> {
  const resp = await apiRequest<LoginResponse>("/auth/login/org", {
    method: "POST",
    json: { email, password, organization_id: organizationId },
  });
  csrfToken = resp?.csrf_token ?? null;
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
