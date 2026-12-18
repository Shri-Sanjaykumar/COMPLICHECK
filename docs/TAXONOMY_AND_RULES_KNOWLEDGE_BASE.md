# Regulatory Taxonomy & Master Compliance Rules Knowledge Base

---

## 1. Industry Category, Domain & Document Classification Hierarchy
Implemented via `app/integrations/seed_loader.py` and exposed at `/api/v1/taxonomy/*`:

1. **4 Industry Categories & Subcategories:**
   - **NBFC:** `NBFC-ICC`, `NBFC-MFI`, `NBFC-Factor`, `NBFC-IFC / IDF`, `Deposit-taking NBFC`, `HFC`, `NBFC-P2P`, `NBFC-Account Aggregator`, `CIC`, `NOFHC`, `Type I NBFC`.
   - **Lending Companies:** `Consumer / Personal Lending`, `MSME / Business Lending`, `Vehicle Finance`, `Gold Loan`, `Microfinance`, `Housing Finance`, `Education Loan`, `Invoice Finance`, `Co-lending / Digital Lending`.
   - **BPO / BPM:** `Customer Support`, `Back-office Operations`, `Finance & Accounting`, `Collections / Recovery Support`, `KYC / Document Processing`, `Claims Processing`, `Analytics`.
   - **Fintech:** `Payments / PayTech (PA/PPI)`, `LendTech / LSP / DLA`, `WealthTech`, `InsurTech`, `Neobanking Interface`, `Fintech SaaS / TSP`, `RegTech`, `Account Aggregator`, `Remittance`.
2. **12 Compliance Domains & Document Catalogue Groups:**
   `GOV`, `HR`, `DPP`, `ITC`, `CMP`, `CRD`, `GRV`, `PAY`, `BPO`, `OUT`, `FIN`, `DOC`.
3. **5-Level Cascading Dropdown Hierarchy & Multi-Domain Tagging:**
   - Industry Category -> Subcategory -> Compliance Domain(s) -> Document Group -> Document Type (plus always-available `OTHER_ORG_SPECIFIC` and `GENERIC_UPLOAD` options).
   - Uploaded documents can be tagged across multiple compliance domains via `document_domain_tags` without duplicating physical files.

---

## 2. Regulatory Sources & Master Compliance Rules Dataset
**Bundled Validated Workbook:** `data/Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx` (Validated Baseline v1.1)

| Worksheet | Rows Loaded | Target Backend Table | Purpose |
|---|---|---|---|
| `Regulatory Source Register` | **36** official sources | `regulatory_sources` | Authorities, circular/reference numbers, effective dates, official URLs, verification status. |
| `Master Compliance Rules` | **113** structured rules | `compliance_rules` | Unique Rule IDs (`CR-{CATEGORY}-{DOMAIN}-{NNN}`), clause references, expected evidence, evaluation type, assessment limitations, human review flags. |
| `Evidence Document Mapping` | **257** rule x doc mappings | `rule_evidence_mappings` + `document_types` | Maps each Rule ID to expected document types & catalogue status. |
| `Applicability Conditions` | **452** rule x category pairs | `rule_applicability_conditions` | Explicit applicability status & thresholds per `(Rule ID, Industry Category)`. |
| `Ambiguity and Review Log` | **32** flagged items | `rule_ambiguity_logs` | Open overlaps/ambiguities (`AMB-001`..`AMB-032`) flagged for compliance reviewer verification. |
