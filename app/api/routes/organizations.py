"""Organization Registration, Profile Management & Dashboard Summary APIs."""

from __future__ import annotations

import json
import re
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Document, EvaluationResult, IndustryCategory, Organization, User
from app.schemas import OrganizationCreateRequest, OrganizationOut, OrganizationUpdateRequest
from app.security.auth import get_current_user
from app.security.tenant import enforce_org_access, write_audit_log

router = APIRouter(prefix="/api/v1/organizations", tags=["Organizations"])


def _to_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:100] or f"org-{uuid.uuid4().hex[:6]}"


def _serialize_org(org: Organization) -> OrganizationOut:
    return OrganizationOut(
        org_id=org.org_id,
        name=org.name,
        slug=org.slug,
        industry_category=org.industry_category,
        subcategory=org.subcategory,
        legal_entity_name=org.legal_entity_name,
        registration_number=org.registration_number,
        selected_domains=json.loads(org.selected_domains_json or "[]"),
        status=org.status,
        created_at=org.created_at,
    )


@router.post("", response_model=OrganizationOut, status_code=201)
def register_organization(
    payload: OrganizationCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role == "org_user" and user.organization_id:
        raise HTTPException(
            status_code=403,
            detail="This user is already bound to an organization. Only an admin can register additional organizations.",
        )

    slug = payload.slug or _to_slug(payload.name)
    if db.query(Organization).filter_by(slug=slug).first():
        raise HTTPException(status_code=409, detail=f"Organization slug '{slug}' already exists")

    domains = payload.selected_domains
    if not domains:
        cat = db.query(IndustryCategory).filter_by(code=payload.industry_category).first()
        if cat:
            domains = json.loads(cat.default_domains_json or "[]")

    org = Organization(
        org_id=f"ORG-{uuid.uuid4().hex[:8].upper()}",
        name=payload.name.strip(),
        slug=slug,
        industry_category=payload.industry_category,
        subcategory=payload.subcategory,
        legal_entity_name=payload.legal_entity_name or payload.name.strip(),
        registration_number=payload.registration_number,
        selected_domains_json=json.dumps(domains),
        status="Active",
    )
    db.add(org)
    db.flush()

    # Bind registering org_user to this org if they don't already belong to one
    if user.role == "org_user" and not user.organization_id:
        user.organization_id = org.org_id

    write_audit_log(
        db,
        action="ORGANIZATION_REGISTERED",
        resource_type="Organization",
        resource_id=org.org_id,
        user=user,
        organization_id=org.org_id,
        details={"category": org.industry_category, "slug": org.slug},
    )
    db.commit()
    db.refresh(org)
    return _serialize_org(org)


@router.get("", response_model=List[OrganizationOut])
def list_organizations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Organization)
    if user.role == "org_user":
        if not user.organization_id:
            return []
        q = q.filter_by(org_id=user.organization_id)
    orgs = q.order_by(Organization.created_at.desc()).all()
    return [_serialize_org(o) for o in orgs]


@router.get("/{org_id}", response_model=OrganizationOut)
def get_organization(
    org_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_org_access(db, user=user, target_org_id=org_id, resource_type="Organization", resource_id=org_id)
    org = db.query(Organization).filter_by(org_id=org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return _serialize_org(org)


@router.patch("/{org_id}", response_model=OrganizationOut)
def update_organization(
    org_id: str,
    payload: OrganizationUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_org_access(db, user=user, target_org_id=org_id, resource_type="Organization", resource_id=org_id)
    org = db.query(Organization).filter_by(org_id=org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    if payload.name is not None:
        org.name = payload.name.strip()
    if payload.industry_category is not None:
        org.industry_category = payload.industry_category
    if payload.subcategory is not None:
        org.subcategory = payload.subcategory
    if payload.legal_entity_name is not None:
        org.legal_entity_name = payload.legal_entity_name
    if payload.registration_number is not None:
        org.registration_number = payload.registration_number
    if payload.selected_domains is not None:
        org.selected_domains_json = json.dumps(payload.selected_domains)
    if payload.status is not None:
        org.status = payload.status

    write_audit_log(
        db,
        action="ORGANIZATION_UPDATED",
        resource_type="Organization",
        resource_id=org_id,
        user=user,
        organization_id=org_id,
    )
    db.commit()
    db.refresh(org)
    return _serialize_org(org)


@router.get("/{org_id}/dashboard")
def get_organization_dashboard(
    org_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Aggregated compliance counts & recent uploads for the Frontend Dashboard screen."""
    enforce_org_access(db, user=user, target_org_id=org_id, resource_type="OrganizationDashboard", resource_id=org_id)
    org = db.query(Organization).filter_by(org_id=org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    docs = db.query(Document).filter_by(organization_id=org_id, is_deleted=False).all()
    evals = db.query(EvaluationResult).filter_by(organization_id=org_id).all()

    eval_counts = {
        "COMPLIANT": sum(1 for e in evals if e.compliance_status == "COMPLIANT"),
        "NON_COMPLIANT": sum(1 for e in evals if e.compliance_status == "NON_COMPLIANT"),
        "INSUFFICIENT_EVIDENCE": sum(1 for e in evals if e.compliance_status == "INSUFFICIENT_EVIDENCE"),
        "NEEDS_REVIEW": sum(1 for e in evals if e.compliance_status == "NEEDS_REVIEW"),
    }

    return {
        "organization": _serialize_org(org),
        "documents_total": len(docs),
        "documents_processed": sum(1 for d in docs if d.processing_status == "COMPLETED"),
        "documents_failed": sum(1 for d in docs if d.processing_status == "FAILED"),
        "documents_pending_classification_review": sum(
            1 for d in docs if d.classification_status == "AI_SUGGESTED_NEEDS_CONFIRMATION"
        ),
        "evaluation_findings_summary": eval_counts,
        "recent_uploads": [
            {
                "document_id": d.document_id,
                "title": d.title,
                "original_filename": d.original_filename,
                "upload_mode": d.upload_mode,
                "primary_domain_code": d.primary_domain_code,
                "processing_status": d.processing_status,
                "evaluation_status": d.evaluation_status,
                "file_size_bytes": d.file_size_bytes,
                "created_at": d.created_at.isoformat(),
            }
            for d in sorted(docs, key=lambda x: x.created_at, reverse=True)[:10]
        ],
    }
