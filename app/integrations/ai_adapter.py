"""Integration Adapter for AI Classification & Compliance Evaluation Services.

Supports:
  1. External HTTP AI service (when COMPLICHECK_AI_SERVICE_URL is set)
  2. Built-in rule-grounded local adapter (for standalone execution & testing).
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ComplianceRule, Document, DocumentParagraph, DocumentType
from app.vectordb.vector_store import semantic_rule_search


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
    re.compile(r"(?i)\b(?:without\s+(?:explicit\s+)?consent|skip\s+(?:the\s+)?kfs|calls?\s+(?:till|until|after)\s+(?:9\s*pm|10\s*pm)|at\s+2[0-3]:\d{2}|without\s+police\s+verification|no\s+separate\s+grievance\s+officer|benami\s+account|auto[\-\s]increase|increased\s+automatically)\b"),
    re.compile(r"(?i)\b(?:repay\s+(?:to|into)\s+(?:our|the)?\s*(?:lsp|collection|pool|escrow)\s+account|upi\s+to\s+our\s+collection\s+account)\b"),
    re.compile(r"(?i)\b(?:no\s+kfs\s+(?:needed|required|provided)|kfs\s+will\s+be\s+sent\s+later|cooling[\-\s]off.*(?:refused|not\s+available|denied))\b"),
]


def _text_has_unnegated_breach(text: str) -> bool:
    for pat in _BREACH_CUES:
        for m in pat.finditer(text):
            prefix = text[max(0, m.start() - 25) : m.start()].lower()
            if any(neg in prefix for neg in ("no ", "not ", "never ", "prohibit", "forbid")):
                continue
            return True
    return False


def suggest_document_classification(
    *,
    document: Document,
    paragraphs: List[DocumentParagraph],
) -> Dict[str, Any]:
    """Part 1 Contract: Classify generic or untagged uploads without asserting legal applicability."""
    sample_text = "\n".join(p.redacted_text for p in paragraphs[:10])
    if settings.ai_service_url:
        try:
            with httpx.Client(timeout=30.0, trust_env=False) as client:
                resp = client.post(
                    settings.ai_service_url.rstrip("/") + "/classify",
                    json={
                        "document_id": document.document_id,
                        "filename": document.original_filename,
                        "title": document.title,
                        "custom_description": document.custom_description,
                        "industry_category": document.industry_category,
                        "text": sample_text[:12000],
                    },
                )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise RuntimeError(f"External AI classification service error: {exc}") from exc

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
    organization_id: Optional[str],
    document_id: Optional[str],
    industry_category: str,
    domain_codes: List[str],
    paragraph_text: str,
    document_type_name: Optional[str],
    top_k: int,
) -> List[Dict[str, Any]]:
    """Delegate rule retrieval to the Hybrid Vector + BM25 + RRF engine."""
    return semantic_rule_search(
        db,
        query_text=paragraph_text,
        industry_category=industry_category,
        domain_codes=domain_codes,
        document_type_name=document_type_name,
        top_k=top_k,
        organization_id=organization_id,
        document_id=document_id,
        log_retrieval=True,
    )


def _extract_verified_quote(paragraph_text: str, rule_description: str, max_len: int = 260) -> tuple[str, bool]:
    """Select the most relevant verbatim sentence/excerpt from paragraph text and verify containment."""
    raw = (paragraph_text or "").strip()
    if not raw:
        return "", False
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if s.strip()]
    if not sentences:
        quote = raw[:max_len]
        return quote, (quote in raw)
    rule_words = set(re.findall(r"[a-z0-9]{4,}", (rule_description or "").lower()))
    best = max(
        sentences,
        key=lambda s: len(set(re.findall(r"[a-z0-9]{4,}", s.lower())) & rule_words),
    )
    quote = best[:max_len]
    return quote, (quote in raw)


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
        try:
            with httpx.Client(timeout=60.0, trust_env=False) as client:
                resp = client.post(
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
                )
            resp.raise_for_status()
            return resp.json().get("findings", [])
        except httpx.HTTPError as exc:
            raise RuntimeError(f"External AI evaluation service error: {exc}") from exc

    resolved_doc_type_name: Optional[str] = None
    if document.document_type_id:
        dt = db.query(DocumentType).filter_by(doc_type_id=document.document_type_id).first()
        resolved_doc_type_name = dt.name if dt else document.title

    findings: List[Dict[str, Any]] = []
    for p in paragraphs:
        matches = _match_rules_for_document(
            db,
            organization_id=document.organization_id,
            document_id=document.document_id,
            industry_category=document.industry_category,
            domain_codes=domain_codes,
            paragraph_text=p.redacted_text,
            document_type_name=resolved_doc_type_name,
            top_k=top_k_rules,
        )
        if not matches:
            eq, qv = _extract_verified_quote(p.text, "")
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
                    "retrieval_log_id": None,
                    "evidence_quote": eq,
                    "quote_verified": qv,
                    "confidence": 0.5,
                    "human_review_required": True,
                }
            )
            continue

        has_breach = _text_has_unnegated_breach(p.redacted_text)
        for m in matches[:3]:
            rule = m["rule_obj"]
            eq, qv = _extract_verified_quote(p.text, rule.rule_description)
            req_cls = (rule.requirement_classification or "").lower()
            rev_status = (rule.human_review_status or "").lower()
            if has_breach:
                status_val = "NON_COMPLIANT"
                explanation = (
                    f"Paragraph contains language conflicting with {rule.rule_id} ({rule.clause_reference}): "
                    f"{rule.rule_description[:180]}"
                )
                review_req = True
                conf = 0.86
            elif "uncertain" in req_cls or "flagged" in req_cls or "flagged" in rev_status:
                status_val = "NEEDS_REVIEW"
                explanation = (
                    f"Rule {rule.rule_id} is classified as '{rule.requirement_classification or 'Flagged for Verification'}' "
                    f"and requires human regulatory applicability review."
                )
                review_req = True
                conf = 0.72
            elif rule.evaluation_type == "Operational Evidence" or "Cannot be fully assessed" in (rule.assessment_limitation or ""):
                status_val = "INSUFFICIENT_EVIDENCE"
                explanation = (
                    f"Policy text alone cannot fully verify {rule.rule_id}. "
                    f"{rule.assessment_limitation or 'Operational evidence required.'}"
                )
                review_req = True
                conf = 0.78
            elif "pending review" in rev_status and len(p.redacted_text) < 40:
                status_val = "NEEDS_REVIEW"
                explanation = f"Short/ambiguous paragraph relative to {rule.rule_id}; route for human reviewer verification."
                review_req = True
                conf = 0.65
            else:
                status_val = "COMPLIANT"
                explanation = (
                    f"Paragraph addresses controls aligned with {rule.rule_id} ({rule.clause_reference}) "
                    f"[vector similarity {m['similarity_score']}]; no contradiction detected."
                )
                review_req = False
                conf = min(0.95, max(0.75, round(0.72 + m["similarity_score"] * 0.25, 2)))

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
                    "retrieval_log_id": m.get("retrieval_log_id"),
                    "evidence_quote": eq,
                    "quote_verified": qv,
                    "confidence": conf,
                    "human_review_required": review_req,
                }
            )

    return findings
