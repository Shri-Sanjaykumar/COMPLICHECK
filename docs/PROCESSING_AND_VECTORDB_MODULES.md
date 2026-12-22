# Document Processing, Orchestrator & Vector Database Modules

---

## 1. Document Processing Module (`app/processing/`)
**Goal:** Convert uploaded PDF, DOCX, and UTF-8 TXT/MD documents into clean, page-preserved, uniquely identified paragraph records ready for classification, vector indexing, and compliance evaluation.

### Components
- **`app/processing/pipeline.py` (`process_document_file`):**
  - **PDF Extraction (`PyMuPDF` primary + `pypdf` fallback):** Extracts reading-order visual text blocks (`page.get_text("blocks", sort=True)`), excludes image blocks, preserves exact 1-based `page_number` and heading continuity across blocks, and raises explicit errors for password-protected (`EncryptedPDFError`), zero-page, or malformed (`CorruptedDocumentError`) files.
  - **OCR Support (`app/processing/ocr.py`):** Detects blank/image-only PDF pages (`len(text) < 15`) and invokes `pytesseract` + `pdf2image` when installed; raises `ScannedPDFRequiresOCRError` if a scanned document cannot be parsed without OCR.
  - **DOCX Extraction (`python-docx`):** Extracts paragraphs with `Heading` style context plus structured table rows (`Table Extract`).
  - **PII Redaction Hook (`app/security/pii_redactor.py`):** Generates `redacted_text` alongside `text` so raw Aadhaar/PAN/IFSC/phone/email values never leak into AI prompts or embeddings.
- **`app/processing/segmenter.py` (`segment_text_into_paragraphs`):**
  - Detects section headings, preserves `heading_context`, splits oversized blocks on sentence boundaries, computes `char_count` and `word_count`, and assigns deterministic `paragraph_id` (`{document_id}-P{page:03d}-S{section:04d}`).

---

## 2. Database, Orchestrator & Vector Store (`app/orchestrator/`, `app/vectordb/`, `app/models.py`)
**Goal:** Coordinate the complete ingestion-to-evaluation lifecycle and store the normalized relational schema plus dense semantic embeddings for hybrid rule retrieval.

### Orchestrator (`app/orchestrator/pipeline.py`)
- **`ComplianceOrchestrator.process_and_classify()`**: Executes extraction, DB paragraph persistence, vector indexing, and AI tag suggestion.
- **`ComplianceOrchestrator.evaluate_document()`**: Triggers semantic + metadata rule retrieval and paragraph-level evaluation with audit logging.
- **`ComplianceOrchestrator.orchestrate_end_to_end()`**: Exposed at `POST /api/v1/documents/{document_id}/orchestrate` for single-call execution across all stages.

### Relational & Vector Tables (`app/models.py` + `alembic/versions/0001_initial_initial_schema.py` + `db/postgres_schema.sql`)
- **Tenancy & Auth:** `organizations`, `users`, `audit_logs`
- **Taxonomy Master:** `industry_categories`, `compliance_domains`, `document_groups`, `document_types`
- **Documents & Findings:** `documents`, `document_domain_tags`, `document_paragraphs`, `evaluation_results`
- **Regulatory Knowledge Base:** `regulatory_sources` (36), `compliance_rules` (113), `rule_evidence_mappings` (257), `rule_applicability_conditions` (452), `rule_ambiguity_logs` (32)
- **Vector Storage:** `rule_embeddings`, `paragraph_embeddings` (256-dim dense hybrid vectors in SQLite `vector_json` + PostgreSQL `pgvector` `VECTOR(256)` with `ivfflat` cosine indexes).

### Knowledge Base & Vector Search API (`/api/v1/kb`)
- `POST /api/v1/kb/rules/search` — Semantic + metadata hybrid rule search
- `GET /api/v1/kb/sources` — Full 36-source Regulatory Source Register
- `GET /api/v1/kb/rules/{rule_id}` — Full traceability (rule + applicability across 4 categories + mapped document types + ambiguity flags)
- `GET /api/v1/kb/ambiguities` — Open ambiguity & review log
- `POST /api/v1/kb/reindex` (`admin` role) — Recompute embeddings for all rules and paragraphs
