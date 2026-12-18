# CompliCheck Backend API, Orchestrator & Compliance Database

> **Architecture Status:** Complete end-to-end backend implemented — FastAPI REST Layer, Central `ComplianceOrchestrator`, Normalized Relational + Vector Database (18 SQLAlchemy/Alembic tables + PostgreSQL `pgvector` support), Document Processing & Segmentation Pipeline, Pluggable AI Classification & Evaluation Engine, Enterprise Security Controls, and Comprehensive Architecture Documentation.

---

## Core Architecture Modules
- **API & Security Layer (`app/api/`, `app/security/`):**
  - JWT Authentication (`PBKDF2-HMAC-SHA256` + `HS256`), RBAC (`org_user`, `reviewer`, `admin`), one-time admin bootstrap, login brute-force rate limiting (`429`), strict cross-tenant IDOR isolation (`403`), magic-byte upload hardening, Indian PII redaction, security headers, immutable `audit_logs`, secure download, reviewer sign-off, and CSV/JSON audit report exports.
- **Pipeline Orchestrator (`app/orchestrator/pipeline.py`):**
  - `ComplianceOrchestrator` coordinates synchronous, asynchronous (`BackgroundTasks`), and single-call (`/orchestrate`) execution across ingestion, text extraction, vector indexing, AI classification, hybrid rule retrieval, and paragraph-level compliance evaluation.
- **Document Processing (`app/processing/`):**
  - Page-preserving PDF/DOCX/TXT/MD extraction, heading-aware paragraph segmentation, deterministic `paragraph_id` generation (`{document_id}-P{page:03d}-S{section:04d}`), encrypted/corrupted PDF error handling, and optional OCR (`pytesseract`/`pdf2image`).
- **Database & Vector Store (`app/models.py`, `app/vectordb/`, `alembic/`, `db/postgres_schema.sql`):**
  - Full 18-table relational schema managed via SQLAlchemy 2.0 + Alembic migrations (`0001_initial_initial_schema.py`), paired with 256-dim hybrid semantic vector embeddings (`RuleEmbedding`, `ParagraphEmbedding`), PostgreSQL `pgvector` DDL, and `/api/v1/kb/*` semantic search APIs.
- **Taxonomy & Regulatory Knowledge Base (`app/integrations/seed_loader.py`, `data/`):**
  - Auto-seeds 4 Industry Categories, 12 Compliance Domains, Document Types + `OTHER_ORG_SPECIFIC` / `GENERIC_UPLOAD` options, 36 Regulatory Sources, 113 Validated Compliance Rules (with `Applicable` / `Conditional` / `Uncertain` classifications), 257 Evidence Mappings, 452 Applicability Conditions, and 32 Ambiguity Logs from `data/Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx`.
- **AI Classification & Compliance Evaluation (`app/integrations/ai_adapter.py`):**
  - Connected to `semantic_rule_search()` vector retrieval with negation-aware compliance heuristics (`COMPLIANT`, `NON_COMPLIANT`, `INSUFFICIENT_EVIDENCE`, `NEEDS_REVIEW`), pluggable to an external LLM HTTP microservice via `COMPLICHECK_AI_SERVICE_URL`.

## Quick Start & Tests
```powershell
python run.py                         # Swagger UI at http://127.0.0.1:8000/docs

$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
python -m pytest -v                   # Run full test suite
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
