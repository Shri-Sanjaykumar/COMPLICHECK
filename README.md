# CompliCheck Complete Backend Architecture (Roles 1–8 Integrated)

> **Folder:** `C:\Users\Priya\Downloads\complicheck\main\sanjay`  
> **GitHub:** `https://github.com/Shri-Sanjaykumar/COMPLICHECK.git`  
> **Status:** Complete end-to-end backend implemented (Sanjay Role 5 + Ved Role 6 Processing + Kathan Role 7 DB & Vector DB + Khushi/Saishree/Sunidhi/Pratiksha Knowledge Base + Pluggable Ayush AI Adapter + Jagadish Handover Docs). **17/17 automated tests passing.**

---

## Architecture Modules
- **Role 5 — Backend, Security & APIs (`app/api/`, `app/security/`):**
  - JWT Auth (`PBKDF2-HMAC-SHA256` + `HS256`), RBAC (`org_user`, `reviewer`, `admin`), login brute-force rate limiting, strict tenant/IDOR isolation, magic-byte upload guard, PII redaction, security headers, async background jobs, secure download, reviewer sign-off, and CSV/JSON export.
- **Role 6 — Document Processing (`app/processing/`):**
  - Page-preserving PDF/DOCX/TXT/MD extraction, heading-aware paragraph segmentation, deterministic `paragraph_id` generation, encrypted/corrupted PDF error handling, and optional OCR (`pytesseract`/`pdf2image`).
- **Role 7 — Database & Vector DB (`app/models.py`, `app/vectordb/`, `db/postgres_schema.sql`, `alembic/`):**
  - Full relational schema + 256-dim semantic vector store (`RuleEmbedding`, `ParagraphEmbedding`) with PostgreSQL `pgvector` support and `/api/v1/kb/*` semantic search APIs.
- **Roles 1–4 — Taxonomy & Master Rules (`app/integrations/seed_loader.py`):**
  - Auto-seeds 4 Industry Categories, 12 Compliance Domains, Document Types + Generic options, 36 Regulatory Sources, 113 Master Rules, 257 Evidence Mappings, 452 Applicability Conditions, and 32 Ambiguity Logs.
- **Role 8 — AI Classification & Evaluation (`app/integrations/ai_adapter.py`):**
  - Wired to Kathan's `semantic_rule_search()` vector retriever; pluggable to Ayush's external LLM service via `COMPLICHECK_AI_SERVICE_URL`.

## Quick Start & Tests
```powershell
cd C:\Users\Priya\Downloads\complicheck\main\sanjay
python run.py                         # Swagger UI at http://127.0.0.1:8000/docs

$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"
python -m pytest -v                   # Runs all 17 tests
```

## Documentation Index
- [Khushi & Pratiksha Research Summary](docs/KHUSHI_AND_PRATIKSHA_RESEARCH_SUMMARY.md)
- [Ved (Processing) & Kathan (DB / Vector DB) Modules Guide](docs/VED_AND_KATHAN_MODULES.md)
- [API Handover for Jagadish (Frontend)](docs/API_HANDOVER_FOR_JAGADISH.md)
- [Integration Contracts (Ved, Kathan, Ayush)](docs/INTEGRATION_CONTRACTS_VED_KATHAN_AYUSH.md)
- [Security Controls & Setup Guide](docs/SECURITY_AND_SETUP.md)
- [Postman Collection](docs/CompliCheck_Backend_Postman_Collection.json) | [OpenAPI Schema](docs/openapi.json)
