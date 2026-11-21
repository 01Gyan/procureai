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

export async function apiRequest<T = unknown>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { json, body, headers, ...rest } = options;
  const url = buildUrl(path);
  const init: RequestInit = {
    ...rest,
    headers: {
      Accept: "application/json",
      ...(json !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(headers ?? {}),
    },
    body: body ?? (json !== undefined ? JSON.stringify(json) : undefined),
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
  if (typeof detail === "string") return detail;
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
