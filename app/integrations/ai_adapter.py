"""Integration Adapter for Ayush King Sahu's AI Classification & Evaluation Services (Role 8).

Supports:
  1. External HTTP AI service (when COMPLICHECK_AI_SERVICE_URL is set)
  2. Built-in rule-grounded local adapter (for Phase 1 end-to-end dev & testing before AI plug-in).
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ComplianceRule, Document, DocumentParagraph


_DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "DPP": ["privacy", "personal data", "consent", "dpdp", "data protection", "retention", "erasure"],
    "ITC": ["cyber", "security", "incident", "cert-in", "mfa", "password", "encryption", "vapt", "backup"],
    "CRD": ["loan", "credit", "borrower", "kfs", "key facts", "lsp", "cooling-off", "kyc", "cdd", "recovery", "repayment"],
    "GRV": ["grievance", "complaint", "ombudsman", "nodal officer", "escalation"],
    "PAY": ["payment aggregator", "escrow", "settlement", "merchant", "ppi", "wallet", "chargeback"],
    "OUT": ["outsourcing", "vendor", "subcontractor", "bcp", "disaster recovery", "sla", "due diligence"],
    "GOV": ["board", "director", "charter", "committee", "fit and proper", "kmp"],
    "CMP": ["compliance", "cco", "internal audit", "rbia", "risk management"],
    "HR": ["employee", "posh", "leave", "attendance", "hr", "disciplinary", "training"],
    "BPO": ["bpo", "call script", "quality assurance", "client operating"],
    "FIN": ["tax", "gst", "accounting", "statutory filing", "balance sheet"],
}

_BREACH_CUES = [
    re.compile(r"(?i)\b(?:without\s+(?:explicit\s+)?consent|no\s+kfs|skip\s+kfs|pool\s+account|lsp\s+escrow|after\s+7\s*pm|till\s+9\s*pm|without\s+police\s+verification|no\s+grievance\s+officer|benami|auto[\-\s]increase|increased\s+automatically)\b"),
]


def suggest_document_classification(
    *,
    document: Document,
    paragraphs: List[DocumentParagraph],
) -> Dict[str, Any]:
    """Part 1 Contract: Classify generic or untagged uploads without asserting legal applicability."""
    sample_text = "\n".join(p.redacted_text for p in paragraphs[:10])
    if settings.ai_service_url:
        resp = httpx.post(
            settings.ai_service_url.rstrip("/") + "/classify",
            json={
                "document_id": document.document_id,
                "filename": document.original_filename,
                "title": document.title,
                "custom_description": document.custom_description,
                "industry_category": document.industry_category,
                "text": sample_text[:12000],
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json()

    blob = f"{document.title} {document.custom_description or ''} {sample_text}".lower()
    scores: List[Tuple[str, int]] = []
    for dom, kws in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in blob)
        if hits > 0:
            scores.append((dom, hits))
    scores.sort(key=lambda x: x[1], reverse=True)

    suggested_domains = [d for d, _ in scores[:3]] or ["DOC"]
    top_hits = scores[0][1] if scores else 0
    confidence = min(0.92, 0.45 + 0.12 * top_hits) if top_hits > 0 else 0.35
    uncertainty = confidence < 0.65

    doc_type_map = {
        "DPP": "Data Protection & Privacy Policy",
        "ITC": "Information Security & Cyber Policy",
        "CRD": "Lending / Credit / KYC / Recovery Policy",
        "GRV": "Grievance Redressal Policy",
        "PAY": "Payment Operations / Settlement SOP",
        "OUT": "Outsourcing / Vendor Due Diligence Policy",
        "GOV": "Board / Governance Policy",
        "CMP": "Compliance & Internal Audit Policy",
        "HR": "Employee Handbook / HR Policy",
        "BPO": "BPO Client SLA & Process Manual",
        "FIN": "Finance / Statutory Filing Policy",
    }

    return {
        "suggested_category": document.industry_category,
        "suggested_domains": suggested_domains,
        "suggested_doc_type": doc_type_map.get(suggested_domains[0], "Organization-Specific Policy"),
        "confidence": round(confidence, 2),
        "uncertainty_flag": uncertainty,
        "note": "AI classification suggestion only; confirm tags separately from regulatory applicability.",
    }


def _match_rules_for_document(
    db: Session,
    *,
    industry_category: str,
    domain_codes: List[str],
    paragraph_text: str,
    top_k: int,
) -> List[ComplianceRule]:
    """Retrieve top-k candidate rules matching category + domains + paragraph keywords."""
    all_rules = db.query(ComplianceRule).all()
    cat_key = industry_category.split("/")[0].strip().lower()
    dom_names = {
        "GOV": "governance",
        "CMP": "compliance",
        "CRD": "credit",
        "DLG": "digital lending",
        "CON": "customer conduct",
        "GRV": "grievance",
        "KYC": "kyc",
        "OUT": "outsourcing",
        "ITC": "cyber",
        "FRD": "fraud",
        "PAY": "payment",
        "DPP": "privacy",
        "HR": "employee",
        "BPO": "bpo",
    }
    target_dom_words = [dom_names.get(c, c.lower()) for c in domain_codes]
    para_tokens = set(re.findall(r"[a-z]{4,}", paragraph_text.lower()))

    scored: List[Tuple[int, ComplianceRule]] = []
    for r in all_rules:
        r_cat = r.industry_category.lower()
        r_dom = r.compliance_domain.lower()
        # Category screening
        cat_match = (cat_key in r_cat) or ("all" in r_cat) or ("nbfc" in r_cat and "lending" in cat_key)
        dom_match = any(w in r_dom for w in target_dom_words) if target_dom_words else True
        if not (cat_match and dom_match):
            continue
        rule_tokens = set(re.findall(r"[a-z]{4,}", f"{r.rule_description} {r.expected_evidence or ''}".lower()))
        overlap = len(para_tokens & rule_tokens)
        scored.append((overlap, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored[:top_k]]


def evaluate_document_paragraphs(
    db: Session,
    *,
    document: Document,
    paragraphs: List[DocumentParagraph],
    domain_codes: List[str],
    top_k_rules: int = 5,
) -> List[Dict[str, Any]]:
    """Part 2 & Part 3 Contract: Retrieve rules and emit traceable paragraph-level JSON findings."""
    if settings.ai_service_url:
        resp = httpx.post(
            settings.ai_service_url.rstrip("/") + "/evaluate",
            json={
                "document_id": document.document_id,
                "organization_id": document.organization_id,
                "industry_category": document.industry_category,
                "domains": domain_codes,
                "top_k_rules": top_k_rules,
                "paragraphs": [
                    {
                        "paragraph_id": p.paragraph_id,
                        "page_number": p.page_number,
                        "text": p.redacted_text,
                    }
                    for p in paragraphs
                ],
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json().get("findings", [])

    findings: List[Dict[str, Any]] = []
    for p in paragraphs:
        rules = _match_rules_for_document(
            db,
            industry_category=document.industry_category,
            domain_codes=domain_codes,
            paragraph_text=p.redacted_text,
            top_k=top_k_rules,
        )
        if not rules:
            findings.append(
                {
                    "evaluation_id": f"EVL-{uuid.uuid4().hex[:10].upper()}",
                    "paragraph_id": p.paragraph_id,
                    "page_number": p.page_number,
                    "rule_id": "UNMAPPED",
                    "compliance_status": "INSUFFICIENT_EVIDENCE",
                    "explanation": (
                        "No directly applicable rule matched this paragraph under current category/domain tags; "
                        "do not treat missing mapping as a compliance failure."
                    ),
                    "source_reference": "N/A",
                    "official_source_url": None,
                    "confidence": 0.5,
                    "human_review_required": True,
                }
            )
            continue

        has_breach = any(pat.search(p.redacted_text) for pat in _BREACH_CUES)
        for rule in rules[:3]:
            if has_breach:
                status_val = "NON_COMPLIANT"
                explanation = (
                    f"Paragraph contains language conflicting with {rule.rule_id} ({rule.clause_reference}): "
                    f"{rule.rule_description[:180]}"
                )
                review_req = True
                conf = 0.86
            elif rule.evaluation_type == "Operational Evidence" or "Cannot be fully assessed" in (rule.assessment_limitation or ""):
                status_val = "INSUFFICIENT_EVIDENCE"
                explanation = (
                    f"Policy text alone cannot fully verify {rule.rule_id}. "
                    f"{rule.assessment_limitation or 'Operational evidence required.'}"
                )
                review_req = True
                conf = 0.78
            elif "Pending review" in (rule.human_review_status or "") and len(p.redacted_text) < 40:
                status_val = "NEEDS_REVIEW"
                explanation = f"Short/ambiguous paragraph relative to {rule.rule_id}; route for human reviewer verification."
                review_req = True
                conf = 0.65
            else:
                status_val = "COMPLIANT"
                explanation = (
                    f"Paragraph addresses controls aligned with {rule.rule_id} ({rule.clause_reference}); "
                    "no contradiction detected in extracted text."
                )
                review_req = False
                conf = 0.84

            findings.append(
                {
                    "evaluation_id": f"EVL-{uuid.uuid4().hex[:10].upper()}",
                    "paragraph_id": p.paragraph_id,
                    "page_number": p.page_number,
                    "rule_id": rule.rule_id,
                    "compliance_status": status_val,
                    "explanation": explanation,
                    "source_reference": f"{rule.source_document} — {rule.clause_reference}",
                    "official_source_url": rule.official_source_url,
                    "confidence": conf,
                    "human_review_required": review_req,
                }
            )

    return findings
