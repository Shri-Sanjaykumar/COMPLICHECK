"""Industry Category, Compliance Domain, Hierarchical Document Dropdown & Master Rules APIs."""

from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ComplianceDomain,
    ComplianceRule,
    DocumentGroup,
    DocumentType,
    IndustryCategory,
)

router = APIRouter(prefix="/api/v1/taxonomy", tags=["Taxonomy & Master Rules"])


@router.get("/categories")
def list_categories(db: Session = Depends(get_db)):
    cats = db.query(IndustryCategory).order_by(IndustryCategory.id).all()
    return [
        {
            "code": c.code,
            "name": c.name,
            "subcategories": json.loads(c.subcategories_json or "[]"),
            "default_domains": json.loads(c.default_domains_json or "[]"),
            "applicability_note": c.applicability_note,
        }
        for c in cats
    ]


@router.get("/domains")
def list_domains(
    category: Optional[str] = Query(default=None, description="Filter domains by Industry Category"),
    db: Session = Depends(get_db),
):
    domains = db.query(ComplianceDomain).order_by(ComplianceDomain.id).all()
    out = []
    for d in domains:
        cats = json.loads(d.applicable_categories_json or "[]")
        if category and category not in cats:
            continue
        out.append(
            {
                "code": d.code,
                "name": d.name,
                "description": d.description,
                "applicable_categories": cats,
                "is_common": d.is_common,
            }
        )
    return out


@router.get("/document-hierarchy")
def get_document_hierarchy(
    category: Optional[str] = Query(default=None),
    domain: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """5-Level cascading dropdown structure for the Frontend Client (always includes Generic / Other options)."""
    groups = db.query(DocumentGroup).order_by(DocumentGroup.id).all()
    doc_types = db.query(DocumentType).order_by(DocumentType.is_generic_option, DocumentType.name).all()

    group_map = {g.group_code: g for g in groups}
    grouped: dict[str, dict] = {}

    for dt in doc_types:
        cats = json.loads(dt.applicable_categories_json or "[]")
        cross = json.loads(dt.cross_domain_codes_json or "[]")
        all_doms = {dt.primary_domain_code, *cross}

        if not dt.is_generic_option:
            if category and category not in cats:
                continue
            if domain and domain not in all_doms:
                continue
            if search and search.lower() not in dt.name.lower():
                continue

        grp = group_map.get(dt.group_code)
        grp_name = grp.name if grp else "Other"
        if dt.group_code not in grouped:
            grouped[dt.group_code] = {
                "group_code": dt.group_code,
                "group_name": grp_name,
                "domain_code": grp.domain_code if grp else dt.primary_domain_code,
                "document_types": [],
            }
        grouped[dt.group_code]["document_types"].append(
            {
                "doc_type_id": dt.doc_type_id,
                "name": dt.name,
                "primary_domain_code": dt.primary_domain_code,
                "cross_domain_codes": cross,
                "catalogue_status": dt.catalogue_status,
                "is_generic_option": dt.is_generic_option,
                "description": dt.description,
            }
        )

    return {
        "filters": {"category": category, "domain": domain, "search": search},
        "groups": list(grouped.values()),
    }


@router.get("/document-types/{doc_type_id}")
def get_document_type_detail(doc_type_id: str, db: Session = Depends(get_db)):
    dt = db.query(DocumentType).filter_by(doc_type_id=doc_type_id).first()
    if not dt:
        raise HTTPException(status_code=404, detail="Document type not found")
    return {
        "doc_type_id": dt.doc_type_id,
        "name": dt.name,
        "group_code": dt.group_code,
        "primary_domain_code": dt.primary_domain_code,
        "cross_domain_codes": json.loads(dt.cross_domain_codes_json or "[]"),
        "applicable_categories": json.loads(dt.applicable_categories_json or "[]"),
        "description": dt.description,
        "catalogue_status": dt.catalogue_status,
        "is_generic_option": dt.is_generic_option,
    }


_TAXONOMY_DOMAIN_MAP = {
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
    "HR": ["training", "hr", "employee"],
    "BPO": ["bpo", "outsourcing", "collections"],
    "REG": ["registration", "regulatory framework"],
}


@router.get("/rules")
def list_master_rules(
    category: Optional[str] = None,
    domain: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    rules = db.query(ComplianceRule).order_by(ComplianceRule.rule_id).all()
    dom_terms = _TAXONOMY_DOMAIN_MAP.get(domain.upper(), [domain.lower()]) if domain else []
    filtered = []
    for r in rules:
        if category and category.lower() not in r.industry_category.lower():
            continue
        if dom_terms and not any(t in r.compliance_domain.lower() for t in dom_terms):
            continue
        filtered.append(
            {
                "rule_id": r.rule_id,
                "industry_category": r.industry_category,
                "compliance_domain": r.compliance_domain,
                "rule_description": r.rule_description,
                "regulatory_authority": r.regulatory_authority,
                "source_document": r.source_document,
                "clause_reference": r.clause_reference,
                "evaluation_type": r.evaluation_type,
                "effective_date": r.effective_date,
                "official_source_url": r.official_source_url,
                "human_review_status": r.human_review_status,
                "requirement_classification": r.requirement_classification,
                "validation_date": r.validation_date,
            }
        )
    return {"total": len(filtered), "rules": filtered[:limit]}
