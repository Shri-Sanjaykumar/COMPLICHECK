"""Integration Adapter for AI Classification & Compliance Evaluation Services.

Priority order:
  1. External teammate HTTP AI service (when COMPLICHECK_AI_SERVICE_URL is configured;
     supports both /classify+/evaluate and /v1/audits/run contracts)
  2. Live OpenAI / ChatGPT JSON-grounded adapter using PII-redacted text
  3. Live Google Gemini JSON-grounded adapter using PII-redacted text
  4. Integrated Role-8 + Role-5 deterministic rule-grounded fallback (offline / no-key mode).
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ComplianceRule, Document, DocumentParagraph, DocumentType
from app.vectordb.vector_store import semantic_rule_search

_VALID_DOMAIN_CODES = {"GOV", "HR", "DPP", "ITC", "CMP", "CRD", "GRV", "BPO", "OUT", "PAY", "FIN", "DOC"}
_VALID_STATUSES = {"COMPLIANT", "NON_COMPLIANT", "INSUFFICIENT_EVIDENCE", "NEEDS_REVIEW"}
_VALID_FINDING_KINDS = {"COMPLIANT", "MISSING_DOCUMENT", "MISSING_INFORMATION", "NON_COMPLIANT", "UNCERTAIN"}

_ROLE8_DOMAIN_MAP: Dict[str, str] = {
    "data privacy": "DPP",
    "data security": "ITC",
    "information security": "ITC",
    "governance": "GOV",
    "risk management": "CMP",
    "third-party risk": "OUT",
    "record retention": "FIN",
    "grievance management": "GRV",
    "regulatory reporting": "CMP",
}

_ROLE8_CATEGORY_MAP: Dict[str, str] = {
    "nbfc": "NBFC",
    "lending company": "Lending Companies",
    "lending companies": "Lending Companies",
    "bpo": "BPO / BPM",
    "bpo / bpm": "BPO / BPM",
    "fintech": "Fintech",
}

_DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "DPP": ["privacy", "personal data", "consent", "dpdp", "data protection", "retention", "erasure", "data principal"],
    "ITC": ["cyber", "security", "incident", "cert-in", "mfa", "password", "encryption", "vapt", "backup", "access control", "iso 27001"],
    "CRD": ["loan", "credit", "borrower", "kfs", "key facts", "lsp", "cooling-off", "kyc", "cdd", "recovery", "repayment", "underwriting"],
    "GRV": ["grievance", "complaint", "ombudsman", "nodal officer", "escalation", "redressal"],
    "PAY": ["payment aggregator", "escrow", "settlement", "merchant", "ppi", "wallet", "chargeback", "upi"],
    "OUT": ["outsourcing", "vendor", "subcontractor", "bcp", "disaster recovery", "sla", "due diligence", "subprocessor"],
    "GOV": ["board", "director", "charter", "committee", "fit and proper", "kmp", "fiduciary"],
    "CMP": ["compliance", "cco", "internal audit", "rbia", "risk management", "supervisory report"],
    "HR": ["employee", "posh", "leave", "attendance", "hr", "disciplinary", "training"],
    "BPO": ["bpo", "call script", "quality assurance", "client operating", "call center"],
    "FIN": ["tax", "gst", "accounting", "statutory filing", "balance sheet", "audited"],
}

_BREACH_CUES = [
    re.compile(r"(?i)\b(?:without\s+(?:explicit\s+)?consent|may\s+share\s+without\s+consent|skip\s+(?:the\s+)?kfs|calls?\s+(?:till|until|after)\s+(?:9\s*pm|10\s*pm)|at\s+2[0-3]:\d{2}|without\s+police\s+verification|no\s+separate\s+grievance\s+officer|benami\s+account|auto[\-\s]increase|increased\s+automatically)\b"),
    re.compile(r"(?i)\b(?:repay\s+(?:to|into)\s+(?:our|the)?\s*(?:lsp|collection|pool|escrow)\s+account|upi\s+to\s+our\s+collection\s+account)\b"),
    re.compile(r"(?i)\b(?:no\s+kfs\s+(?:needed|required|provided)|kfs\s+will\s+be\s+sent\s+later|cooling[\-\s]off.*(?:refused|not\s+available|denied)|no\s+committee|exempted\s+from)\b"),
]


def _text_has_unnegated_breach(text: str) -> bool:
    for pat in _BREACH_CUES:
        for m in pat.finditer(text):
            prefix = text[max(0, m.start() - 35) : m.start()].lower()
            suffix = text[m.end() : min(len(text), m.end() + 35)].lower()
            # Restrict suffix check to the same clause/sentence
            suffix_clause = re.split(r"[.;\n]", suffix, maxsplit=1)[0]
            if any(neg in prefix for neg in ("no ", "not ", "never ", "prohibit", "forbid", "ban on ", "cannot ")):
                continue
            if any(neg in suffix_clause for neg in ("prohibit", "forbid", "not allowed", "not permitted", "never permitted", "barred", "banned")):
                continue
            return True
    return False


def _normalize_domain_list(raw_domains: List[Any], fallback_category: str = "DOC") -> List[str]:
    out: List[str] = []
    for item in raw_domains:
        val = str(item or "").strip()
        up = val.upper()
        if up in _VALID_DOMAIN_CODES:
            code = up
        else:
            code = _ROLE8_DOMAIN_MAP.get(val.lower(), "")
        if code and code not in out:
            out.append(code)
    return out[:3] or [fallback_category if fallback_category in _VALID_DOMAIN_CODES else "DOC"]


def _openai_chat_json(system_prompt: str, user_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Call OpenAI Chat Completions API safely with strict JSON output."""
    api_key = settings.resolved_openai_api_key
    if not api_key:
        raise RuntimeError("OpenAI API key is not configured.")
    url = settings.openai_base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": settings.openai_model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
    }
    try:
        with httpx.Client(timeout=60.0, trust_env=False) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=body,
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"OpenAI connection error: {type(exc).__name__}") from exc

    if resp.status_code >= 400:
        raise RuntimeError(f"OpenAI Chat API error ({resp.status_code}): {resp.text[:300]}")

    raw_content = resp.json()["choices"][0]["message"]["content"]
    return json.loads(raw_content)


def _gemini_chat_json(system_prompt: str, user_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Call Google Gemini generateContent JSON endpoint safely without extra SDK dependencies."""
    api_key = settings.resolved_gemini_api_key
    if not api_key:
        raise RuntimeError("Gemini API key is not configured.")
    model = settings.gemini_model.strip() or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload, ensure_ascii=False)}]}],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }
    try:
        with httpx.Client(timeout=60.0, trust_env=False) as client:
            resp = client.post(
                url,
                params={"key": api_key},
                headers={"Content-Type": "application/json"},
                json=body,
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Gemini connection error: {type(exc).__name__}") from exc

    if resp.status_code >= 400:
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")

    candidates = resp.json().get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
    raw_text = "".join(str(p.get("text") or "") for p in parts).strip()
    return json.loads(raw_text or "{}")


def _call_llm_json(system_prompt: str, user_payload: Dict[str, Any]) -> Dict[str, Any]:
    if settings.resolved_openai_api_key:
        return _openai_chat_json(system_prompt, user_payload)
    return _gemini_chat_json(system_prompt, user_payload)


def _call_external_audit_run(
    *,
    base_url: str,
    document: Document,
    paragraphs: List[DocumentParagraph],
    domain_codes: List[str] | None = None,
    available_doc_types: List[str] | None = None,
    top_k_rules: int = 5,
) -> Dict[str, Any]:
    """Call Role-8 FastAPI service contract: POST /v1/audits/run."""
    url = base_url.rstrip("/")
    if not url.endswith("/v1/audits/run"):
        url = url + "/v1/audits/run"

    domain_labels = domain_codes if domain_codes else None
    safe_paragraphs = paragraphs or []
    doc_text = "\n\n".join(p.redacted_text for p in safe_paragraphs) or document.title
    api_paragraphs = [
        {
            "paragraph_id": p.paragraph_id,
            "page_number": max(1, int(p.page_number or 1)),
            "text": p.redacted_text,
            "domain": document.primary_domain_code,
        }
        for p in safe_paragraphs
    ]
    if not api_paragraphs:
        api_paragraphs = [{"paragraph_id": f"{document.document_id}-P001-S0001", "page_number": 1, "text": document.title}]

    payload = {
        "audit_id": f"AUD-{document.document_id}",
        "document_id": document.document_id,
        "filename": document.original_filename,
        "document_text": doc_text[:20000],
        "metadata": {"title": document.title, "custom_description": document.custom_description or ""},
        "paragraphs": api_paragraphs,
        "industry_category_override": document.industry_category,
        "compliance_domains_override": domain_labels,
        "available_document_types": available_doc_types or [],
        "applicability_confirmed": document.applicability_status == "Applicable",
        "top_k": max(1, min(25, int(top_k_rules))),
    }
    with httpx.Client(timeout=60.0, trust_env=False) as client:
        resp = client.post(
            url,
            headers={"X-Organization-ID": document.organization_id, "Content-Type": "application/json"},
            json=payload,
        )
    resp.raise_for_status()
    return resp.json()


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


def _quote_contained(quote: str, text: str, redacted_text: str) -> bool:
    if not quote:
        return False
    norm_q = " ".join(quote.split()).lower()
    return norm_q in " ".join((text or "").split()).lower() or norm_q in " ".join((redacted_text or "").split()).lower()


def suggest_document_classification(
    *,
    document: Document,
    paragraphs: List[DocumentParagraph],
) -> Dict[str, Any]:
    """Part 1 Contract: Classify generic or untagged uploads without asserting legal applicability."""
    sample_text = "\n".join(p.redacted_text for p in paragraphs[:10])
    if settings.ai_service_url:
        base = settings.ai_service_url.rstrip("/")
        try:
            with httpx.Client(timeout=30.0, trust_env=False) as client:
                if base.endswith("/v1/audits/run"):
                    raw_audit = _call_external_audit_run(base_url=base, document=document, paragraphs=paragraphs[:10])
                else:
                    resp = client.post(
                        base + "/classify",
                        json={
                            "document_id": document.document_id,
                            "filename": document.original_filename,
                            "title": document.title,
                            "custom_description": document.custom_description,
                            "industry_category": document.industry_category,
                            "text": sample_text[:12000],
                        },
                    )
                    if resp.status_code in (404, 405):
                        raw_audit = _call_external_audit_run(base_url=base, document=document, paragraphs=paragraphs[:10])
                    else:
                        resp.raise_for_status()
                        return resp.json()

            cls = raw_audit.get("classification", {})
            raw_cats = cls.get("suggested_categories") or [document.industry_category]
            first_cat = str(raw_cats[0])
            mapped_cat = _ROLE8_CATEGORY_MAP.get(first_cat.lower(), document.industry_category if "generic" in first_cat.lower() else first_cat)
            mapped_doms = _normalize_domain_list(cls.get("suggested_compliance_domains") or [])
            doc_types = cls.get("suggested_document_types") or ["Organization-Specific Policy"]
            unc_signals = cls.get("uncertainty_signals") or []
            conf = float(cls.get("confidence", 0.6))
            return {
                "suggested_category": mapped_cat,
                "suggested_domains": mapped_doms,
                "suggested_doc_type": str(doc_types[0]),
                "confidence": round(conf, 2),
                "uncertainty_flag": bool(unc_signals) or conf < 0.65,
                "uncertainty_signals": unc_signals,
                "note": cls.get("applicability_disclaimer")
                or "AI classification suggestion only; confirm tags separately from regulatory applicability.",
            }
        except httpx.HTTPError as exc:
            raise RuntimeError(f"External AI classification service error: {exc}") from exc

    if settings.resolved_openai_api_key or settings.resolved_gemini_api_key:
        system_prompt = (
            "You are a regulatory document classification assistant for Indian financial/BPO/Fintech compliance. "
            "Classify the uploaded document ONLY into valid domain codes from: "
            "GOV, HR, DPP, ITC, CMP, CRD, GRV, BPO, OUT, PAY, FIN, DOC. "
            "Note: document classification is NOT proof of legal regulatory applicability. "
            "Return strict JSON with keys: "
            "suggested_category (string), suggested_domains (array of 1-3 codes), "
            "suggested_doc_type (string), confidence (float 0.0-1.0), "
            "uncertainty_flag (boolean), uncertainty_signals (array of short strings), note (string)."
        )
        out = _call_llm_json(
            system_prompt,
            {
                "industry_category": document.industry_category,
                "filename": document.original_filename,
                "title": document.title,
                "custom_description": document.custom_description or "",
                "redacted_excerpt": sample_text[:8000],
            },
        )
        doms = _normalize_domain_list(out.get("suggested_domains", []))
        conf = max(0.0, min(1.0, float(out.get("confidence", 0.5))))
        return {
            "suggested_category": str(out.get("suggested_category") or document.industry_category),
            "suggested_domains": doms,
            "suggested_doc_type": str(out.get("suggested_doc_type") or "Organization-Specific Policy")[:120],
            "confidence": round(conf, 2),
            "uncertainty_flag": bool(out.get("uncertainty_flag", conf < 0.65)),
            "uncertainty_signals": [str(s) for s in out.get("uncertainty_signals", [])],
            "note": str(out.get("note") or "LLM suggestion only; confirm tags separately from regulatory applicability."),
        }

    blob = f"{document.title} {document.custom_description or ''} {sample_text}".lower()
    word_count = len(sample_text.split())
    scores: List[Tuple[str, int]] = []
    for dom, kws in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in kws if re.search(r"\b" + re.escape(kw) + r"\b", blob))
        if hits > 0:
            scores.append((dom, hits))
    scores.sort(key=lambda x: x[1], reverse=True)

    uncertainty_signals: List[str] = []
    if word_count < 30:
        uncertainty_signals.append("short_or_fragmented_text")
    if not scores:
        uncertainty_signals.append("no_compliance_domain_match")
    if len(scores) > 2:
        uncertainty_signals.append("multi_domain_overlap")

    suggested_domains = [d for d, _ in scores[:3]] or ["DOC"]
    top_hits = scores[0][1] if scores else 0
    raw_conf = (0.45 + 0.12 * top_hits - 0.1 * len([s for s in uncertainty_signals if s != "multi_domain_overlap"])) if top_hits > 0 else 0.30
    confidence = max(0.15, min(0.92, raw_conf))
    uncertainty = bool(uncertainty_signals and confidence < 0.65) or not scores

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
        "uncertainty_signals": uncertainty_signals,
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


def _evaluate_paragraph_with_llm(
    *,
    document: Document,
    paragraph: DocumentParagraph,
    candidate_matches: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Evaluate a PII-redacted paragraph strictly against retrieved rules via OpenAI or Gemini."""
    top_candidates = candidate_matches[:3]
    cand_map = {m["rule_id"]: m for m in top_candidates}
    system_prompt = (
        "You are an Indian regulatory compliance auditor (RBI / DPDP / CERT-In / NPCI). "
        "Evaluate ONLY the provided PII-redacted paragraph against EACH candidate regulatory rule provided. "
        "Rules: "
        "1. Never invent rule_ids; use ONLY the exact rule_id values supplied. "
        "2. Do NOT assume regulatory applicability when classification/applicability is conditional/uncertain. "
        "3. Distinguish COMPLIANT, NON_COMPLIANT, INSUFFICIENT_EVIDENCE (missing document or missing info), and NEEDS_REVIEW. "
        "4. Assign finding_kind from COMPLIANT, MISSING_DOCUMENT, MISSING_INFORMATION, NON_COMPLIANT, UNCERTAIN. "
        "5. Extract evidence_quote as an EXACT verbatim substring from paragraph_redacted_text. "
        "Return strict JSON: {\"assessments\": [{\"rule_id\": str, \"compliance_status\": "
        "\"COMPLIANT\"|\"NON_COMPLIANT\"|\"INSUFFICIENT_EVIDENCE\"|\"NEEDS_REVIEW\", "
        "\"finding_kind\": \"COMPLIANT\"|\"MISSING_DOCUMENT\"|\"MISSING_INFORMATION\"|\"NON_COMPLIANT\"|\"UNCERTAIN\", "
        "\"explanation\": str, \"evidence_quote\": str, \"missing_items\": [str], "
        "\"review_reasons\": [str], \"confidence\": float, \"human_review_required\": bool}]}"
    )
    payload = {
        "industry_category": document.industry_category,
        "paragraph_id": paragraph.paragraph_id,
        "page_number": paragraph.page_number,
        "paragraph_redacted_text": paragraph.redacted_text,
        "candidate_rules": [
            {
                "rule_id": m["rule_id"],
                "compliance_domain": m["compliance_domain"],
                "applicability_status": m["applicability_status"],
                "clause_reference": m["clause_reference"],
                "clause_text": m.get("clause_text") or "",
                "rule_description": m["rule_description"],
                "evaluation_type": m.get("evaluation_type") or "",
                "expected_evidence": m.get("expected_evidence") or "",
                "assessment_limitation": m.get("assessment_limitation") or "",
                "requirement_classification": m.get("requirement_classification") or "",
                "human_review_status": m.get("human_review_status") or "",
            }
            for m in top_candidates
        ],
    }
    raw = _call_llm_json(system_prompt, payload)
    by_rule: Dict[str, Dict[str, Any]] = {}
    for item in raw.get("assessments", []):
        rid = str(item.get("rule_id", "")).strip()
        if rid in cand_map:
            by_rule[rid] = item

    out: List[Dict[str, Any]] = []
    for m in top_candidates:
        rule: ComplianceRule = m["rule_obj"]
        ai_item = by_rule.get(rule.rule_id, {})
        status_val = str(ai_item.get("compliance_status", "NEEDS_REVIEW")).upper().strip()
        if status_val not in _VALID_STATUSES:
            status_val = "NEEDS_REVIEW"

        kind_val = str(ai_item.get("finding_kind", "UNCERTAIN")).upper().strip()
        if kind_val not in _VALID_FINDING_KINDS:
            kind_val = "COMPLIANT" if status_val == "COMPLIANT" else ("NON_COMPLIANT" if status_val == "NON_COMPLIANT" else "UNCERTAIN")

        req_cls = (rule.requirement_classification or "").lower()
        rev_status = (rule.human_review_status or "").lower()
        review_reasons = [str(r) for r in (ai_item.get("review_reasons") or [])]
        if ("uncertain" in req_cls or "flagged" in req_cls or "flagged" in rev_status) and status_val == "COMPLIANT":
            status_val = "NEEDS_REVIEW"
            kind_val = "UNCERTAIN"
            if "rule_requires_additional_verification" not in review_reasons:
                review_reasons.append("rule_requires_additional_verification")

        quote = str(ai_item.get("evidence_quote") or "").strip()[:260]
        if _quote_contained(quote, paragraph.text, paragraph.redacted_text):
            quote_ok = True
        else:
            quote, quote_ok = _extract_verified_quote(paragraph.text, rule.rule_description)

        explanation = str(ai_item.get("explanation") or "").strip() or (
            f"Evaluated against {rule.rule_id} ({rule.clause_reference})."
        )
        review_req = bool(ai_item.get("human_review_required", status_val != "COMPLIANT")) or (status_val != "COMPLIANT")
        conf = round(max(0.0, min(1.0, float(ai_item.get("confidence", 0.78)))), 2)

        out.append(
            {
                "evaluation_id": f"EVL-{uuid.uuid4().hex[:10].upper()}",
                "paragraph_id": paragraph.paragraph_id,
                "page_number": paragraph.page_number,
                "rule_id": rule.rule_id,
                "compliance_status": status_val,
                "finding_kind": kind_val,
                "missing_items": [str(x) for x in (ai_item.get("missing_items") or [])],
                "review_reasons": review_reasons,
                "explanation": explanation,
                "source_reference": f"{rule.source_document} — {rule.clause_reference}",
                "official_source_url": rule.official_source_url,
                "retrieval_log_id": m.get("retrieval_log_id"),
                "evidence_quote": quote,
                "quote_verified": quote_ok,
                "confidence": conf,
                "human_review_required": review_req,
            }
        )
    return out


# Backward-compatible alias referenced by unit tests
_evaluate_paragraph_with_openai = _evaluate_paragraph_with_llm


def _collect_org_available_doc_types(db: Session, organization_id: str) -> List[str]:
    """Gather all non-deleted document types and titles uploaded across the organization corpus."""
    org_docs = db.query(Document).filter_by(organization_id=organization_id, is_deleted=False).all()
    type_ids = {d.document_type_id for d in org_docs if d.document_type_id}
    dt_names: Dict[str, str] = {}
    if type_ids:
        for dt in db.query(DocumentType).filter(DocumentType.doc_type_id.in_(type_ids)).all():
            dt_names[dt.doc_type_id] = dt.name
    names: List[str] = []
    for d in org_docs:
        for candidate in (dt_names.get(d.document_type_id or "", ""), d.title, d.original_filename):
            clean = (candidate or "").strip()
            if clean and clean not in names:
                names.append(clean)
    return names


def evaluate_document_paragraphs(
    db: Session,
    *,
    document: Document,
    paragraphs: List[DocumentParagraph],
    domain_codes: List[str],
    top_k_rules: int = 5,
) -> List[Dict[str, Any]]:
    """Part 2 & Part 3 Contract: Retrieve rules and emit traceable paragraph-level JSON findings."""
    available_doc_types = _collect_org_available_doc_types(db, document.organization_id)
    para_by_id = {p.paragraph_id: p for p in paragraphs}

    if settings.ai_service_url:
        base = settings.ai_service_url.rstrip("/")
        try:
            with httpx.Client(timeout=60.0, trust_env=False) as client:
                if base.endswith("/v1/audits/run"):
                    audit_res = _call_external_audit_run(
                        base_url=base,
                        document=document,
                        paragraphs=paragraphs,
                        domain_codes=domain_codes,
                        available_doc_types=available_doc_types,
                        top_k_rules=top_k_rules,
                    )
                    raw_findings = (audit_res.get("report") or {}).get("findings", [])
                else:
                    resp = client.post(
                        base + "/evaluate",
                        json={
                            "document_id": document.document_id,
                            "organization_id": document.organization_id,
                            "industry_category": document.industry_category,
                            "domains": domain_codes,
                            "available_document_types": available_doc_types,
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
                    if resp.status_code in (404, 405):
                        audit_res = _call_external_audit_run(
                            base_url=base,
                            document=document,
                            paragraphs=paragraphs,
                            domain_codes=domain_codes,
                            available_doc_types=available_doc_types,
                            top_k_rules=top_k_rules,
                        )
                        raw_findings = (audit_res.get("report") or {}).get("findings", [])
                    else:
                        resp.raise_for_status()
                        return resp.json().get("findings", [])

            normalized: List[Dict[str, Any]] = []
            for f in raw_findings:
                src_ref = f.get("source_reference")
                official_url = f.get("official_source_url")
                if isinstance(src_ref, dict):
                    official_url = official_url or src_ref.get("official_source_url") or None
                    src_doc = src_ref.get("source_document") or ""
                    clause = src_ref.get("clause_reference") or ""
                    src_ref_str = f"{src_doc} — {clause}".strip(" —") or "N/A"
                else:
                    src_ref_str = str(src_ref or "N/A")

                st_raw = str(f.get("compliance_status", "NEEDS_REVIEW")).upper()
                if st_raw == "PARTIAL":
                    st_raw = "INSUFFICIENT_EVIDENCE"
                elif st_raw == "NOT_APPLICABLE":
                    st_raw = "NEEDS_REVIEW"
                elif st_raw not in _VALID_STATUSES:
                    st_raw = "NEEDS_REVIEW"

                pid = str(f.get("paragraph_id") or (paragraphs[0].paragraph_id if paragraphs else ""))
                p_obj = para_by_id.get(pid)
                excerpt = str(f.get("evidence_quote") or f.get("evidence_excerpt") or "").strip()[:260]
                if p_obj and _quote_contained(excerpt, p_obj.text, p_obj.redacted_text):
                    qv = True
                elif p_obj and excerpt:
                    qv = False
                else:
                    qv = bool(f.get("quote_verified", f.get("evidence_validated", False)))

                normalized.append(
                    {
                        "evaluation_id": str(f.get("evaluation_id") or f"EVL-{uuid.uuid4().hex[:10].upper()}"),
                        "paragraph_id": pid,
                        "page_number": int(f.get("page_number", p_obj.page_number if p_obj else 1)),
                        "rule_id": str(f.get("rule_id") or "UNMAPPED"),
                        "compliance_status": st_raw,
                        "finding_kind": str(f.get("finding_kind", "UNCERTAIN")).upper(),
                        "missing_items": [str(x) for x in (f.get("missing_items") or [])],
                        "review_reasons": [str(x) for x in (f.get("review_reasons") or [])],
                        "explanation": str(f.get("explanation") or ""),
                        "source_reference": src_ref_str,
                        "official_source_url": official_url or None,
                        "retrieval_log_id": f.get("retrieval_log_id"),
                        "evidence_quote": excerpt,
                        "quote_verified": qv,
                        "confidence": float(f.get("confidence", 0.7)),
                        "human_review_required": bool(f.get("human_review_required", f.get("needs_human_review", False))),
                    }
                )
            return normalized
        except httpx.HTTPError as exc:
            raise RuntimeError(f"External AI evaluation service error: {exc}") from exc

    resolved_doc_type_name: Optional[str] = None
    if document.document_type_id:
        dt = db.query(DocumentType).filter_by(doc_type_id=document.document_type_id).first()
        resolved_doc_type_name = dt.name if dt else document.title

    use_llm = bool(settings.resolved_openai_api_key or settings.resolved_gemini_api_key)
    avail_lower = [a.lower() for a in available_doc_types]
    applicability_confirmed = document.applicability_status == "Applicable"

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
                    "finding_kind": "UNCERTAIN",
                    "missing_items": [],
                    "review_reasons": ["no_candidate_rules_retrieved"],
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

        if use_llm:
            findings.extend(
                _evaluate_paragraph_with_llm(
                    document=document,
                    paragraph=p,
                    candidate_matches=matches,
                )
            )
            continue

        has_breach = _text_has_unnegated_breach(p.redacted_text)
        p_tokens = set(re.findall(r"[a-z]{4,}", p.redacted_text.lower()))
        for m in matches[:3]:
            rule: ComplianceRule = m["rule_obj"]
            eq, qv = _extract_verified_quote(p.text, rule.rule_description)
            req_cls = (rule.requirement_classification or "").lower()
            rev_status = (rule.human_review_status or "").lower()
            review_reasons: List[str] = []
            missing_items: List[str] = []

            if not applicability_confirmed:
                review_reasons.append("applicability_not_confirmed")

            required_docs = [d.strip() for d in re.split(r"[;,]", rule.relevant_document_types or "") if d.strip()]
            missing_docs = [
                d for d in required_docs
                if avail_lower and not any(a in d.lower() or d.lower() in a for a in avail_lower)
            ]

            rule_tokens = {
                t for t in re.findall(r"[a-z]{4,}", (rule.rule_description or "").lower())
                if t not in {"must", "shall", "with", "from", "that", "this", "have", "been", "into", "their"}
            }
            overlap = len(rule_tokens & p_tokens)

            if has_breach:
                status_val = "NON_COMPLIANT"
                finding_kind = "NON_COMPLIANT"
                explanation = (
                    f"Paragraph contains language conflicting with {rule.rule_id} ({rule.clause_reference}): "
                    f"{rule.rule_description[:180]}"
                )
                review_req = True
                review_reasons.append("potential_non_compliance_conflict")
                conf = 0.86
            elif "uncertain" in req_cls or "flagged" in req_cls or "flagged" in rev_status:
                status_val = "NEEDS_REVIEW"
                finding_kind = "UNCERTAIN"
                explanation = (
                    f"Rule {rule.rule_id} is classified as '{rule.requirement_classification or 'Flagged for Verification'}' "
                    f"and requires human regulatory applicability review."
                )
                review_req = True
                review_reasons.append("rule_requires_additional_verification")
                conf = 0.72
            elif rule.evaluation_type == "Operational Evidence" or "Cannot be fully assessed" in (rule.assessment_limitation or ""):
                status_val = "INSUFFICIENT_EVIDENCE"
                finding_kind = "MISSING_DOCUMENT" if (required_docs and len(missing_docs) == len(required_docs)) else "MISSING_INFORMATION"
                missing_items = missing_docs if finding_kind == "MISSING_DOCUMENT" else (
                    [rule.expected_evidence] if rule.expected_evidence else ["Operational evidence required"]
                )
                review_reasons.append(
                    "missing_supporting_document" if finding_kind == "MISSING_DOCUMENT" else "missing_required_information"
                )
                explanation = (
                    f"Policy text alone cannot fully verify {rule.rule_id}. "
                    f"{rule.assessment_limitation or 'Operational evidence required.'}"
                )
                review_req = True
                conf = 0.78
            elif "pending review" in rev_status and len(p.redacted_text) < 40:
                status_val = "NEEDS_REVIEW"
                finding_kind = "UNCERTAIN"
                review_reasons.append("short_ambiguous_paragraph")
                explanation = f"Short/ambiguous paragraph relative to {rule.rule_id}; route for human reviewer verification."
                review_req = True
                conf = 0.65
            elif required_docs and len(missing_docs) == len(required_docs) and overlap < 2 and len(avail_lower) > 0 and document.upload_mode == "GENERIC":
                # Only treat as MISSING_DOCUMENT on generic unmapped sets with zero lexical alignment
                status_val = "INSUFFICIENT_EVIDENCE"
                finding_kind = "MISSING_DOCUMENT"
                missing_items = required_docs[:4]
                review_reasons.append("missing_supporting_document")
                explanation = (
                    f"Supporting document(s) mapped to {rule.rule_id} were not identified in the uploaded corpus "
                    f"({', '.join(missing_items)}); do not treat missing documents as confirmed non-compliance."
                )
                review_req = True
                conf = 0.62
            else:
                status_val = "COMPLIANT"
                finding_kind = "COMPLIANT"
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
                    "finding_kind": finding_kind,
                    "missing_items": missing_items,
                    "review_reasons": review_reasons,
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
