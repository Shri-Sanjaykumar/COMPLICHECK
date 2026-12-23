"""Seed 4-Category / 12-Domain / Document-Type Taxonomy Hierarchy & 113 Master Compliance Rules."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Set

import openpyxl
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    ComplianceDomain,
    ComplianceRule,
    DocumentGroup,
    DocumentType,
    IndustryCategory,
    RegulatorySource,
    RuleAmbiguityLog,
    RuleApplicabilityCondition,
    RuleEvidenceMapping,
)
from app.vectordb.vector_store import index_all_rules

# 4 Industry Categories + Subcategories
_INDUSTRY_CATEGORIES = [
    {
        "code": "NBFC",
        "name": "NBFC",
        "subcategories": [
            "NBFC-ICC", "NBFC-MFI", "NBFC-Factor", "NBFC-IFC / IDF", "Deposit-taking NBFC",
            "HFC", "NBFC-P2P", "NBFC-Account Aggregator", "CIC", "NOFHC", "Type I NBFC",
        ],
        "default_domains": ["GOV", "CMP", "AUD", "CRD", "DLG", "CON", "GRV", "KYC", "OUT", "ITC", "FRD", "DPP", "HR", "FIN"],
        "applicability_note": "Confirm RBI Certificate of Registration, NBFC type, deposit-taking status, and SBR layer (Base/Middle/Upper).",
    },
    {
        "code": "Lending Companies",
        "name": "Lending Companies",
        "subcategories": [
            "Consumer / Personal Lending", "MSME / Business Lending", "Vehicle Finance",
            "Gold Loan", "Microfinance", "Housing Finance", "Education Loan",
            "Invoice Finance", "Co-lending / Digital Lending",
        ],
        "default_domains": ["GOV", "CRD", "DLG", "CON", "GRV", "KYC", "OUT", "ITC", "DPP", "HR", "FIN"],
        "applicability_note": "Confirm whether the lender is an RBI-registered NBFC, bank, own-funds lender, or LSP/DLA.",
    },
    {
        "code": "BPO / BPM",
        "name": "BPO / BPM",
        "subcategories": [
            "Customer Support", "Back-office Operations", "Finance & Accounting",
            "Collections / Recovery Support", "KYC / Document Processing", "Claims Processing", "Analytics",
        ],
        "default_domains": ["BPO", "OUT", "DPP", "ITC", "HR", "GRV", "FIN"],
        "applicability_note": "A BPO is not automatically RBI-regulated; RBI/client obligations flow down via RE outsourcing contracts.",
    },
    {
        "code": "Fintech",
        "name": "Fintech",
        "subcategories": [
            "Payments / PayTech (PA/PPI)", "LendTech / LSP / DLA", "WealthTech",
            "InsurTech", "Neobanking Interface", "Fintech SaaS / TSP", "RegTech", "Account Aggregator", "Remittance",
        ],
        "default_domains": ["PAY", "DLG", "DPP", "ITC", "KYC", "FRD", "GRV", "OUT", "HR", "FIN"],
        "applicability_note": "'Fintech' is a business label, not a single licence. Classify by exact authorised activity (PA/PPI, LSP, TSP, SEBI/IRDAI).",
    },
]

# 12 Document Groups / Compliance Domains mapped cleanly to Domain Codes
_DOMAINS_AND_GROUPS = [
    ("GOV", "Governance & Organisation", "Governance & organisation", "Board/committee charters, org chart, delegation of authority, governance policy, code of conduct.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("HR", "Employee & HR", "Employee & HR", "Employee handbook, HR policy, recruitment/onboarding, leave/attendance, POSH, disciplinary & training records.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("DPP", "Data Protection & Privacy", "Data protection & privacy", "Privacy policy, data protection policy, data inventory, consent/notice templates, retention & breach response.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("ITC", "IT, Cyber & Information Security", "IT, cyber & information security", "InfoSec policy, access control, MFA standard, incident response, VAPT, backup/DR, asset register.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("CMP", "Risk, Audit & Compliance", "Risk & compliance", "Compliance policy, obligation register, risk management policy, RBIA charter/plan, compliance testing.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("CRD", "Lending & Credit Operations", "Lending & credit operations", "Credit policy, underwriting manual, loan approval matrix, KYC/CDD SOP, loan servicing, collections/recovery.", ["NBFC", "Lending Companies", "Fintech"]),
    ("GRV", "Customer & Grievance", "Customer & grievance", "Customer service policy, grievance redressal, escalation matrix, complaint register, Fair Practices Code.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("PAY", "Payments & Fintech Operations", "Payments & fintech operations", "Payment operations SOP, settlement/reconciliation, merchant onboarding, chargeback/refund, PPI manual.", ["Fintech", "Lending Companies"]),
    ("BPO", "BPO & Service Delivery", "BPO / service delivery", "SLA, client operating procedure, process manual, QA checklist, call monitoring script, subcontractor register.", ["BPO / BPM"]),
    ("OUT", "Business Continuity & Vendor / Outsourcing", "Business continuity & vendor", "BCP, disaster recovery plan, vendor due-diligence checklist, outsourcing policy, third-party risk assessment.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("FIN", "Finance, Tax & Corporate", "Finance, tax & corporate", "Accounting policy, financial control SOP, tax calendar, statutory filing tracker, record-retention schedule.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
    ("DOC", "User & System Documentation", "User & system documentation", "User manual, administrator guide, product/API documentation, workflow guide, release/change log, FAQs.", ["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
]

_CORE_DOC_TYPES = [
    ("DOC-GOV-01", "Board / Committee Charters", "Governance & organisation", "GOV", ["CMP"], "Defines Board/RMC/ACB accountability and oversight."),
    ("DOC-GOV-02", "Governance Policy & Code of Conduct", "Governance & organisation", "GOV", ["HR", "CMP"], "Sets governance standards, fit-and-proper policy, and conflict-of-interest rules."),
    ("DOC-HR-01", "Employee Handbook & HR Policy", "Employee & HR", "HR", ["GOV"], "Sets employment practices, leave, POSH, and workplace conduct."),
    ("DOC-HR-02", "POSH & Training Records", "Employee & HR", "HR", ["GOV", "BPO"], "Workplace harassment policy and mandatory compliance training logs."),
    ("DOC-DPP-01", "Data Protection & Privacy Policy", "Data protection & privacy", "DPP", ["ITC", "HR", "GRV", "OUT"], "Controls personal data collection, consent, sharing, retention, and deletion."),
    ("DOC-DPP-02", "Consent & Privacy Notice Templates", "Data protection & privacy", "DPP", ["CRD", "PAY"], "DPDP itemised consent and notice disclosures."),
    ("DOC-ITC-01", "Information Security & Access Control Policy", "IT, cyber & information security", "ITC", ["DPP", "OUT"], "Protects ICT systems, MFA, encryption, and access control."),
    ("DOC-ITC-02", "Cyber Incident Response Plan (CERT-In)", "IT, cyber & information security", "ITC", ["DPP", "CMP"], "6-hour CERT-In incident reporting, POC details, and 180-day log retention."),
    ("DOC-CMP-01", "Compliance Policy & Obligation Register", "Risk & compliance", "CMP", ["GOV"], "CCO role, compliance testing, and regulatory obligation register."),
    ("DOC-CMP-02", "Internal Audit Charter / RBIA Plan", "Risk & compliance", "CMP", ["GOV", "ITC"], "Risk-Based Internal Audit plan and audit reports."),
    ("DOC-CRD-01", "Credit & Underwriting Policy", "Lending & credit operations", "CRD", ["CMP", "GRV"], "Borrower economic profile, credit limit controls, and loan approval matrix."),
    ("DOC-CRD-02", "Digital Lending & KFS SOP", "Lending & credit operations", "CRD", ["GRV", "DPP", "OUT"], "LSP due diligence, KFS delivery, cooling-off exit, and direct disbursal/repayment."),
    ("DOC-CRD-03", "KYC / AML & CDD Policy", "Lending & credit operations", "CRD", ["CMP", "PAY"], "Customer Acceptance Policy, CIP, CDD, and FIU-IND reporting."),
    ("DOC-CRD-04", "Collections & Recovery Policy / Script", "Lending & credit operations", "CRD", ["GRV", "BPO", "OUT"], "Recovery agent verification, assignment notice, and 08:00-19:00 calling rules."),
    ("DOC-GRV-01", "Grievance Redressal Policy & Escalation Matrix", "Customer & grievance", "GRV", ["CRD", "PAY", "BPO"], "Nodal grievance officer details, SLA timelines, and RBI Ombudsman linkage."),
    ("DOC-PAY-01", "Payment Aggregator / Settlement SOP", "Payments & fintech operations", "PAY", ["ITC", "CRD"], "Escrow/settlement reconciliation, merchant onboarding, and refund/chargeback SOP."),
    ("DOC-BPO-01", "Client SLA & Process Operating Manual", "BPO / service delivery", "BPO", ["OUT", "GRV"], "Defines outsourced client scope, QA checklist, and subcontractor register."),
    ("DOC-OUT-01", "Outsourcing Policy & Vendor Due Diligence", "Business continuity & vendor", "OUT", ["ITC", "DPP", "BPO"], "RE-LSP / IT outsourcing contracts, BCP/DR plan, and exit strategy."),
    ("DOC-FIN-01", "Statutory Filing Tracker & Retention Schedule", "Finance, tax & corporate", "FIN", ["CMP", "GOV"], "MCA/RBI/GST/Income-tax filings and record-retention schedule."),
    ("DOC-SYS-01", "User Manual / Product & API Documentation", "User & system documentation", "DOC", ["ITC", "GRV"], "Product workflow guide, admin guide, and customer FAQs."),
    ("OTHER_ORG_SPECIFIC", "Other / Organization-Specific Document", "User & system documentation", "DOC", ["GOV", "CMP"], "Organization-specific document not listed in standard templates."),
    ("GENERIC_UPLOAD", "Generic / Unlisted Document (AI Classification)", "User & system documentation", "DOC", [], "Generic upload option; AI suggests category, domains, and document type for user confirmation."),
]

_GROUP_NAME_TO_DOMAIN = {g_name.lower(): code for code, _n, g_name, _d, _c in _DOMAINS_AND_GROUPS}


def _slug_id(prefix: str, text: str) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "_", text.upper()).strip("_")
    return f"{prefix}-{slug[:48]}"


def seed_taxonomy_and_rules(db: Session) -> Dict[str, int]:
    """Idempotently seed categories, 12 domains, document types, and 113 Master Compliance Rules."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(982451)"))

    stats = {
        "categories": 0,
        "domains": 0,
        "groups": 0,
        "doc_types": 0,
        "sources": 0,
        "rules": 0,
        "evidence_mappings": 0,
        "applicability_conditions": 0,
        "ambiguity_logs": 0,
        "rules_indexed": 0,
    }

    for cat in _INDUSTRY_CATEGORIES:
        if not db.query(IndustryCategory).filter_by(code=cat["code"]).first():
            db.add(
                IndustryCategory(
                    code=cat["code"],
                    name=cat["name"],
                    subcategories_json=json.dumps(cat["subcategories"]),
                    default_domains_json=json.dumps(cat["default_domains"]),
                    applicability_note=cat["applicability_note"],
                )
            )
            stats["categories"] += 1

    for code, name, group_name, desc, cats in _DOMAINS_AND_GROUPS:
        if not db.query(ComplianceDomain).filter_by(code=code).first():
            db.add(
                ComplianceDomain(
                    code=code,
                    name=name,
                    description=desc,
                    applicable_categories_json=json.dumps(cats),
                    is_common=code != "BPO" and code != "PAY",
                )
            )
            stats["domains"] += 1
        grp_code = _slug_id("GRP", group_name)
        if not db.query(DocumentGroup).filter_by(group_code=grp_code).first():
            db.add(
                DocumentGroup(
                    group_code=grp_code,
                    name=group_name,
                    domain_code=code,
                    description=desc,
                )
            )
            stats["groups"] += 1

    seen_doc_names: Set[str] = set()
    for dt_id, name, group_name, dom_code, cross, desc in _CORE_DOC_TYPES:
        seen_doc_names.add(name.lower())
        if not db.query(DocumentType).filter_by(doc_type_id=dt_id).first():
            db.add(
                DocumentType(
                    doc_type_id=dt_id,
                    name=name,
                    group_code=_slug_id("GRP", group_name),
                    primary_domain_code=dom_code,
                    cross_domain_codes_json=json.dumps(cross),
                    applicable_categories_json=json.dumps(["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
                    description=desc,
                    catalogue_status="Proposed – generic" if dt_id not in {"OTHER_ORG_SPECIFIC", "GENERIC_UPLOAD"} else "Generic / Custom",
                    is_generic_option=dt_id in {"OTHER_ORG_SPECIFIC", "GENERIC_UPLOAD"},
                )
            )
            stats["doc_types"] += 1

    # Load Master Compliance Rules + Evidence Document Types from Excel if present
    xlsx_path = Path(settings.rules_xlsx_path)
    if xlsx_path.exists():
        wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)

        if "Regulatory Source Register" in wb.sheetnames:
            ws_src = wb["Regulatory Source Register"]
            rows_src = [r for r in ws_src.iter_rows(values_only=True) if any(v is not None for v in r)]
            h_src = [str(h).strip() if h is not None else "" for h in rows_src[0]]
            for r in rows_src[1:]:
                d = {h_src[i]: (str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(len(h_src))}
                sid = d.get("Regulatory Source ID", "")
                if not sid or db.query(RegulatorySource).filter_by(regulatory_source_id=sid).first():
                    continue
                db.add(
                    RegulatorySource(
                        regulatory_source_id=sid,
                        regulatory_authority=d.get("Regulatory Authority", ""),
                        official_title=d.get("Official Title", ""),
                        reference_no=d.get("Reference No.", ""),
                        issue_date=d.get("Issue Date", ""),
                        updated_as_on=d.get("Updated As On", ""),
                        effective_commencement=d.get("Effective / Commencement", ""),
                        official_source_url=d.get("Official Source URL", ""),
                        current_status=d.get("Current Status", ""),
                        research_verification_status=d.get("Research Verification Status", ""),
                    )
                )
                stats["sources"] += 1

        clause_map: Dict[str, Dict[str, str]] = {}
        if "Clause Extraction" in wb.sheetnames:
            ws_ce = wb["Clause Extraction"]
            rows_ce = [r for r in ws_ce.iter_rows(values_only=True) if any(v is not None for v in r)]
            h_ce = [str(h).strip() if h is not None else "" for h in rows_ce[0]]
            for r in rows_ce[1:]:
                d = {h_ce[i]: (str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(len(h_ce))}
                rid = d.get("Rule ID", "")
                if rid:
                    clause_map[rid] = {
                        "clause_text": d.get("Original Clause Text (verbatim from official source)", ""),
                        "interpretation_note": d.get("Interpretation / Applicability Note", ""),
                    }

        if "Master Compliance Rules" in wb.sheetnames:
            ws = wb["Master Compliance Rules"]
            rows = [r for r in ws.iter_rows(values_only=True) if any(v is not None for v in r)]
            headers = [str(h).strip() if h is not None else "" for h in rows[0]]
            for r in rows[1:]:
                d = {headers[i]: (str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(len(headers))}
                rid = d.get("Rule ID", "")
                if not rid:
                    continue
                ce = clause_map.get(rid, {})
                existing_rule = db.query(ComplianceRule).filter_by(rule_id=rid).first()
                if existing_rule:
                    existing_rule.human_review_status = d.get("Human Review Status", "")
                    existing_rule.requirement_classification = d.get("Requirement Classification", "")
                    existing_rule.validation_date = d.get("Validation Date", "")
                    existing_rule.effective_date = d.get("Effective Date", "")
                    existing_rule.research_verification_status = d.get("Research Verification Status", "")
                    existing_rule.assessment_limitation = d.get("Assessment Limitation", "")
                    if ce.get("clause_text"):
                        existing_rule.clause_text = ce["clause_text"]
                    if ce.get("interpretation_note"):
                        existing_rule.interpretation_note = ce["interpretation_note"]
                    continue
                db.add(
                    ComplianceRule(
                        rule_id=rid,
                        industry_category=d.get("Industry Category", ""),
                        compliance_domain=d.get("Compliance Domain", ""),
                        rule_description=d.get("Rule Description", ""),
                        regulatory_authority=d.get("Regulatory Authority", ""),
                        source_document=d.get("Source Document", ""),
                        clause_reference=d.get("Clause/Reference", ""),
                        clause_text=ce.get("clause_text", ""),
                        interpretation_note=ce.get("interpretation_note", ""),
                        applicability_conditions=d.get("Applicability Conditions", ""),
                        relevant_document_types=d.get("Relevant Document Types", ""),
                        expected_evidence=d.get("Expected Evidence", ""),
                        evaluation_type=d.get("Evaluation Type", ""),
                        effective_date=d.get("Effective Date", ""),
                        regulatory_source_id=d.get("Regulatory Source ID", ""),
                        official_source_url=d.get("Official Source URL", ""),
                        research_verification_status=d.get("Research Verification Status", ""),
                        assessment_limitation=d.get("Assessment Limitation", ""),
                        human_review_status=d.get("Human Review Status", ""),
                        requirement_classification=d.get("Requirement Classification", ""),
                        validation_date=d.get("Validation Date", ""),
                    )
                )
                stats["rules"] += 1

        if "Evidence Document Mapping" in wb.sheetnames:
            ws2 = wb["Evidence Document Mapping"]
            rows2 = [r for r in ws2.iter_rows(values_only=True) if any(v is not None for v in r)]
            for r in rows2[1:]:
                doc_name = str(r[2]).strip() if len(r) > 2 and r[2] else ""
                grp_name = str(r[3]).strip() if len(r) > 3 and r[3] else "User & system documentation"
                cat_status = str(r[4]).strip() if len(r) > 4 and r[4] else "Reference identified"
                if not doc_name or doc_name.lower() in seen_doc_names:
                    continue
                seen_doc_names.add(doc_name.lower())
                dt_id = _slug_id("DT", doc_name)
                if db.query(DocumentType).filter_by(doc_type_id=dt_id).first():
                    continue
                dom_code = _GROUP_NAME_TO_DOMAIN.get(grp_name.lower(), "CMP")
                db.add(
                    DocumentType(
                        doc_type_id=dt_id,
                        name=doc_name,
                        group_code=_slug_id("GRP", grp_name),
                        primary_domain_code=dom_code,
                        cross_domain_codes_json=json.dumps([]),
                        applicable_categories_json=json.dumps(["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]),
                        description=f"Evidence document mapped in Master Compliance Rules ({grp_name}).",
                        catalogue_status=cat_status,
                        is_generic_option=False,
                    )
                )
                stats["doc_types"] += 1
                if db.query(ComplianceRule).filter_by(rule_id=str(r[0]).strip()).first():
                    db.add(
                        RuleEvidenceMapping(
                            rule_id=str(r[0]).strip(),
                            compliance_domain=str(r[1]).strip() if len(r) > 1 and r[1] else "",
                            document_type_name=doc_name,
                            document_catalogue_group=grp_name,
                            catalogue_status=cat_status,
                            expected_evidence=str(r[5]).strip() if len(r) > 5 and r[5] else "",
                            evaluation_type=str(r[6]).strip() if len(r) > 6 and r[6] else "",
                            evidence_nature=str(r[7]).strip() if len(r) > 7 and r[7] else "",
                        )
                    )
                    stats["evidence_mappings"] += 1

        if "Evidence Document Mapping" in wb.sheetnames and db.query(RuleEvidenceMapping).count() == 0:
            ws_em = wb["Evidence Document Mapping"]
            rows_em = [r for r in ws_em.iter_rows(values_only=True) if any(v is not None for v in r)]
            for r in rows_em[1:]:
                rid = str(r[0]).strip() if len(r) > 0 and r[0] else ""
                if rid and db.query(ComplianceRule).filter_by(rule_id=rid).first():
                    db.add(
                        RuleEvidenceMapping(
                            rule_id=rid,
                            compliance_domain=str(r[1]).strip() if len(r) > 1 and r[1] else "",
                            document_type_name=str(r[2]).strip() if len(r) > 2 and r[2] else "",
                            document_catalogue_group=str(r[3]).strip() if len(r) > 3 and r[3] else "",
                            catalogue_status=str(r[4]).strip() if len(r) > 4 and r[4] else "",
                            expected_evidence=str(r[5]).strip() if len(r) > 5 and r[5] else "",
                            evaluation_type=str(r[6]).strip() if len(r) > 6 and r[6] else "",
                            evidence_nature=str(r[7]).strip() if len(r) > 7 and r[7] else "",
                        )
                    )
                    stats["evidence_mappings"] += 1

        if "Applicability Conditions" in wb.sheetnames and db.query(RuleApplicabilityCondition).count() == 0:
            ws_ac = wb["Applicability Conditions"]
            rows_ac = [r for r in ws_ac.iter_rows(values_only=True) if any(v is not None for v in r)]
            h_ac = [str(h).strip() if h is not None else "" for h in rows_ac[0]]
            for r in rows_ac[1:]:
                d = {h_ac[i]: (str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(len(h_ac))}
                rid = d.get("Rule ID", "")
                if rid and db.query(ComplianceRule).filter_by(rule_id=rid).first():
                    db.add(
                        RuleApplicabilityCondition(
                            rule_id=rid,
                            industry_category=d.get("Industry Category", ""),
                            applicability_status=d.get("Applicability Status", ""),
                            how_it_applies=d.get("How It Applies", ""),
                            conditions_thresholds=d.get("Conditions / Thresholds", ""),
                            source_basis_clause=d.get("Source Basis (Clause)", ""),
                            regulatory_source_id=d.get("Regulatory Source ID", ""),
                        )
                    )
                    stats["applicability_conditions"] += 1

        if "Ambiguity and Review Log" in wb.sheetnames:
            ws_am = wb["Ambiguity and Review Log"]
            rows_am = [r for r in ws_am.iter_rows(values_only=True) if any(v is not None for v in r)]
            h_am = [str(h).strip() if h is not None else "" for h in rows_am[0]]
            for r in rows_am[1:]:
                d = {h_am[i]: (str(r[i]).strip() if i < len(r) and r[i] is not None else "") for i in range(len(h_am))}
                lid = d.get("Log ID", "")
                if not lid or db.query(RuleAmbiguityLog).filter_by(log_id=lid).first():
                    continue
                db.add(
                    RuleAmbiguityLog(
                        log_id=lid,
                        rule_or_source=d.get("Rule ID / Source", ""),
                        issue_type=d.get("Issue Type", ""),
                        description=d.get("Description", ""),
                        impact_on_dataset=d.get("Impact on Dataset", ""),
                        clarification_needed=d.get("Clarification / Action Needed", ""),
                        owner=d.get("Owner", ""),
                        status=d.get("Status", ""),
                        date_raised=d.get("Date Raised", ""),
                    )
                )
                stats["ambiguity_logs"] += 1
        wb.close()

    db.flush()
    stats["rules_indexed"] = index_all_rules(db)
    db.commit()
    return stats
