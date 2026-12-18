# Khushi Verma & Pratiksha Kumari — Research Deliverables Summary & Backend Mapping

---

## 1. Khushi Verma (Role 1 — Category, Domain & Document Classification Research)
**Source File:** `main/kushi/Category, Domain and Document Classification Research.docx`

### What Khushi Delivered
1. **4 Industry Categories + Subcategories:**
   - **NBFC:** `NBFC-ICC`, `NBFC-MFI`, `NBFC-Factor`, `NBFC-IFC / IDF`, `Deposit-taking NBFC`, `HFC`, `NBFC-P2P`, `NBFC-Account Aggregator`, `CIC`, `NOFHC`, `Type I NBFC`.
   - **Lending Companies:** `Consumer / Personal`, `MSME / Business`, `Vehicle`, `Gold`, `Microfinance`, `Housing`, `Education`, `Invoice Finance`, `Co-lending / Digital Lending`.
   - **BPO / BPM:** `Customer Support`, `Back-office Operations`, `Finance & Accounting`, `Collections / Recovery Support`, `KYC / Document Processing`, `Claims Processing`, `Analytics`.
   - **Fintech:** `Payments / PayTech (PA/PPI)`, `LendTech / LSP / DLA`, `WealthTech`, `InsurTech`, `Neobanking Interface`, `Fintech SaaS / TSP`, `RegTech`, `Account Aggregator`, `Remittance`.
2. **12 Document Catalogue Groups / Domains:**
   - Governance & organisation (`GOV`)
   - Employee & HR (`HR`)
   - Data protection & privacy (`DPP`)
   - IT, cyber & information security (`ITC`)
   - Risk & compliance (`CMP`)
   - Lending & credit operations (`CRD`)
   - Customer & grievance (`GRV`)
   - Payments & fintech operations (`PAY`)
   - BPO / service delivery (`BPO`)
   - Business continuity & vendor (`OUT`)
   - Finance, tax & corporate (`FIN`)
   - User & system documentation (`DOC`)
3. **5-Level Cascading Dropdown Hierarchy & Cross-Domain Rules:**
   - Level 1: Industry Category $\rightarrow$ Level 2: Subcategory $\rightarrow$ Level 3: Compliance Domain(s) (multi-select) $\rightarrow$ Level 4: Document Group $\rightarrow$ Level 5: Document Type + `OTHER_ORG_SPECIFIC` / `GENERIC_UPLOAD`.
   - **Key Rule:** One uploaded file can carry multiple domain tags without duplicating files (`document_domain_tags`).
4. **5 Applicability Status Labels:** `Proposed – generic`, `Reference identified`, `Verified applicable`, `Conditional / check`, `Not assessed`.

---

## 2. Saishree, Sunidhi & Pratiksha (Roles 2, 3 & 4 — Regulatory Sources & Master Compliance Rules)
**Source Files:**
- `main/kushi/Regulatory Source and applicability Research.docx` (Saishree Reddy)
- `main/pratiksha/Master_Compliance_Rules_Dataset_v1.0.xlsx` (Sunidhi Tanwar $\rightarrow$ Pratiksha Kumari validation)

### Exact Dataset Contents Imported into Backend (`app/integrations/seed_loader.py`)
| Worksheet | Rows Loaded | Target Backend Table | Purpose |
|---|---|---|---|
| `Regulatory Source Register` | **36** official sources | `regulatory_sources` | Authorities, circular/reference numbers, effective dates, official URLs, verification status (`FW-*`, `GV-*`, `CR-*`, `DL-*`, `KY-*`, `OS-*`, `IT-*`, `PY-*`, `DP-*`). |
| `Master Compliance Rules` | **113** structured rules | `compliance_rules` | Unique Rule IDs (`CR-{CATEGORY}-{DOMAIN}-{NNN}`), clause references, expected evidence, evaluation type (`Policy Content` / `Operational Evidence` / `Both`), assessment limitations, and human review flags. |
| `Evidence Document Mapping` | **257** rule $\times$ doc mappings | `rule_evidence_mappings` + `document_types` | Maps each Rule ID to expected document types & catalogue status (`In catalogue` vs `Added – not in catalogue`). |
| `Applicability Conditions` | **452** rule $\times$ category pairs | `rule_applicability_conditions` | Explicit applicability status & thresholds per `(Rule ID, Industry Category)` across `NBFC`, `Lending Company`, `BPO/BPM`, `Fintech`. |
| `Ambiguity and Review Log` | **32** flagged items | `rule_ambiguity_logs` | Open overlaps/ambiguities (`AMB-001`..`AMB-032`) requiring reviewer confirmation. |

> **Important Note from Pratiksha/Sunidhi:** `Master_Compliance_Rules_Dataset_v1.0.xlsx` is currently `DRAFT – submitted for review` (rules marked `Pending review`). Once Pratiksha signs off the final validated workbook, simply point `COMPLICHECK_RULES_XLSX_PATH` to it and call `POST /api/v1/kb/reindex`.
