/**
 * CompliCheck Frontend Complete Typed API Client (React + Vite + TypeScript)
 * Covers 100% of Backend REST APIs.
 * Real Base URL via VITE_API_BASE_URL (defaults to local backend http://127.0.0.1:8000).
 */

export const API_BASE_URL: string =
  ((import.meta as unknown as { env?: Record<string, string> })?.env?.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(
    /\/+$/,
    ""
  );

export type IndustryCategory = "NBFC" | "Lending Companies" | "BPO / BPM" | "Fintech";
export type UserRole = "org_user" | "reviewer" | "admin";
export type UploadMode = "STRUCTURED" | "GENERIC";
export type ComplianceStatus = "COMPLIANT" | "NON_COMPLIANT" | "INSUFFICIENT_EVIDENCE" | "NEEDS_REVIEW";

export interface AuthUser {
  user_id: string;
  email: string;
  full_name: string;
  role: UserRole;
  organization_id: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: AuthUser;
}

export interface Organization {
  org_id: string;
  name: string;
  slug: string;
  industry_category: IndustryCategory;
  subcategory?: string | null;
  legal_entity_name?: string | null;
  registration_number?: string | null;
  selected_domains: string[];
  status: string;
  created_at: string;
}

export interface DocumentStatusResponse {
  document_id: string;
  organization_id: string;
  upload_mode: UploadMode;
  processing_status: "UPLOADED" | "PROCESSING" | "COMPLETED" | "FAILED";
  processing_error?: string | null;
  section_count: number;
  classification_status: string;
  ai_suggested_category?: string | null;
  ai_suggested_domains: string[];
  ai_suggested_doc_type?: string | null;
  ai_confidence?: number | null;
  ai_uncertainty_flag: boolean;
  evaluation_status: "NOT_STARTED" | "RUNNING" | "COMPLETED" | "FAILED";
  evaluation_error?: string | null;
}

export interface HealthResponse {
  status: string;
  environment: string;
  service: string;
  version: string;
  orchestrator: string;
  database_backend: "sqlite" | "postgresql";
  database_connected: boolean;
  pgvector_enabled: boolean;
  processor_adapter: string;
  vector_db: string;
  ai_adapter: string;
  rules_dataset_present: boolean;
}

export interface ReadinessResponse {
  ready: boolean;
}

export interface DocumentParagraph {
  paragraph_id: string;
  page_number: number;
  section_index: number;
  heading_context?: string | null;
  text: string;
  char_count: number;
  word_count: number;
  is_ocr: boolean;
}

export interface EvaluationFinding {
  evaluation_id: string;
  document_id: string;
  paragraph_id: string;
  page_number: number;
  rule_id: string;
  compliance_status: ComplianceStatus;
  finding_kind?: "COMPLIANT" | "MISSING_DOCUMENT" | "MISSING_INFORMATION" | "NON_COMPLIANT" | "UNCERTAIN";
  missing_items?: string[];
  review_reasons?: string[];
  explanation: string;
  source_reference?: string | null;
  official_source_url?: string | null;
  retrieval_log_id?: string | null;
  evidence_quote?: string | null;
  quote_verified?: boolean;
  confidence: number;
  human_review_required: boolean;
  reviewed_by?: string | null;
  reviewed_at?: string | null;
  reviewer_notes?: string | null;
}

export interface EvaluationReport {
  document_id: string;
  organization_id: string;
  title: string;
  industry_category: string;
  applicability_confirmed?: boolean;
  evaluation_status: string;
  evaluation_error?: string | null;
  summary: Record<ComplianceStatus, number>;
  missing_document_count?: number;
  missing_information_count?: number;
  document_level_note?: string;
  total_findings: number;
  findings: EvaluationFinding[];
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, options: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (!isFormData && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }

  if (!res.ok) {
    const detail = (data as { detail?: string })?.detail || res.statusText || "Request failed";
    throw new ApiError(res.status, String(detail), data);
  }
  return data as T;
}

// ---------------------------------------------------------------------------
// 0. Healthcheck & Readiness
// ---------------------------------------------------------------------------
export function getHealth() {
  return request<HealthResponse>("/health", { method: "GET" });
}

export function getReadiness() {
  return request<ReadinessResponse>("/ready", { method: "GET" });
}

// ---------------------------------------------------------------------------
// 1. Authentication & Admin User Provisioning
// ---------------------------------------------------------------------------
export function registerUser(payload: {
  email: string;
  full_name: string;
  password: string;
}) {
  return request<TokenResponse>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify({ ...payload, role: "org_user" }),
  });
}

export function bootstrapFirstAdmin(payload: {
  email: string;
  full_name: string;
  password: string;
}) {
  return request<TokenResponse>("/api/v1/auth/bootstrap-admin", {
    method: "POST",
    body: JSON.stringify({ ...payload, role: "admin" }),
  });
}

export function adminProvisionUser(
  adminToken: string,
  payload: {
    email: string;
    full_name: string;
    password: string;
    role: UserRole;
    organization_id?: string | null;
  }
) {
  return request<TokenResponse>(
    "/api/v1/auth/users",
    { method: "POST", body: JSON.stringify(payload) },
    adminToken
  );
}

export function loginUser(payload: { email: string; password: string }) {
  return request<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getCurrentUser(token: string) {
  return request<AuthUser>("/api/v1/auth/me", { method: "GET" }, token);
}

// ---------------------------------------------------------------------------
// 2. Organizations
// ---------------------------------------------------------------------------
export function registerOrganization(
  token: string,
  payload: {
    name: string;
    industry_category: IndustryCategory;
    subcategory?: string;
    legal_entity_name?: string;
    registration_number?: string;
    selected_domains?: string[];
    slug?: string;
  }
) {
  return request<Organization>(
    "/api/v1/organizations",
    { method: "POST", body: JSON.stringify(payload) },
    token
  );
}

export function listOrganizations(token: string) {
  return request<Organization[]>("/api/v1/organizations", { method: "GET" }, token);
}

export function getOrganization(token: string, orgId: string) {
  return request<Organization>(`/api/v1/organizations/${encodeURIComponent(orgId)}`, { method: "GET" }, token);
}

export function updateOrganization(
  token: string,
  orgId: string,
  payload: {
    name?: string;
    industry_category?: IndustryCategory;
    subcategory?: string;
    legal_entity_name?: string;
    registration_number?: string;
    selected_domains?: string[];
    status?: "Active" | "Inactive" | "Pending";
  }
) {
  return request<Organization>(
    `/api/v1/organizations/${encodeURIComponent(orgId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
    token
  );
}

export function getOrganizationDashboard(token: string, orgId: string) {
  return request<Record<string, unknown>>(
    `/api/v1/organizations/${encodeURIComponent(orgId)}/dashboard`,
    { method: "GET" },
    token
  );
}

// ---------------------------------------------------------------------------
// 3 & 4. Industry Categories, Domains & Document Hierarchy
// ---------------------------------------------------------------------------
export function getIndustryCategories() {
  return request<Array<Record<string, unknown>>>("/api/v1/taxonomy/categories", { method: "GET" });
}

export function getDomainsByCategory(category?: string) {
  const qs = category ? `?category=${encodeURIComponent(category)}` : "";
  return request<Array<Record<string, unknown>>>(`/api/v1/taxonomy/domains${qs}`, { method: "GET" });
}

export function getDocumentHierarchy(params?: { category?: string; domain?: string; search?: string }) {
  const query = new URLSearchParams();
  if (params?.category) query.set("category", params.category);
  if (params?.domain) query.set("domain", params.domain);
  if (params?.search) query.set("search", params.search);
  const qs = query.toString() ? `?${query.toString()}` : "";
  return request<Record<string, unknown>>(`/api/v1/taxonomy/document-hierarchy${qs}`, { method: "GET" });
}

export function getDocumentTypeDetail(docTypeId: string) {
  return request<Record<string, unknown>>(`/api/v1/taxonomy/document-types/${encodeURIComponent(docTypeId)}`, {
    method: "GET",
  });
}

export function listTaxonomyRules(params?: { category?: string; domain?: string; limit?: number }) {
  const query = new URLSearchParams();
  if (params?.category) query.set("category", params.category);
  if (params?.domain) query.set("domain", params.domain);
  if (params?.limit) query.set("limit", String(params.limit));
  const qs = query.toString() ? `?${query.toString()}` : "";
  return request<Record<string, unknown>>(`/api/v1/taxonomy/rules${qs}`, { method: "GET" });
}

// ---------------------------------------------------------------------------
// 5, 6, 7, 8 & 9. Documents, Preview/Download, Classification, Review & Export
// ---------------------------------------------------------------------------
export function uploadDocument(
  token: string,
  params: {
    organization_id: string;
    upload_mode: UploadMode;
    title: string;
    file: File;
    custom_description?: string;
    industry_category?: IndustryCategory;
    domain_codes?: string[];
    document_group_code?: string;
    document_type_id?: string;
    owner?: string;
    effective_date?: string;
    version?: string;
    async_mode?: boolean;
  }
) {
  const form = new FormData();
  form.append("organization_id", params.organization_id);
  form.append("upload_mode", params.upload_mode);
  form.append("title", params.title);
  if (params.custom_description) form.append("custom_description", params.custom_description);
  if (params.industry_category) form.append("industry_category", params.industry_category);
  if (params.domain_codes?.length) form.append("domain_codes", params.domain_codes.join(","));
  if (params.document_group_code) form.append("document_group_code", params.document_group_code);
  if (params.document_type_id) form.append("document_type_id", params.document_type_id);
  if (params.owner) form.append("owner", params.owner);
  if (params.effective_date) form.append("effective_date", params.effective_date);
  if (params.version) form.append("version", params.version);
  if (params.async_mode !== undefined) form.append("async_mode", String(params.async_mode));
  form.append("file", params.file);

  return request<Record<string, unknown>>("/api/v1/documents/upload", { method: "POST", body: form }, token);
}

export function listDocuments(token: string, organizationId?: string) {
  const qs = organizationId ? `?organization_id=${encodeURIComponent(organizationId)}` : "";
  return request<Array<Record<string, unknown>>>(`/api/v1/documents${qs}`, { method: "GET" }, token);
}

export function getDocumentDetail(token: string, documentId: string) {
  return request<Record<string, unknown>>(`/api/v1/documents/${encodeURIComponent(documentId)}`, { method: "GET" }, token);
}

export async function downloadDocumentFile(
  token: string,
  documentId: string,
  disposition: "inline" | "attachment" = "inline"
): Promise<Blob> {
  const res = await fetch(
    `${API_BASE_URL}/api/v1/documents/${encodeURIComponent(documentId)}/download?disposition=${disposition}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return res.blob();
}

export function reprocessDocument(token: string, documentId: string) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/reprocess`,
    { method: "POST" },
    token
  );
}

export function deleteDocument(token: string, documentId: string) {
  return request<{ status: string; document_id: string }>(
    `/api/v1/documents/${encodeURIComponent(documentId)}`,
    { method: "DELETE" },
    token
  );
}

export function classifyDocument(token: string, documentId: string) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/classify`,
    { method: "POST" },
    token
  );
}

export function confirmClassification(
  token: string,
  documentId: string,
  payload: {
    confirmed_category: IndustryCategory;
    confirmed_domains: string[];
    confirmed_doc_type: string;
    confirmed_group_code?: string;
    accept_ai_suggestion: boolean;
    reviewer_notes?: string;
  }
) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/classification/confirm`,
    { method: "POST", body: JSON.stringify(payload) },
    token
  );
}

export function updateDocumentTags(
  token: string,
  documentId: string,
  payload: { domain_codes: string[]; primary_domain_code?: string; document_group_code?: string; document_type_id?: string }
) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/tags`,
    { method: "PATCH", body: JSON.stringify(payload) },
    token
  );
}

export function getDocumentStatus(token: string, documentId: string) {
  return request<DocumentStatusResponse>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/status`,
    { method: "GET" },
    token
  );
}

export function orchestrateDocument(
  token: string,
  documentId: string,
  payload?: { reprocess?: boolean; top_k_rules?: number; domain_filter?: string[] }
) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/orchestrate`,
    { method: "POST", body: JSON.stringify(payload || {}) },
    token
  );
}

export function evaluateDocument(
  token: string,
  documentId: string,
  payload?: { top_k_rules?: number; domain_filter?: string[]; async_mode?: boolean }
) {
  return request<EvaluationReport | Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/evaluate`,
    { method: "POST", body: JSON.stringify(payload || { top_k_rules: 5, async_mode: false }) },
    token
  );
}

export function getDocumentEvaluation(token: string, documentId: string) {
  return request<EvaluationReport>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/evaluation`,
    { method: "GET" },
    token
  );
}

export function traceEvaluationFinding(token: string, documentId: string, evaluationId: string) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/evaluations/${encodeURIComponent(evaluationId)}/trace`,
    { method: "GET" },
    token
  );
}

export function reviewEvaluationFinding(
  reviewerOrAdminToken: string,
  documentId: string,
  evaluationId: string,
  payload: {
    compliance_status: ComplianceStatus;
    reviewer_notes?: string;
    human_review_required?: boolean;
  }
) {
  return request<Record<string, unknown>>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/evaluations/${encodeURIComponent(evaluationId)}/review`,
    { method: "PATCH", body: JSON.stringify(payload) },
    reviewerOrAdminToken
  );
}

export async function exportEvaluationReport(
  token: string,
  documentId: string,
  format: "csv" | "json" = "csv"
): Promise<Blob> {
  const res = await fetch(
    `${API_BASE_URL}/api/v1/documents/${encodeURIComponent(documentId)}/evaluation/export?format=${format}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  return res.blob();
}

// ---------------------------------------------------------------------------
// 10. Knowledge Base, Vector Search & Audit Logs
// ---------------------------------------------------------------------------
export function searchRulesVector(payload: {
  query_text: string;
  industry_category?: string;
  domain_codes?: string[];
  document_type_name?: string;
  top_k?: number;
  mode?: "hybrid" | "dense" | "sparse";
}) {
  return request<Record<string, unknown>>("/api/v1/kb/rules/search", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listRetrievalLogs(reviewerOrAdminToken: string, organizationId?: string, limit = 50) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (organizationId) query.set("organization_id", organizationId);
  return request<Array<Record<string, unknown>>>(`/api/v1/kb/retrieval-logs?${query.toString()}`, { method: "GET" }, reviewerOrAdminToken);
}

export function listRegulatorySources() {
  return request<Array<Record<string, unknown>>>("/api/v1/kb/sources", { method: "GET" });
}

export function getRuleDetail(ruleId: string) {
  return request<Record<string, unknown>>(`/api/v1/kb/rules/${encodeURIComponent(ruleId)}`, { method: "GET" });
}

export function listRuleAmbiguities() {
  return request<Array<Record<string, unknown>>>("/api/v1/kb/ambiguities", { method: "GET" });
}

export function reindexKnowledgeBase(adminToken: string) {
  return request<Record<string, unknown>>("/api/v1/kb/reindex", { method: "POST" }, adminToken);
}

export function listAuditLogs(reviewerOrAdminToken: string, organizationId?: string, limit = 50) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (organizationId) query.set("organization_id", organizationId);
  return request<Array<Record<string, unknown>>>(`/api/v1/audit-logs?${query.toString()}`, { method: "GET" }, reviewerOrAdminToken);
}
