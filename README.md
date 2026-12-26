# CompliCheck Backend API, Orchestrator & Compliance Database

> **Architecture Status:** Complete end-to-end backend implemented — FastAPI REST Layer (40 endpoints), Central `ComplianceOrchestrator`, Normalized Relational + Vector Database (19 SQLAlchemy/Alembic tables + PostgreSQL 16 `pgvector`), PyMuPDF & Live Tesseract OCR Document Processing Pipeline, Hybrid `pgvector`/BM25/RRF Knowledge Base, Pluggable AI Evaluation Engine (External Microservice, Safe OpenAI/ChatGPT Adapter, or Offline Rule-Grounded Engine), Production Docker Stack, and Architecture Documentation.

---

## Core Architecture Modules
- **API & Security Layer (`app/api/`, `app/security/`):**
  - JWT Authentication (`PBKDF2-HMAC-SHA256` + `HS256`), RBAC (`org_user`, `reviewer`, `admin`), one-time admin bootstrap, thread-safe login brute-force rate limiting (`429`) with proxy IP awareness, strict cross-tenant IDOR isolation (`403`), magic-byte upload hardening, Indian PII redaction, HTTP security headers (`X-Request-ID`), sanitized `500` error handling, immutable `audit_logs`, secure download, reviewer sign-off, and CSV/JSON audit report exports.
  - Production guard (`COMPLICHECK_ENV=production`) refuses weak or placeholder `COMPLICHECK_JWT_SECRET` values at startup.
- **Pipeline Orchestrator (`app/orchestrator/pipeline.py`):**
  - `ComplianceOrchestrator` coordinates synchronous, asynchronous (`BackgroundTasks`), and single-call (`/orchestrate`) execution across ingestion, text extraction, vector indexing, AI classification, hybrid rule retrieval, and paragraph-level compliance evaluation.
- **Document Processing (`app/processing/`):**
  - Page-preserving PDF (`PyMuPDF` + `pypdf` fallback), live Tesseract OCR (`pytesseract` + `PyMuPDF` `get_pixmap`) for scanned PDFs, DOCX (paragraphs + tables), and UTF-8 TXT/MD extraction, heading-aware paragraph segmentation, deterministic `paragraph_id` generation (`{document_id}-P{page:03d}-S{section:04d}`), `is_ocr` tracking, and encrypted/corrupted PDF error handling.
- **Database & Vector Store (`app/models.py`, `app/vectordb/`, `alembic/`, `db/postgres_schema.sql`):**
  - Full 19-table relational schema managed via SQLAlchemy 2.0 + Alembic migrations (`0001_initial` through `0004_ai_finding_taxonomy`), paired with native PostgreSQL `pgvector` `<=>` cosine distance queries + BM25 + Reciprocal Rank Fusion (`RRF, k=60`), retrieval audit logging (`retrieval_logs`), and `/api/v1/kb/*` search & provenance APIs.
- **Taxonomy & Regulatory Knowledge Base (`app/integrations/seed_loader.py`, `data/`):**
  - Auto-seeds 4 Industry Categories, 12 Compliance Domains, Document Types + `OTHER_ORG_SPECIFIC` / `GENERIC_UPLOAD` options, 36 Regulatory Sources, 113 Validated Compliance Rules (including verbatim `clause_text` and `Applicable` / `Conditional` / `Uncertain` classifications), 257 Evidence Mappings, 452 Applicability Conditions, and 32 Ambiguity Logs from `data/Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx`.
- **AI Classification & Compliance Evaluation (`app/integrations/ai_adapter.py`):**
  - Priority order: (1) External AI microservice (`COMPLICHECK_AI_SERVICE_URL` supporting `/classify`+`/evaluate` and `/v1/audits/run`), (2) Live OpenAI/ChatGPT (`COMPLICHECK_OPENAI_API_KEY`) or Google Gemini (`COMPLICHECK_GEMINI_API_KEY`) using strictly PII-redacted text + retrieved rule grounding + Python `quote_verified` checks, (3) Corpus-aware offline rule-grounded engine distinguishing `COMPLIANT`, `NON_COMPLIANT`, `MISSING_DOCUMENT`, `MISSING_INFORMATION`, and `NEEDS_REVIEW`.

## Quick Start & Tests
```powershell
# Option 1: Docker + PostgreSQL 16 (pgvector) + Live Tesseract OCR (Production Mode)
.\start_docker.ps1                     # Swagger UI at http://127.0.0.1:8000/docs (or BACKEND_HOST_PORT in .env.docker)

# Option 2: Standalone Local Server (Auto-Seeds SQLite + Swagger UI)
python run.py                         # Swagger UI at http://127.0.0.1:8000/docs

# Run full pytest suite
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
python -m pytest -v
```

## Architecture & Handover Documentation
- **Overleaf / LaTeX Source:** [docs/overleaf/CompliCheck_Backend_Architecture.tex](docs/overleaf/CompliCheck_Backend_Architecture.tex)
- **Architecture Document (PDF):** [docs/CompliCheck_Backend_Architecture.pdf](docs/CompliCheck_Backend_Architecture.pdf)
- **Architecture Document (Word):** [docs/CompliCheck_Backend_Architecture.docx](docs/CompliCheck_Backend_Architecture.docx)
- [Backend API Integration Guide](docs/API_HANDOVER_GUIDE.md)
- [Processing & Vector Database Modules Guide](docs/PROCESSING_AND_VECTORDB_MODULES.md)
- [Taxonomy & Master Rules Knowledge Base](docs/TAXONOMY_AND_RULES_KNOWLEDGE_BASE.md)
- [Module Integration Contracts](docs/MODULE_INTEGRATION_CONTRACTS.md)
- [Security Controls & Setup Guide](docs/SECURITY_AND_SETUP.md)
- [Postman Collection](docs/CompliCheck_Backend_Postman_Collection.json) | [OpenAPI Schema](docs/openapi.json)
