# Backend Module Integration Contracts

The CompliCheck backend uses **pluggable service adapters** inside `app/integrations/` coordinated by the central `ComplianceOrchestrator` (`app/orchestrator/pipeline.py`). This lets the entire platform execute standalone end-to-end or route specific stages to external microservices via environment variables.

---

## 1. Document Processing Module Contract (`app/processing/` & `app/integrations/processor_adapter.py`)
**Built-in Engine:** `app.processing.pipeline.process_document_file()`  
**External Service Mode:** Set `COMPLICHECK_PROCESSOR_SERVICE_URL=http://127.0.0.1:8001` in `.env`.

**Expected HTTP Contract (`POST /process` or `POST /api/documents/process-pdf` multipart):**
- Request: `file` (PDF/DOCX/TXT/MD, plus optional `document_id`)
- Supported Response JSON shapes (automatically normalized by `processor_adapter.py`):
  - Standard `{ "document_id": "...", "paragraphs": [...] }`
  - Wrapped `{ "status": "success", "data": { "document_id": "...", "paragraphs": [{ "paragraph_id": "...", "paragraph_index": 1, "page_number": 1, "text": "..." }] } }`
  *(Note: Non-PDF uploads automatically use the built-in DOCX/TXT/MD pipeline when pointing to a `/process-pdf` endpoint.)*

---

## 2. Database & Vector Store Contract (`app/models.py`, `app/vectordb/`, `alembic/`)
**Config Variable:** `COMPLICHECK_DATABASE_URL`  
**Schema Governance:** Managed via SQLAlchemy 2.0 ORM (`app/models.py`), versioned Alembic migrations (`alembic/versions/0001_initial` through `0004_ai_finding_taxonomy`), and PostgreSQL + `pgvector` DDL (`db/postgres_schema.sql`).

**Production Switch to PostgreSQL + `pgvector`:**
1. Set `COMPLICHECK_DATABASE_URL=postgresql+psycopg2://<user>:<pass>@<host>:5432/complicheck`.
2. Run `alembic upgrade head` and execute `db/postgres_schema.sql` to attach `VECTOR(256)` columns and `ivfflat` cosine indexes.
3. Point `COMPLICHECK_RULES_XLSX_PATH` (default: `data/Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx`) to updated rules workbooks and call `POST /api/v1/kb/reindex`.

---

## 3. AI Classification & Evaluation Contract (`app/integrations/ai_adapter.py`)
**Built-in Engine:** Corpus-aware rule-grounded classifier and evaluator (or live OpenAI ChatGPT / Google Gemini when API keys are set).  
**External Service Mode:** Set `COMPLICHECK_AI_SERVICE_URL=http://127.0.0.1:8002` in `.env` (supports both `/classify` + `/evaluate` AND `/v1/audits/run`).

### Contract C: `POST /v1/audits/run` (Unified Classification + Audit Report Service)
- Automatically used if `COMPLICHECK_AI_SERVICE_URL` ends with `/v1/audits/run` or if `/classify` / `/evaluate` returns `404`/`405`.
- Sends `{ audit_id, document_id, filename, document_text, paragraphs, industry_category_override, compliance_domains_override, available_document_types, applicability_confirmed, top_k }` with header `X-Organization-ID` and normalizes `{ classification, report }` into `EvaluationResult` records.

### Contract A: `POST /classify` (Generic Document Classification)
- **Request:** `{ document_id, filename, title, custom_description, industry_category, text }` *(Note: `text` is PII-redacted by `app/security/pii_redactor.py` before leaving the backend.)*
- **Expected Response:**
  ```json
  {
    "suggested_category": "NBFC",
    "suggested_domains": ["ITC", "DPP"],
    "suggested_doc_type": "Information Security & Cyber Policy",
    "confidence": 0.85,
    "uncertainty_flag": false
  }
  ```

### Contract B: `POST /evaluate` (Rule Retrieval & Paragraph Evaluation)
- **Request:** `{ document_id, organization_id, industry_category, domains, top_k_rules, paragraphs: [{ paragraph_id, page_number, text }] }`
- **Expected Response:**
  ```json
  {
    "findings": [
      {
        "evaluation_id": "EVL-ABCDEF1234",
        "paragraph_id": "DOC-123-P001-S0001",
        "page_number": 1,
        "rule_id": "CR-NBFC-GOV-002",
        "compliance_status": "COMPLIANT",
        "explanation": "...",
        "source_reference": "RBI NBFC Governance Directions, 2025 — Para 9",
        "official_source_url": "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12960",
        "confidence": 0.88,
        "human_review_required": false
      }
    ]
  }
  ```
  **Allowed `compliance_status` values:** `COMPLIANT`, `NON_COMPLIANT`, `INSUFFICIENT_EVIDENCE`, `NEEDS_REVIEW`.
