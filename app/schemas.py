"""Pydantic v2 Request & Response Schemas for CompliCheck Backend APIs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


IndustryCategoryLiteral = Literal["NBFC", "Lending Companies", "BPO / BPM", "Fintech"]
UserRoleLiteral = Literal["org_user", "reviewer", "admin"]
UploadModeLiteral = Literal["STRUCTURED", "GENERIC"]
ComplianceStatusLiteral = Literal["COMPLIANT", "NON_COMPLIANT", "INSUFFICIENT_EVIDENCE", "NEEDS_REVIEW"]


# --- Auth ---
class UserRegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=256)
    full_name: str = Field(..., min_length=2, max_length=256)
    password: str = Field(..., min_length=8, max_length=128)
    role: UserRoleLiteral = "org_user"
    organization_id: Optional[str] = None


class UserLoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: Dict[str, Any]


# --- Organizations ---
class OrganizationCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=256)
    slug: Optional[str] = Field(None, pattern=r"^[a-z0-9\-]{2,128}$")
    industry_category: IndustryCategoryLiteral
    subcategory: Optional[str] = None
    legal_entity_name: Optional[str] = None
    registration_number: Optional[str] = None
    selected_domains: List[str] = Field(default_factory=list)


class OrganizationUpdateRequest(BaseModel):
    name: Optional[str] = None
    industry_category: Optional[IndustryCategoryLiteral] = None
    subcategory: Optional[str] = None
    legal_entity_name: Optional[str] = None
    registration_number: Optional[str] = None
    selected_domains: Optional[List[str]] = None
    status: Optional[Literal["Active", "Inactive", "Pending"]] = None


class OrganizationOut(BaseModel):
    org_id: str
    name: str
    slug: str
    industry_category: str
    subcategory: Optional[str]
    legal_entity_name: Optional[str]
    registration_number: Optional[str]
    selected_domains: List[str]
    status: str
    created_at: datetime


# --- Documents & Classification ---
class DocumentTagsUpdateRequest(BaseModel):
    domain_codes: List[str] = Field(..., min_length=1)
    primary_domain_code: Optional[str] = None
    document_group_code: Optional[str] = None
    document_type_id: Optional[str] = None


class ClassificationConfirmRequest(BaseModel):
    confirmed_category: IndustryCategoryLiteral
    confirmed_domains: List[str] = Field(..., min_length=1)
    confirmed_doc_type: str = Field(..., min_length=2, max_length=128)
    confirmed_group_code: Optional[str] = None
    accept_ai_suggestion: bool = True
    reviewer_notes: Optional[str] = None


class EvaluateDocumentRequest(BaseModel):
    top_k_rules: int = Field(default=5, ge=1, le=20)
    domain_filter: Optional[List[str]] = None
    async_mode: bool = False


class OrchestrateDocumentRequest(BaseModel):
    reprocess: bool = False
    top_k_rules: int = Field(default=5, ge=1, le=20)
    domain_filter: Optional[List[str]] = None


class EvaluationReviewRequest(BaseModel):
    compliance_status: ComplianceStatusLiteral
    reviewer_notes: Optional[str] = None
    human_review_required: bool = False


class DocumentStatusOut(BaseModel):
    document_id: str
    organization_id: str
    upload_mode: str
    processing_status: str
    processing_error: Optional[str]
    section_count: int
    classification_status: str
    ai_suggested_category: Optional[str]
    ai_suggested_domains: List[str]
    ai_suggested_doc_type: Optional[str]
    ai_confidence: Optional[float]
    ai_uncertainty_flag: bool
    evaluation_status: str
    evaluation_error: Optional[str]
