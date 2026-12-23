# Document Processing, Orchestrator & Vector Database Modules

---

## 1. Document Processing Module (`app/processing/`)
**Goal:** Convert uploaded PDF, DOCX, and UTF-8 TXT/MD documents into clean, page-preserved, uniquely identified paragraph records ready for classification, vector indexing, and compliance evaluation.

### Components
- **`app/processing/pipeline.py` (`process_document_file`):**
  - **PDF Extraction (`PyMuPDF` primary + `pypdf` fallback):** Extracts reading-order visual text blocks (`page.get_text("blocks", sort=True)`), excludes image blocks, preserves exact 1-based `page_number` and heading continuity across blocks, and raises explicit errors for password-protected (`EncryptedPDFError`), zero-page, or malformed (`CorruptedDocumentError`) files.
  - **Live OCR Support (`app/processing/ocr.py`):** Detects blank/image-only PDF pages (`len(text) < 15`), renders the page via `PyMuPDF` (`page.get_pixmap(dpi=220)`), and runs live Tesseract OCR (`tesseract-ocr` + `pytesseract` + `Pillow` built into Docker) setting `is_ocr=true`; raises `ScannedPDFRequiresOCRError` cleanly if OCR is unavailable locally or if no readable text exists on the scan.
  - **DOCX Extraction (`python-docx`):** Extracts paragraphs with `Heading` style context plus structured table rows (`Table Extract`).
  - **PII Redaction Hook (`app/security/pii_redactor.py`):** Generates `redacted_text` alongside `text` so raw Aadhaar/PAN/IFSC/phone/email values never leak into AI prompts or embeddings.
- **`app/processing/segmenter.py` (`segment_text_into_paragraphs`):**
  - Detects section headings, preserves `heading_context`, splits oversized blocks on sentence boundaries, computes `char_count` and `word_count`, and assigns deterministic `paragraph_id` (`{document_id}-P{page:03d}-S{section:04d}`).

---

## 2. Database, Orchestrator & Vector Store (`app/orchestrator/`, `app/vectordb/`, `app/models.py`)
**Goal:** Coordinate the complete ingestion-to-evaluation lifecycle and store the 19-table normalized relational schema plus dense semantic embeddings for hybrid rule retrieval.

### Orchestrator (`app/orchestrator/pipeline.py`)
- **`ComplianceOrchestrator.process_and_classify()`**: Executes extraction, DB paragraph persistence, vector indexing, and AI tag suggestion.
- **`ComplianceOrchestrator.evaluate_document()`**: Triggers hybrid vector + metadata rule retrieval and paragraph-level evaluation with verbatim quote verification (`quote_verified`) and audit logging.
- **`ComplianceOrchestrator.orchestrate_end_to_end()`**: Exposed at `POST /api/v1/documents/{document_id}/orchestrate` for single-call execution across all stages.

### Relational & Vector Tables (`app/models.py` + `alembic/versions/` + `db/postgres_schema.sql`)
- **Tenancy & Auth:** `organizations`, `users`, `audit_logs`, `retrieval_logs`
- **Taxonomy Master:** `industry_categories`, `compliance_domains`, `document_groups`, `document_types`
- **Documents & Findings:** `documents`, `document_domain_tags`, `document_paragraphs` (`is_ocr`), `evaluation_results` (`evidence_quote`, `quote_verified`, `retrieval_log_id`)
- **Regulatory Knowledge Base:** `regulatory_sources` (36), `compliance_rules` (113, including verbatim `clause_text` & `interpretation_note`), `rule_evidence_mappings` (257), `rule_applicability_conditions` (452), `rule_ambiguity_logs` (32)
- **Vector Storage:** `rule_embeddings`, `paragraph_embeddings` supporting 256-dim deterministic hybrid vectors, 256-dim OpenAI neural embeddings (`text-embedding-3-small`), or 384-dim offline `SentenceTransformer` embeddings, stored alongside native PostgreSQL `pgvector` `VECTOR(256)` IVFFlat cosine indexes.

### Hybrid Native `pgvector` + BM25 + RRF Retrieval Engine
- **`app/vectordb/embeddings.py` & `app/vectordb/sparse.py`:** Combines L2-normalized dense embeddings with BM25 lexical scoring (`k1=1.2, b=0.75`) fused deterministically via Reciprocal Rank Fusion (`RRF, k=60`).
- **`app/vectordb/vector_store.py` (`semantic_rule_search`):** Filters candidate rules by category, domains, and document types, executes native PostgreSQL `pgvector` `<=>` cosine distance queries when running on PostgreSQL (or local Python cosine scoring on SQLite), logs every search to `retrieval_logs`, drops incomplete traceability hits, and returns `dense_rank`, `sparse_rank`, `rrf_score`, `bm25_score`, `clause_text`, and `official_source_url`.

### Knowledge Base & Provenance APIs (`/api/v1/kb` & `/documents`)
- `POST /api/v1/kb/rules/search` — Hybrid (`hybrid|dense|sparse`) + metadata rule search with `retrieval_log_id`
- `GET /api/v1/kb/sources` — Full 36-source Regulatory Source Register
- `GET /api/v1/kb/rules/{rule_id}` — Full traceability including verbatim `clause_text` & `interpretation_note`
- `GET /api/v1/kb/retrieval-logs` (`reviewer`/`admin`) — Audit trail of hybrid retrieval runs
- `GET /api/v1/documents/{document_id}/evaluations/{evaluation_id}/trace` — Full Document -> Paragraph (`is_ocr`) -> `quote_verified` -> Retrieval Log -> Verbatim Regulatory Clause provenance trace
- `GET /api/v1/kb/ambiguities` — Open ambiguity & review log
- `POST /api/v1/kb/reindex` (`admin` role) — Recompute embeddings for all rules and paragraphs
