"""Regulatory Knowledge Base & Vector Database Retrieval APIs."""

from __future__ import annotations

import json
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ComplianceRule,
    Document,
    RegulatorySource,
    RetrievalLog,
    RuleAmbiguityLog,
    RuleApplicabilityCondition,
    RuleEvidenceMapping,
    User,
)
from app.security.auth import require_roles
from app.vectordb.vector_store import (
    index_all_rules,
    index_document_paragraphs,
    semantic_rule_search,
)

router = APIRouter(prefix="/api/v1/kb", tags=["Knowledge Base & Vector Search"])


class VectorRuleSearchRequest(BaseModel):
    query_text: str = Field(..., min_length=3, max_length=8000)
    industry_category: Optional[str] = None
    domain_codes: Optional[List[str]] = None
    document_type_name: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=25)
    mode: str = Field(default="hybrid", pattern="^(hybrid|dense|sparse)$")


@router.post("/rules/search")
def search_rules_vector(payload: VectorRuleSearchRequest, db: Session = Depends(get_db)):
    """Semantic + BM25 + RRF (k=60) hybrid search returning traceable rules and logging retrieval audit trail."""
    results = semantic_rule_search(
        db,
        query_text=payload.query_text,
        industry_category=payload.industry_category,
        domain_codes=payload.domain_codes,
        document_type_name=payload.document_type_name,
        top_k=payload.top_k,
        mode=payload.mode,
    )
    db.commit()
    return {
        "query_preview": payload.query_text[:120],
        "mode": payload.mode,
        "retrieval_log_id": results[0]["retrieval_log_id"] if results else None,
        "count": len(results),
        "results": [
            {k: v for k, v in r.items() if k != "rule_obj"}
            for r in results
        ],
    }


@router.get("/sources")
def list_regulatory_sources(db: Session = Depends(get_db)):
    sources = db.query(RegulatorySource).order_by(RegulatorySource.regulatory_source_id).all()
    return [
        {
            "regulatory_source_id": s.regulatory_source_id,
            "regulatory_authority": s.regulatory_authority,
            "official_title": s.official_title,
            "reference_no": s.reference_no,
            "issue_date": s.issue_date,
            "updated_as_on": s.updated_as_on,
            "effective_commencement": s.effective_commencement,
            "official_source_url": s.official_source_url,
            "current_status": s.current_status,
            "research_verification_status": s.research_verification_status,
        }
        for s in sources
    ]


@router.get("/rules/{rule_id}")
def get_rule_full_traceability(rule_id: str, db: Session = Depends(get_db)):
    rule = db.query(ComplianceRule).filter_by(rule_id=rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found")

    mappings = db.query(RuleEvidenceMapping).filter_by(rule_id=rule_id).all()
    applicability = db.query(RuleApplicabilityCondition).filter_by(rule_id=rule_id).all()
    ambiguities = db.query(RuleAmbiguityLog).filter(RuleAmbiguityLog.rule_or_source.contains(rule_id)).all()

    return {
        "rule": {
            "rule_id": rule.rule_id,
            "industry_category": rule.industry_category,
            "compliance_domain": rule.compliance_domain,
            "rule_description": rule.rule_description,
            "regulatory_authority": rule.regulatory_authority,
            "source_document": rule.source_document,
            "clause_reference": rule.clause_reference,
            "clause_text": rule.clause_text,
            "interpretation_note": rule.interpretation_note,
            "applicability_conditions": rule.applicability_conditions,
            "expected_evidence": rule.expected_evidence,
            "evaluation_type": rule.evaluation_type,
            "effective_date": rule.effective_date,
            "regulatory_source_id": rule.regulatory_source_id,
            "official_source_url": rule.official_source_url,
            "assessment_limitation": rule.assessment_limitation,
            "human_review_status": rule.human_review_status,
            "requirement_classification": rule.requirement_classification,
            "validation_date": rule.validation_date,
        },
        "evidence_mappings": [
            {
                "document_type_name": m.document_type_name,
                "document_catalogue_group": m.document_catalogue_group,
                "catalogue_status": m.catalogue_status,
                "expected_evidence": m.expected_evidence,
                "evidence_nature": m.evidence_nature,
            }
            for m in mappings
        ],
        "applicability_by_category": [
            {
                "industry_category": a.industry_category,
                "applicability_status": a.applicability_status,
                "how_it_applies": a.how_it_applies,
                "conditions_thresholds": a.conditions_thresholds,
            }
            for a in applicability
        ],
        "ambiguity_flags": [
            {
                "log_id": am.log_id,
                "issue_type": am.issue_type,
                "description": am.description,
                "clarification_needed": am.clarification_needed,
                "status": am.status,
            }
            for am in ambiguities
        ],
    }


@router.get("/ambiguities")
def list_ambiguity_log(status: Optional[str] = Query(default=None), db: Session = Depends(get_db)):
    q = db.query(RuleAmbiguityLog)
    if status:
        q = q.filter_by(status=status)
    rows = q.order_by(RuleAmbiguityLog.log_id).all()
    return [
        {
            "log_id": r.log_id,
            "rule_or_source": r.rule_or_source,
            "issue_type": r.issue_type,
            "description": r.description,
            "impact_on_dataset": r.impact_on_dataset,
            "clarification_needed": r.clarification_needed,
            "owner": r.owner,
            "status": r.status,
        }
        for r in rows
    ]


@router.post("/reindex")
def reindex_vector_database(
    _admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rules_cnt = index_all_rules(db, force=True)
    docs = db.query(Document).filter_by(is_deleted=False, processing_status="COMPLETED").all()
    paras_cnt = sum(index_document_paragraphs(db, d.document_id) for d in docs)
    db.commit()
    return {
        "status": "reindexed",
        "rules_indexed": rules_cnt,
        "paragraphs_indexed": paras_cnt,
    }


@router.get("/retrieval-logs")
def list_retrieval_logs(
    organization_id: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    _user: User = Depends(require_roles("admin", "reviewer")),
    db: Session = Depends(get_db),
):
    """Audit trail of hybrid vector/BM25 retrieval runs."""
    q = db.query(RetrievalLog)
    if organization_id:
        q = q.filter_by(organization_id=organization_id)
    rows = q.order_by(RetrievalLog.id.desc()).limit(limit).all()
    return [
        {
            "log_id": r.log_id,
            "organization_id": r.organization_id,
            "document_id": r.document_id,
            "operation": r.operation,
            "mode": r.mode,
            "query_sha256": r.query_sha256,
            "query_length": r.query_length,
            "filters": json.loads(r.filters_json or "{}"),
            "results": json.loads(r.results_json or "[]"),
            "dropped": json.loads(r.dropped_json or "[]"),
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
