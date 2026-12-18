# Integration Contracts — Ved Amte, Kathan Shethia & Ayush King Sahu

Sanjay's backend is built with **pluggable adapters** in `app/integrations/` so Phase 1 runs immediately end-to-end and seamlessly switches to teammate services as each module is delivered.

---

## 1. Handover with Ved Amte (Role 6 — Document Processing)
**Adapter File:** `app/integrations/processor_adapter.py`  
**How to plug in Ved's service:** Set `COMPLICHECK_PROCESSOR_SERVICE_URL=http://127.0.0.1:8001` in `.env` (or import Ved's Python function directly inside `extract_paragraphs_for_document()`).

**Expected HTTP Contract (`POST /process` multipart):**
- Request: `document_id` (form), `file` (PDF/DOCX/TXT)
- Response JSON:
  ```json
  {
    "document_id": "DOC-1234567890",
    "paragraphs": [
      {
        "paragraph_id": "DOC-1234567890-P001-S0001",
        "page_number": 1,
        "section_index": 1,
        "text": "Extracted paragraph text...",
        "char_count": 28
      }
    ]
  }
  ```

---

## 2. Handover with Kathan Shethia (Role 7 — Database & Vector DB)
**Config File:** `app/config.py` (`COMPLICHECK_DATABASE_URL`) & `app/models.py`  
**How to plug in Kathan's PostgreSQL + pgvector:**
1. Update `COMPLICHECK_DATABASE_URL=postgresql+psycopg2://<user>:<pass>@<host>:5432/complicheck`.
2. Ensure Kathan's validated rules dataset from Pratiksha replaces `COMPLICHECK_RULES_XLSX_PATH` and syncs into `compliance_rules`.
3. `compliance_rules`, `organizations`, `documents`, `document_domain_tags`, `document_paragraphs`, and `evaluation_results` match the normalized schema keys (`org_id`, `document_id`, `paragraph_id`, `rule_id`).

---

## 3. Handover with Ayush King Sahu (Role 8 — AI Classification & Evaluation)
**Adapter File:** `app/integrations/ai_adapter.py`  
**How to plug in Ayush's service:** Set `COMPLICHECK_AI_SERVICE_URL=http://127.0.0.1:8002` in `.env`.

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
