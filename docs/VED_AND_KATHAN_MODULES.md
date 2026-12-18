# Ved Amte (Role 6) & Kathan Shethia (Role 7) — Implemented Modules Guide

---

## 1. Ved Amte (Role 6 — Document Processing Module: `app/processing/`)
**Goal:** Convert uploaded PDF, DOCX, and UTF-8 TXT/MD documents into clean, page-preserved, uniquely identified paragraph records ready for classification, vector indexing, and compliance evaluation.

### Components
- **`app/processing/pipeline.py` (`process_document_file`):**
  - **PDF Extraction (`pypdf`):** Extracts text page-by-page, preserves exact `page_number`, detects password-protected PDFs (`EncryptedPDFError`) and malformed PDFs (`CorruptedDocumentError`).
  - **OCR Support (`app/processing/ocr.py`):** Automatically detects blank/image-only PDF pages (`len(text) < 15`) and invokes `pytesseract` + `pdf2image` if installed; raises a clear `ScannedPDFRequiresOCRError` if an entire scanned PDF cannot be read without OCR.
  - **DOCX Extraction (`python-docx`):** Extracts paragraphs with `Heading` style context plus table rows (`Table Extract`).
  - **PII Redaction Hook:** Generates `redacted_text` alongside `text` so raw Aadhaar/PAN/phone/email values never leak into AI prompts or vector embeddings.
- **`app/processing/segmenter.py` (`segment_text_into_paragraphs`):**
  - Detects headings (`Section X`, `Chapter X`, `Para X`, `Rule X`, numbered headings), preserves `heading_context`, splits oversized blocks (>1,500 chars) on sentence boundaries, and computes `char_count` and `word_count`.
  - Assigns deterministic `paragraph_id` (`{document_id}-P{page:03d}-S{section:04d}`).
- **API Integration:** Runs automatically on `/api/v1/documents/upload` (sync or `async_mode=true`) and can be re-triggered anytime via `POST /api/v1/documents/{document_id}/reprocess`.

---

## 2. Kathan Shethia (Role 7 — Database & Vector Database: `app/vectordb/` & `app/models.py`)
**Goal:** Store the complete relational taxonomy, master rules knowledge base, extracted paragraphs, and dense vector embeddings for semantic + metadata-filtered rule retrieval.

### Relational & Vector Tables (`app/models.py` + `db/postgres_schema.sql`)
- **Taxonomy & Organizations:** `organizations`, `users`, `industry_categories`, `compliance_domains`, `document_groups`, `document_types`
- **Documents & Findings:** `documents`, `document_domain_tags`, `document_paragraphs`, `evaluation_results`, `audit_logs`
- **Regulatory Knowledge Base:** `regulatory_sources` (36), `compliance_rules` (113), `rule_evidence_mappings` (257), `rule_applicability_conditions` (452), `rule_ambiguity_logs` (32)
- **Vector Storage:** `rule_embeddings`, `paragraph_embeddings` (256-dim dense vectors in `vector_json` for SQLite + `VECTOR(256)` `ivfflat` cosine indexes in `db/postgres_schema.sql` for PostgreSQL `pgvector`).

### Vector Embedding & Retrieval Engine
- **`app/vectordb/embeddings.py` (`compute_embedding`, `cosine_similarity`):**
  - Built-in zero-dependency **256-dim L2-normalized hybrid vectorizer** combining word unigrams, bigrams, and character 4-grams (supports regulatory terminology & morphological matching offline).
  - Supports external embedding models (OpenAI/SentenceTransformers) when `COMPLICHECK_EMBEDDING_URL` is configured.
- **`app/vectordb/vector_store.py` (`semantic_rule_search`, `index_all_rules`, `index_document_paragraphs`):**
  - Filters candidate rules by `industry_category`, `domain_codes`, and `document_type_name`.
  - Ranks candidates by dense cosine similarity + lexical/evidence-mapping signals, returning `Rule ID`, `similarity_score`, `applicability_status`, `source_document`, `clause_reference`, and `official_source_url`.

### Knowledge Base & Vector Search API (`/api/v1/kb`)
- `POST /api/v1/kb/rules/search` — Semantic + metadata hybrid rule search
- `GET /api/v1/kb/sources` — Full 36-source Regulatory Source Register
- `GET /api/v1/kb/rules/{rule_id}` — Full traceability (rule + applicability across 4 categories + mapped document types + ambiguity flags)
- `GET /api/v1/kb/ambiguities` — Open ambiguity & review log
- `POST /api/v1/kb/reindex` (`admin` role) — Recompute embeddings for all rules and paragraphs
