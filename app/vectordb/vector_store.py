"""Kathan Shethia (Role 7): Vector Database Indexing & Hybrid Metadata + Semantic Rule Retrieval."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import (
    ComplianceRule,
    DocumentParagraph,
    ParagraphEmbedding,
    RuleApplicabilityCondition,
    RuleEmbedding,
    RuleEvidenceMapping,
)
from app.vectordb.embeddings import (
    EMBEDDING_DIM,
    EMBEDDING_MODEL_NAME,
    compute_embedding,
    cosine_similarity,
)

_DOMAIN_CODE_WORDS: Dict[str, List[str]] = {
    "GOV": ["governance"],
    "CMP": ["compliance", "audit"],
    "AUD": ["internal audit", "audit"],
    "CRD": ["credit", "lending", "recovery", "kyc", "digital lending"],
    "DLG": ["digital lending"],
    "CON": ["customer conduct", "fair practices"],
    "GRV": ["grievance"],
    "KYC": ["kyc", "aml"],
    "OUT": ["outsourcing", "vendor", "business continuity"],
    "ITC": ["cyber", "it"],
    "FRD": ["fraud"],
    "PAY": ["payment"],
    "DPP": ["privacy", "data privacy"],
    "HR": ["training", "hr"],
    "BPO": ["bpo", "outsourcing", "collections"],
    "REG": ["registration", "regulatory framework"],
}


def _build_rule_index_text(rule: ComplianceRule) -> str:
    return (
        f"{rule.rule_id} | {rule.compliance_domain} | {rule.rule_description} | "
        f"{rule.clause_reference or ''} | {rule.relevant_document_types or ''} | {rule.expected_evidence or ''}"
    )


def index_all_rules(db: Session, force: bool = False) -> int:
    """Generate and persist vector embeddings for all ComplianceRule rows."""
    rules = db.query(ComplianceRule).all()
    existing_ids = set()
    if not force:
        existing_ids = {r.rule_id for r in db.query(RuleEmbedding.rule_id).all()}

    indexed = 0
    for rule in rules:
        if not force and rule.rule_id in existing_ids:
            continue
        text = _build_rule_index_text(rule)
        vec = compute_embedding(text)
        row = db.query(RuleEmbedding).filter_by(rule_id=rule.rule_id).first()
        if row:
            row.vector_json = json.dumps(vec)
            row.indexed_text = text
            row.embedding_model = EMBEDDING_MODEL_NAME
            row.dimension = EMBEDDING_DIM
        else:
            db.add(
                RuleEmbedding(
                    rule_id=rule.rule_id,
                    embedding_model=EMBEDDING_MODEL_NAME,
                    dimension=EMBEDDING_DIM,
                    vector_json=json.dumps(vec),
                    indexed_text=text,
                )
            )
        indexed += 1
    db.flush()
    return indexed


def index_document_paragraphs(db: Session, document_id: str) -> int:
    """Embed extracted DocumentParagraphs into ParagraphEmbedding for semantic search."""
    paras = db.query(DocumentParagraph).filter_by(document_id=document_id).all()
    db.query(ParagraphEmbedding).filter_by(document_id=document_id).delete()
    count = 0
    for p in paras:
        vec = compute_embedding(p.redacted_text)
        db.add(
            ParagraphEmbedding(
                paragraph_id=p.paragraph_id,
                document_id=p.document_id,
                organization_id=p.organization_id,
                embedding_model=EMBEDDING_MODEL_NAME,
                dimension=EMBEDDING_DIM,
                vector_json=json.dumps(vec),
            )
        )
        count += 1
    db.flush()
    return count


def semantic_rule_search(
    db: Session,
    *,
    query_text: str,
    industry_category: Optional[str] = None,
    domain_codes: Optional[List[str]] = None,
    document_type_name: Optional[str] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Hybrid Metadata-Filtered + Vector-Similarity Rule Retrieval retaining Rule ID & source references."""
    if db.query(RuleEmbedding).count() == 0:
        index_all_rules(db)
        db.commit()

    query_vec = compute_embedding(query_text)
    query_tokens = set(re.findall(r"[a-z0-9]{3,}", (query_text or "").lower()))

    # Pre-fetch applicability statuses and evidence doc mappings if filters provided
    app_map: Dict[str, str] = {}
    if industry_category:
        cat_norm = industry_category.split("/")[0].strip().lower()
        for row in db.query(RuleApplicabilityCondition).all():
            if cat_norm in row.industry_category.lower():
                app_map[row.rule_id] = row.applicability_status

    doc_mapped_rules: set[str] = set()
    if document_type_name:
        dt_low = document_type_name.lower()
        for m in db.query(RuleEvidenceMapping).all():
            if dt_low in m.document_type_name.lower() or m.document_type_name.lower() in dt_low:
                doc_mapped_rules.add(m.rule_id)

    domain_keywords: List[str] = []
    for dc in (domain_codes or []):
        domain_keywords.extend(_DOMAIN_CODE_WORDS.get(dc.upper(), [dc.lower()]))

    rules_with_vecs = (
        db.query(ComplianceRule, RuleEmbedding)
        .join(RuleEmbedding, ComplianceRule.rule_id == RuleEmbedding.rule_id)
        .all()
    )

    scored: List[Dict[str, Any]] = []
    for rule, emb in rules_with_vecs:
        if industry_category:
            cat_key = industry_category.split("/")[0].strip().lower()
            r_cat = rule.industry_category.lower()
            cat_ok = (cat_key in r_cat) or ("all" in r_cat) or ("nbfc" in r_cat and "lending" in cat_key)
            if not cat_ok:
                continue

        if domain_keywords:
            r_dom = rule.compliance_domain.lower()
            if not any(kw in r_dom for kw in domain_keywords):
                continue

        rule_vec = json.loads(emb.vector_json)
        cos_sim = cosine_similarity(query_vec, rule_vec)

        # Mild lexical + document-type boost on top of dense cosine similarity
        rule_tokens = set(re.findall(r"[a-z0-9]{4,}", emb.indexed_text.lower()))
        lex_boost = 0.05 * min(4, len(query_tokens & rule_tokens))
        doc_boost = 0.10 if rule.rule_id in doc_mapped_rules else 0.0
        final_score = round(cos_sim + lex_boost + doc_boost, 4)

        scored.append(
            {
                "rule_id": rule.rule_id,
                "similarity_score": final_score,
                "vector_cosine": round(cos_sim, 4),
                "industry_category": rule.industry_category,
                "compliance_domain": rule.compliance_domain,
                "applicability_status": app_map.get(rule.rule_id, "Conditional/check"),
                "rule_description": rule.rule_description,
                "regulatory_authority": rule.regulatory_authority,
                "source_document": rule.source_document,
                "clause_reference": rule.clause_reference,
                "regulatory_source_id": rule.regulatory_source_id,
                "official_source_url": rule.official_source_url,
                "evaluation_type": rule.evaluation_type,
                "expected_evidence": rule.expected_evidence,
                "assessment_limitation": rule.assessment_limitation,
                "human_review_status": rule.human_review_status,
                "rule_obj": rule,
            }
        )

    scored.sort(key=lambda x: x["similarity_score"], reverse=True)
    return scored[:top_k]
