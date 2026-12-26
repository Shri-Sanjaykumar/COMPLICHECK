# CompliCheck Backend API Documentation — Client Integration Guide

**Scope:** CompliCheck REST APIs, Pipeline Orchestrator, Database & Knowledge Base  
**Architecture Note:** Frontend Client and Backend API Service operate as **decoupled services** across local or remote hosts.  
**Companion Artifacts:**
1. This guide (`API_HANDOVER_GUIDE.md`)
2. Architecture Specification (`CompliCheck_Backend_Architecture.pdf`, `.docx`, and `overleaf/CompliCheck_Backend_Architecture.tex`)
3. Postman Collection (`CompliCheck_Backend_Postman_Collection.json`)
4. OpenAPI 3.1 Spec (`openapi.json`)

---

## 0. Connecting Decoupled Frontend & Backend Hosts

### Option A — Over Same LAN / Wi-Fi
- **Backend Host:**
  1. Set `COMPLICHECK_HOST=0.0.0.0` in `.env` (or run `uvicorn app.api.main:app --host 0.0.0.0 --port 8000`).
  2. Add the frontend origin to `COMPLICHECK_CORS_ORIGINS` in `.env` (e.g., `http://192.168.1.25:5173,http://localhost:5173`).
  3. Find the backend LAN IP (`ipconfig` -> IPv4 Address, e.g. `192.168.1.10`) and allow port `8000` in Windows Firewall.
- **Frontend Host:**
  - Set `VITE_API_BASE_URL=http://<BACKEND_HOST_IP>:8000` in React `.env`.

### Option B — Over Internet / Tunnel
- **Backend Host:** Expose port `8000` via Cloudflare Tunnel or `ngrok http 8000`, and add the deployed frontend origin to `COMPLICHECK_CORS_ORIGINS`.
- **Frontend Host:** Set `VITE_API_BASE_URL=https://<tunnel-url>` in React `.env`.

### Option C — Local Standalone Mode (SQLite)
- Run `python run.py` locally and point `VITE_API_BASE_URL=http://127.0.0.1:8000`.

### Option D — Production Docker + PostgreSQL (`pgvector`) + Live Tesseract OCR
- Run `.\start_docker.ps1` (or `docker compose --env-file .env.docker up -d --build`) to run FastAPI against PostgreSQL 16 (`pgvector`), Alembic migrations (`0001`–`0003`), and live Tesseract OCR for scanned PDFs.
- Point `VITE_API_BASE_URL` to your active `BACKEND_HOST_PORT` (default `http://127.0.0.1:8000`, or `http://127.0.0.1:8010` on hosts where port `8000` is occupied by another service).

### React Axios / Fetch Helper Pattern
```ts
const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

export function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` };
}
```

---

## 1. API Base URL & Authentication Details

- **Base URL:** `http://127.0.0.1:8000` (or `VITE_API_BASE_URL` when remote)
- **Interactive Swagger UI:** `<BASE_URL>/docs`
- **ReDoc UI:** `<BASE_URL>/redoc`
- **Healthcheck:** `GET /health` *(no auth required — includes `database_connected`, `pgvector_enabled`, `vector_db`, `ai_adapter`)*
- **Readiness Probe:** `GET /ready` *(no auth required — returns `{"ready": true}` when PostgreSQL/SQLite responds)*
- **Authentication:** `Bearer` JWT (`HS256`, default expiry `480` minutes)
- **Security Controls Active on All Protected Routes:**
  - Tenant isolation: `org_user` can only access their own `organization_id` (`403 Forbidden` otherwise)
  - Brute-force protection on login (`429 Too Many Requests` after 10 failed attempts / 60s)
  - Response headers: `X-Request-ID`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`

### 1A. Register User
- **Endpoint:** `POST /api/v1/auth/register`
- **Request JSON:**
  ```json
  {
    "email": "compliance.user@northstar.in",
    "full_name": "Compliance Officer",
    "password": "StrongPassword#2026",
    "role": "org_user"
  }
  ```
  *(Note: `password` min length is 8 chars. Public self-registration strictly assigns `role: "org_user"` and `organization_id: null`; passing `"admin"`/`"reviewer"` or an existing `organization_id` returns `403 Forbidden`.)*
- **Response (`201 Created`):**
  ```json
  {
    "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    "token_type": "bearer",
    "expires_in_minutes": 480,
    "user": {
      "user_id": "USR-A1B2C3D4E5",
      "email": "compliance.user@northstar.in",
      "full_name": "Compliance Officer",
      "role": "org_user",
      "organization_id": null
    }
  }
  ```

### 1B. Login User
- **Endpoint:** `POST /api/v1/auth/login`
- **Request JSON:**
  ```json
  {
    "email": "compliance.user@northstar.in",
    "password": "StrongPassword#2026"
  }
  ```
- **Response (`200 OK`):** Same shape as Register (`access_token` + `user`).

### 1C. Current Authenticated User
- **Endpoint:** `GET /api/v1/auth/me` *(Header: `Authorization: Bearer <token>`)*

### 1D. Admin Bootstrap & Privileged User Provisioning
- **One-Time First Admin Bootstrap:** `POST /api/v1/auth/bootstrap-admin` *(only succeeds when zero `admin` users exist; returns `403` once an admin exists)*.
- **Admin User Provisioning (`admin` role required):** `POST /api/v1/auth/users` *(allows an existing admin to create `"reviewer"`, `"admin"`, or pre-bound `"org_user"` accounts with `organization_id` assigned)*.

---

## 2. Organization Registration API

- **Register Organization:** `POST /api/v1/organizations` *(Header: `Authorization: Bearer <token>`)*
- **Allowed `industry_category` values:** `"NBFC"`, `"Lending Companies"`, `"BPO / BPM"`, `"Fintech"`
- **Request JSON:**
  ```json
  {
    "name": "Northstar Financial",
    "industry_category": "NBFC",
    "subcategory": "NBFC-ICC",
    "legal_entity_name": "Northstar Financial Services Ltd",
    "registration_number": "N-13.02456",
    "selected_domains": ["GOV", "CRD", "DPP", "GRV"]
  }
  ```
  *(If `selected_domains` is omitted or `[]`, the backend auto-populates default domains for that category. If `slug` is omitted, it is auto-generated.)*
- **Sample Response (`201 Created`):**
  ```json
  {
    "org_id": "ORG-8C45C55F",
    "name": "Northstar Financial",
    "slug": "northstar-financial",
    "industry_category": "NBFC",
    "subcategory": "NBFC-ICC",
    "legal_entity_name": "Northstar Financial Services Ltd",
    "registration_number": "N-13.02456",
    "selected_domains": ["GOV", "CRD", "DPP", "GRV"],
    "status": "Active",
    "created_at": "2026-12-18T10:22:22.526079"
  }
  ```
- **Additional Organization Endpoints:**
  - `GET /api/v1/organizations` — List organizations accessible to the user
  - `GET /api/v1/organizations/{org_id}` — Single organization details
  - `PATCH /api/v1/organizations/{org_id}` — Update category, subcategory, selected domains, or status
  - `GET /api/v1/organizations/{org_id}/dashboard` — Returns KPIs (`documents_total`, `documents_processed`, `documents_failed`, `documents_pending_classification_review`, `evaluation_findings_summary`, `recent_uploads`)

---

## 3. Industry Category & Domain APIs

*(These endpoints can be called without auth to populate public dropdowns, or with auth.)*

### 3A. Get Industry Categories & Subcategories
- **Endpoint:** `GET /api/v1/taxonomy/categories`
- **Sample Response (`200 OK`):**
  ```json
  [
    {
      "code": "NBFC",
      "name": "NBFC",
      "subcategories": ["NBFC-ICC", "NBFC-MFI", "NBFC-Factor", "NBFC-IFC / IDF", "Deposit-taking NBFC", "HFC", "NBFC-P2P", "NBFC-Account Aggregator", "CIC", "NOFHC", "Type I NBFC"],
      "default_domains": ["GOV", "CMP", "AUD", "CRD", "DLG", "CON", "GRV", "KYC", "OUT", "ITC", "FRD", "DPP", "HR", "FIN"],
      "applicability_note": "Confirm RBI Certificate of Registration, NBFC type, deposit-taking status, and SBR layer (Base/Middle/Upper)."
    }
  ]
  ```

### 3B. Get Compliance Domains by Selected Category
- **Endpoint:** `GET /api/v1/taxonomy/domains?category=NBFC`
- **Sample Response (`200 OK`):**
  ```json
  [
    {
      "code": "GOV",
      "name": "Governance & Organisation",
      "description": "Board/committee charters, org chart, delegation of authority, governance policy, code of conduct.",
      "applicable_categories": ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"],
      "is_common": true
    },
    {
      "code": "DPP",
      "name": "Data Protection & Privacy",
      "description": "Privacy policy, data protection policy, data inventory, consent/notice templates, retention & breach response.",
      "applicable_categories": ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"],
      "is_common": true
    }
  ]
  ```

---

## 4. Document Hierarchy Retrieval API

- **Endpoint:** `GET /api/v1/taxonomy/document-hierarchy?category=NBFC&domain=DPP`
  - Optional query params: `category`, `domain`, `search`
  - **Important UI Rule:** The backend **always** includes `OTHER_ORG_SPECIFIC` and `GENERIC_UPLOAD` regardless of filters so users can always upload unlisted/custom documents.
- **Sample Response (`200 OK`):**
  ```json
  {
    "filters": { "category": "NBFC", "domain": "DPP", "search": null },
    "groups": [
      {
        "group_code": "GRP-DATA_PROTECTION_PRIVACY",
        "group_name": "Data protection & privacy",
        "domain_code": "DPP",
        "document_types": [
          {
            "doc_type_id": "DOC-DPP-01",
            "name": "Data Protection & Privacy Policy",
            "primary_domain_code": "DPP",
            "cross_domain_codes": ["ITC", "HR", "GRV", "OUT"],
            "catalogue_status": "Proposed – generic",
            "is_generic_option": false,
            "description": "Controls personal data collection, consent, sharing, retention, and deletion."
          }
        ]
      },
      {
        "group_code": "GRP-USER_SYSTEM_DOCUMENTATION",
        "group_name": "User & system documentation",
        "domain_code": "DOC",
        "document_types": [
          {
            "doc_type_id": "OTHER_ORG_SPECIFIC",
            "name": "Other / Organization-Specific Document",
            "is_generic_option": true
          },
          {
            "doc_type_id": "GENERIC_UPLOAD",
            "name": "Generic / Unlisted Document (AI Classification)",
            "is_generic_option": true
          }
        ]
      }
    ]
  }
  ```
- **Single Doc Type Info:** `GET /api/v1/taxonomy/document-types/{doc_type_id}`
- **Master Rules Lookup:** `GET /api/v1/taxonomy/rules?category=NBFC&domain=Cyber&limit=50`

---

## 5. Document Upload API (Structured & Generic)

- **Endpoint:** `POST /api/v1/documents/upload`
- **Headers:** `Authorization: Bearer <token>` *(Do NOT manually set `Content-Type` with `fetch(FormData)`; the browser sets multipart boundary automatically.)*
- **Allowed Formats:** `.pdf`, `.docx`, `.txt`, `.md` (Max 20 MB; magic-byte validated)

### Mode A: Structured Upload (`upload_mode = "STRUCTURED"`)
- **FormData Fields:**
  - `organization_id` *(required)*
  - `upload_mode`: `"STRUCTURED"`
  - `title`
  - `industry_category`
  - `domain_codes`: comma-separated codes, e.g. `"GOV,CRD"` *(supports multi-domain tagging!)*
  - `document_group_code`
  - `document_type_id`: e.g. `"DOC-GOV-02"`
  - `owner`, `effective_date`, `version` *(optional)*
  - `file` *(binary)*

### Mode B: Generic Upload (`upload_mode = "GENERIC"`)
- **FormData Fields:**
  - `organization_id` *(required)*
  - `upload_mode`: `"GENERIC"`
  - `title`: user-entered document name (e.g., `"Cyber & Privacy Policy"`)
  - `custom_description`: optional description entered by user
  - `file` *(binary)*

**React `fetch` Example:**
```ts
const form = new FormData();
form.append("organization_id", orgId);
form.append("upload_mode", isGeneric ? "GENERIC" : "STRUCTURED");
form.append("title", docTitle);
if (isGeneric) {
  form.append("custom_description", customDesc);
} else {
  form.append("industry_category", category);
  form.append("domain_codes", selectedDomains.join(","));
  form.append("document_type_id", selectedDocTypeId);
}
form.append("file", selectedFile);

const res = await fetch(`${API_BASE}/api/v1/documents/upload`, {
  method: "POST",
  headers: { Authorization: `Bearer ${token}` },
  body: form,
});
```

**Sample Response (`201 Created`):**
```json
{
  "document_id": "DOC-EFC43F7D18",
  "organization_id": "ORG-8C45C55F",
  "upload_mode": "GENERIC",
  "title": "Cyber & Privacy Policy",
  "custom_description": "Internal security & DPDP policy",
  "original_filename": "policy.txt",
  "file_size_bytes": 117,
  "sha256_hash": "1ad0fca256307c808a43877e5e828876f42e1be55de8f7503fb5dabf243995b3",
  "industry_category": "NBFC",
  "primary_domain_code": "DPP",
  "document_type_id": "GENERIC_UPLOAD",
  "domain_tags": [
    { "domain_code": "DPP", "is_ai_suggested": true, "is_confirmed": false },
    { "domain_code": "ITC", "is_ai_suggested": true, "is_confirmed": false }
  ],
  "ai_classification": {
    "suggested_category": "NBFC",
    "suggested_domains": ["DPP", "ITC"],
    "suggested_doc_type": "Data Protection & Privacy Policy",
    "confidence": 0.92,
    "uncertainty_flag": false
  },
  "classification_status": "AI_SUGGESTED_NEEDS_CONFIRMATION",
  "processing_status": "COMPLETED",
  "section_count": 2,
  "evaluation_status": "NOT_STARTED"
}
```
- **FormData Fields (both modes):**
  - `async_mode`: `"false"` (default, returns immediately with extracted paragraphs) or `"true"` (queues extraction + AI classification in background; poll `GET /api/v1/documents/{document_id}/status`)
- **Supporting Document Endpoints:**
  - `GET /api/v1/documents?organization_id={org_id}&domain_code={code}` — List documents
  - `GET /api/v1/documents/{document_id}` — Metadata + page-wise `paragraphs[]` (`paragraph_id`, `page_number`, `section_index`, `text`)
  - `GET /api/v1/documents/{document_id}/download?disposition=inline|attachment` — Secure org-scoped original file preview/download
  - `PATCH /api/v1/documents/{document_id}/tags` — Update multi-domain tags
  - `DELETE /api/v1/documents/{document_id}` — Soft-delete document

---

## 6. AI Document Classification API

- **Automatic Behavior:** Runs automatically inside `POST /api/v1/documents/upload` when `upload_mode="GENERIC"` (or when no domains were selected).
- **Explicit / On-Demand Endpoint:** `POST /api/v1/documents/{document_id}/classify` *(Header: `Authorization: Bearer <token>`)*
- **Response (`200 OK`):** Returns the document object with updated `ai_classification` (`suggested_category`, `suggested_domains[]`, `suggested_doc_type`, `confidence`, `uncertainty_flag`) and `classification_status: "AI_SUGGESTED_NEEDS_CONFIRMATION"`.
- **UI Note:** If `ai_uncertainty_flag` is `true`, highlight a yellow "Review Suggested Classification" badge for the user.

---

## 7. Classification Confirmation / Correction API

- **Endpoint:** `POST /api/v1/documents/{document_id}/classification/confirm` *(Header: `Authorization: Bearer <token>`)*
- **Request JSON:**
  ```json
  {
    "confirmed_category": "NBFC",
    "confirmed_domains": ["ITC", "DPP"],
    "confirmed_doc_type": "DOC-ITC-01",
    "confirmed_group_code": "GRP-IT_CYBER_INFORMATION_SECURITY",
    "accept_ai_suggestion": false,
    "reviewer_notes": "Corrected primary domain from DPP to ITC"
  }
  ```
- **Behavior:** Sets `classification_status` to `"CONFIRMED"` (if `accept_ai_suggestion: true`) or `"OVERRIDDEN"` (if `false`), locks `domain_tags` with `is_confirmed: true`, and records `confirmed_by`.

---

## 8. Document Processing & Evaluation Status API

- **Endpoint:** `GET /api/v1/documents/{document_id}/status` *(Header: `Authorization: Bearer <token>` — poll every 1.5–2s while `PROCESSING` or `RUNNING`)*
- **Sample Response (`200 OK`):**
  ```json
  {
    "document_id": "DOC-EFC43F7D18",
    "organization_id": "ORG-8C45C55F",
    "upload_mode": "GENERIC",
    "processing_status": "COMPLETED",
    "processing_error": null,
    "section_count": 2,
    "classification_status": "AI_SUGGESTED_NEEDS_CONFIRMATION",
    "ai_suggested_category": "NBFC",
    "ai_suggested_domains": ["DPP", "ITC"],
    "ai_suggested_doc_type": "Data Protection & Privacy Policy",
    "ai_confidence": 0.92,
    "ai_uncertainty_flag": false,
    "evaluation_status": "NOT_STARTED",
    "evaluation_error": null
  }
  ```
- **Allowed Status Values:**
  - `processing_status`: `"UPLOADED"` | `"PROCESSING"` | `"COMPLETED"` | `"FAILED"`
  - `evaluation_status`: `"NOT_STARTED"` | `"RUNNING"` | `"COMPLETED"` | `"FAILED"`

---

## 9. Compliance Results API

### 9A. Trigger Compliance Evaluation
- **Endpoint:** `POST /api/v1/documents/{document_id}/evaluate` *(Header: `Authorization: Bearer <token>`)*
- **Request JSON:**
  ```json
  {
    "top_k_rules": 5,
    "async_mode": false
  }
  ```
  *(Set `"async_mode": true` for large documents to queue evaluation in the background and poll `/status` until `evaluation_status == "COMPLETED"`.)*

### 9C. Human Reviewer Sign-Off, Reprocess & Report Export
- **Reviewer Sign-Off (`reviewer` / `admin` roles only):** `PATCH /api/v1/documents/{document_id}/evaluations/{evaluation_id}/review`
  ```json
  {
    "compliance_status": "COMPLIANT",
    "reviewer_notes": "Verified supporting SIEM logs",
    "human_review_required": false
  }
  ```
- **End-to-End Orchestrator Pipeline:** `POST /api/v1/documents/{document_id}/orchestrate` *(executes extraction, vector indexing, AI classification when needed, rule retrieval, and paragraph evaluation in one call)*
- **Provenance & Quote Verification Trace:** `GET /api/v1/documents/{document_id}/evaluations/{evaluation_id}/trace` *(returns document hash, paragraph verbatim text, `evidence_quote`, `quote_verified`, `retrieval_log`, and verbatim regulatory `clause_text`)*
- **Re-Extract Paragraphs (Document Processing Module):** `POST /api/v1/documents/{document_id}/reprocess`
- **Knowledge Base & Hybrid Vector/BM25 Search:** `GET /api/v1/kb/sources`, `POST /api/v1/kb/rules/search` (`mode: hybrid|dense|sparse`), `GET /api/v1/kb/rules/{rule_id}`, `GET /api/v1/kb/ambiguities`, `GET /api/v1/kb/retrieval-logs` (`reviewer`/`admin`), `POST /api/v1/kb/reindex` (`admin` only)
- **Download Audit Report (CSV or JSON):** `GET /api/v1/documents/{document_id}/evaluation/export?format=csv` (or `format=json`)

### 9B. Fetch Paragraph-Level Results Dashboard
- **Endpoint:** `GET /api/v1/documents/{document_id}/evaluation` *(Header: `Authorization: Bearer <token>`)*
- **Sample Response (`200 OK`):**
  ```json
  {
    "document_id": "DOC-EFC43F7D18",
    "organization_id": "ORG-8C45C55F",
    "title": "Cyber & Privacy Policy",
    "industry_category": "NBFC",
    "applicability_confirmed": false,
    "evaluation_status": "COMPLETED",
    "summary": {
      "COMPLIANT": 0,
      "NON_COMPLIANT": 0,
      "INSUFFICIENT_EVIDENCE": 6,
      "NEEDS_REVIEW": 0
    },
    "missing_document_count": 1,
    "missing_information_count": 5,
    "document_level_note": "One or more paragraphs reference supporting documents not matched in this view; verify the full organization document corpus rather than treating missing documents as non-compliance.",
    "total_findings": 6,
    "findings": [
      {
        "evaluation_id": "EVL-367CC948F7",
        "document_id": "DOC-EFC43F7D18",
        "paragraph_id": "DOC-EFC43F7D18-P001-S0001",
        "page_number": 1,
        "rule_id": "CR-NBFC-ITC-005",
        "compliance_status": "INSUFFICIENT_EVIDENCE",
        "finding_kind": "MISSING_INFORMATION",
        "missing_items": ["SIEM logs"],
        "review_reasons": ["applicability_not_confirmed", "missing_required_information"],
        "explanation": "Policy text alone cannot fully verify CR-NBFC-ITC-005. Cannot be fully assessed through documents alone – Additional verification required. Compare SIEM detection timestamps with reporting timestamps.",
        "source_reference": "Reserve Bank of India (Non-Banking Financial Companies – Cybersecurity, Technology: Risk, Resilience and Assurance Framework) Directions, 2026 — Para 141",
        "official_source_url": "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=13592",
        "retrieval_log_id": "RTV-9A84F1C2B012",
        "evidence_quote": "Cyber incidents are reported to CERT-In within 6 hours.",
        "quote_verified": true,
        "confidence": 0.78,
        "human_review_required": true
      }
    ]
  }
  ```
- **Extracted Paragraph OCR Indicator:** `GET /api/v1/documents/{document_id}` returns `paragraphs[]` where each section includes `paragraph_id`, `page_number`, `heading_context`, `text`, and `is_ocr: boolean` (displays an `"OCR Extracted"` badge in UI when `is_ocr === true`).
- **UI Color Mapping for `compliance_status`:**
  - `COMPLIANT` → Green
  - `NON_COMPLIANT` → Red
  - `INSUFFICIENT_EVIDENCE` → Amber (missing operational logs/evidence; **not** a confirmed failure)
  - `NEEDS_REVIEW` → Purple/Blue (flag for human compliance reviewer)

---

## Standard HTTP Error Codes (For Frontend Error Handling)
| Status | Meaning |
|---|---|
| `400` | Invalid input, unsupported extension, or invalid PDF/DOCX magic bytes |
| `401` | Missing, invalid, or expired JWT Bearer token |
| `403` | Cross-organization access denied or insufficient role permission |
| `404` | Organization, Document, or Document Type not found |
| `409` | Duplicate email or duplicate organization slug |
| `413` | File exceeds 20 MB upload limit |
| `429` | Too many failed login attempts (rate limited) |
| `502` | External AI / Document Processing adapter failure |
