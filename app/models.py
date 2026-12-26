"""SQLAlchemy 2.0 ORM Models for CompliCheck Backend & Regulatory Knowledge Base."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    org_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    industry_category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # NBFC | Lending Companies | BPO / BPM | Fintech
    subcategory: Mapped[Optional[str]] = mapped_column(String(128))
    legal_entity_name: Mapped[Optional[str]] = mapped_column(String(256))
    registration_number: Mapped[Optional[str]] = mapped_column(String(128))
    selected_domains_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(32), default="Active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    documents: Mapped[list["Document"]] = relationship(back_populates="organization", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(256), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="org_user")  # org_user | reviewer | admin
    organization_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="SET NULL"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ==============================================================================
# MASTER TAXONOMY (Industry Category -> Compliance Domain -> Document Group -> Document Type)
# ==============================================================================


class IndustryCategory(Base):
    __tablename__ = "industry_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    subcategories_json: Mapped[str] = mapped_column(Text, default="[]")
    default_domains_json: Mapped[str] = mapped_column(Text, default="[]")
    applicability_note: Mapped[Optional[str]] = mapped_column(Text)


class ComplianceDomain(Base):
    __tablename__ = "compliance_domains"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    applicable_categories_json: Mapped[str] = mapped_column(Text, default="[]")
    is_common: Mapped[bool] = mapped_column(Boolean, default=True)


class DocumentGroup(Base):
    __tablename__ = "document_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    domain_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)


class DocumentType(Base):
    __tablename__ = "document_types"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_type_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    group_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    primary_domain_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cross_domain_codes_json: Mapped[str] = mapped_column(Text, default="[]")
    applicable_categories_json: Mapped[str] = mapped_column(Text, default="[]")
    description: Mapped[Optional[str]] = mapped_column(Text)
    catalogue_status: Mapped[str] = mapped_column(String(64), default="Proposed – generic")
    is_generic_option: Mapped[bool] = mapped_column(Boolean, default=False)


# ==============================================================================
# DOCUMENT MANAGEMENT, PARAGRAPHS, MASTER RULES & EVALUATIONS
# ==============================================================================


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (Index("ix_docs_org_status", "organization_id", "processing_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.org_id", ondelete="CASCADE"), nullable=False, index=True
    )
    upload_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="STRUCTURED")
    # STRUCTURED | GENERIC
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    custom_description: Mapped[Optional[str]] = mapped_column(Text)
    original_filename: Mapped[str] = mapped_column(String(256), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[Optional[str]] = mapped_column(String(128))
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Classification & Metadata Tags
    industry_category: Mapped[str] = mapped_column(String(64), nullable=False)
    primary_domain_code: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    document_group_code: Mapped[Optional[str]] = mapped_column(String(64))
    document_type_id: Mapped[Optional[str]] = mapped_column(String(64))

    # AI Classification Suggestions (Document Classifier Service)
    ai_suggested_category: Mapped[Optional[str]] = mapped_column(String(64))
    ai_suggested_domains_json: Mapped[Optional[str]] = mapped_column(Text)
    ai_suggested_doc_type: Mapped[Optional[str]] = mapped_column(String(128))
    ai_confidence: Mapped[Optional[float]] = mapped_column(Float)
    ai_uncertainty_flag: Mapped[bool] = mapped_column(Boolean, default=False)

    classification_status: Mapped[str] = mapped_column(String(48), default="USER_SELECTED")
    # USER_SELECTED | PENDING_AI | AI_SUGGESTED_NEEDS_CONFIRMATION | CONFIRMED | OVERRIDDEN
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(128))
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reviewer_notes: Mapped[Optional[str]] = mapped_column(Text)

    # Document Governance Metadata
    owner: Mapped[Optional[str]] = mapped_column(String(128))
    effective_date: Mapped[Optional[str]] = mapped_column(String(32))
    review_date: Mapped[Optional[str]] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(32), default="1.0")
    applicability_status: Mapped[str] = mapped_column(String(64), default="Not assessed")

    # Pipeline processing & evaluation statuses returned to Frontend Client
    processing_status: Mapped[str] = mapped_column(String(32), default="UPLOADED")
    # UPLOADED | PROCESSING | COMPLETED | FAILED
    processing_error: Mapped[Optional[str]] = mapped_column(Text)
    section_count: Mapped[int] = mapped_column(Integer, default=0)
    evaluation_status: Mapped[str] = mapped_column(String(32), default="NOT_STARTED")
    # NOT_STARTED | RUNNING | COMPLETED | FAILED
    evaluation_error: Mapped[Optional[str]] = mapped_column(Text)

    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    organization: Mapped["Organization"] = relationship(back_populates="documents")
    domain_tags: Mapped[list["DocumentDomainTag"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    paragraphs: Mapped[list["DocumentParagraph"]] = relationship(back_populates="document", cascade="all, delete-orphan")
    evaluations: Mapped[list["EvaluationResult"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class DocumentDomainTag(Base):
    """Multi-domain tagging without duplicating physical documents."""
    __tablename__ = "document_domain_tags"
    __table_args__ = (UniqueConstraint("document_id", "domain_code", name="uq_doc_domain"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False, index=True
    )
    domain_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_ai_suggested: Mapped[bool] = mapped_column(Boolean, default=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=True)

    document: Mapped["Document"] = relationship(back_populates="domain_tags")


class DocumentParagraph(Base):
    """Paragraph-level output generated by the Document Processing Module."""
    __tablename__ = "document_paragraphs"
    __table_args__ = (Index("ix_para_doc_page", "document_id", "page_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paragraph_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    section_index: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    heading_context: Mapped[Optional[str]] = mapped_column(String(256), default="General")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    redacted_text: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    is_ocr: Mapped[bool] = mapped_column(Boolean, default=False)

    document: Mapped["Document"] = relationship(back_populates="paragraphs")


class RegulatorySource(Base):
    """Official Regulatory Source Register (36 verified regulatory sources)."""
    __tablename__ = "regulatory_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    regulatory_source_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    regulatory_authority: Mapped[str] = mapped_column(String(256), nullable=False)
    official_title: Mapped[str] = mapped_column(String(512), nullable=False)
    reference_no: Mapped[Optional[str]] = mapped_column(String(256))
    issue_date: Mapped[Optional[str]] = mapped_column(String(128))
    updated_as_on: Mapped[Optional[str]] = mapped_column(String(128))
    effective_commencement: Mapped[Optional[str]] = mapped_column(String(256))
    official_source_url: Mapped[Optional[str]] = mapped_column(String(1024))
    current_status: Mapped[Optional[str]] = mapped_column(String(256))
    research_verification_status: Mapped[Optional[str]] = mapped_column(String(256))


class ComplianceRule(Base):
    """Master Compliance Rules table seeded from Master_Compliance_Rules_Dataset_v1.1_Validated-v2.xlsx."""
    __tablename__ = "compliance_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    industry_category: Mapped[str] = mapped_column(String(256), nullable=False)
    compliance_domain: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    rule_description: Mapped[str] = mapped_column(Text, nullable=False)
    regulatory_authority: Mapped[Optional[str]] = mapped_column(String(256))
    source_document: Mapped[Optional[str]] = mapped_column(String(512))
    clause_reference: Mapped[Optional[str]] = mapped_column(String(256))
    clause_text: Mapped[Optional[str]] = mapped_column(Text)
    interpretation_note: Mapped[Optional[str]] = mapped_column(Text)
    applicability_conditions: Mapped[Optional[str]] = mapped_column(Text)
    relevant_document_types: Mapped[Optional[str]] = mapped_column(Text)
    expected_evidence: Mapped[Optional[str]] = mapped_column(Text)
    evaluation_type: Mapped[Optional[str]] = mapped_column(String(64))
    effective_date: Mapped[Optional[str]] = mapped_column(String(256))
    regulatory_source_id: Mapped[Optional[str]] = mapped_column(String(64))
    official_source_url: Mapped[Optional[str]] = mapped_column(String(1024))
    research_verification_status: Mapped[Optional[str]] = mapped_column(String(256))
    assessment_limitation: Mapped[Optional[str]] = mapped_column(Text)
    human_review_status: Mapped[Optional[str]] = mapped_column(String(128))
    requirement_classification: Mapped[Optional[str]] = mapped_column(String(128))
    validation_date: Mapped[Optional[str]] = mapped_column(String(64))


class RuleEvidenceMapping(Base):
    """Normalized Rule x Document Type evidence mapping (257 mappings)."""
    __tablename__ = "rule_evidence_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(
        ForeignKey("compliance_rules.rule_id", ondelete="CASCADE"), nullable=False, index=True
    )
    compliance_domain: Mapped[str] = mapped_column(String(256), nullable=False)
    document_type_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    document_catalogue_group: Mapped[Optional[str]] = mapped_column(String(256))
    catalogue_status: Mapped[Optional[str]] = mapped_column(String(128))
    expected_evidence: Mapped[Optional[str]] = mapped_column(Text)
    evaluation_type: Mapped[Optional[str]] = mapped_column(String(64))
    evidence_nature: Mapped[Optional[str]] = mapped_column(String(128))


class RuleApplicabilityCondition(Base):
    """Normalized Rule x Industry Category applicability register (452 conditions)."""
    __tablename__ = "rule_applicability_conditions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(
        ForeignKey("compliance_rules.rule_id", ondelete="CASCADE"), nullable=False, index=True
    )
    industry_category: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    applicability_status: Mapped[str] = mapped_column(String(128), nullable=False)
    how_it_applies: Mapped[Optional[str]] = mapped_column(Text)
    conditions_thresholds: Mapped[Optional[str]] = mapped_column(Text)
    source_basis_clause: Mapped[Optional[str]] = mapped_column(Text)
    regulatory_source_id: Mapped[Optional[str]] = mapped_column(String(64))


class RuleAmbiguityLog(Base):
    """Regulatory Rule Ambiguity & Human Review Log."""
    __tablename__ = "rule_ambiguity_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    rule_or_source: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    issue_type: Mapped[Optional[str]] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    impact_on_dataset: Mapped[Optional[str]] = mapped_column(Text)
    clarification_needed: Mapped[Optional[str]] = mapped_column(Text)
    owner: Mapped[Optional[str]] = mapped_column(String(128))
    status: Mapped[Optional[str]] = mapped_column(String(64))
    date_raised: Mapped[Optional[str]] = mapped_column(String(64))


class RuleEmbedding(Base):
    """Vector Store: Stored dense semantic embedding per ComplianceRule."""
    __tablename__ = "rule_embeddings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(
        ForeignKey("compliance_rules.rule_id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    embedding_model: Mapped[str] = mapped_column(String(128), default="complicheck-hybrid-256")
    dimension: Mapped[int] = mapped_column(Integer, default=256)
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)
    indexed_text: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ParagraphEmbedding(Base):
    """Vector Store: Stored dense semantic embedding per DocumentParagraph (tenant-scoped)."""
    __tablename__ = "paragraph_embeddings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paragraph_id: Mapped[str] = mapped_column(
        ForeignKey("document_paragraphs.paragraph_id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    document_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    embedding_model: Mapped[str] = mapped_column(String(128), default="complicheck-hybrid-256")
    dimension: Mapped[int] = mapped_column(Integer, default=256)
    vector_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class EvaluationResult(Base):
    """Paragraph-level compliance findings returned by the AI Evaluation Engine."""
    __tablename__ = "evaluation_results"
    __table_args__ = (Index("ix_eval_doc_status", "document_id", "compliance_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.document_id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    paragraph_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    compliance_status: Mapped[str] = mapped_column(String(48), nullable=False)
    # COMPLIANT | NON_COMPLIANT | INSUFFICIENT_EVIDENCE | NEEDS_REVIEW
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    source_reference: Mapped[Optional[str]] = mapped_column(Text)
    official_source_url: Mapped[Optional[str]] = mapped_column(String(1024))
    retrieval_log_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    evidence_quote: Mapped[Optional[str]] = mapped_column(Text)
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    finding_kind: Mapped[str] = mapped_column(String(48), default="UNCERTAIN")
    missing_items_json: Mapped[str] = mapped_column(Text, default="[]")
    review_reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    confidence: Mapped[float] = mapped_column(Float, default=0.85)
    human_review_required: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(128))
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reviewer_notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped["Document"] = relationship(back_populates="evaluations")


class RetrievalLog(Base):
    """Audit trail for every hybrid vector/BM25 regulatory rule retrieval call."""
    __tablename__ = "retrieval_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    document_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    operation: Mapped[str] = mapped_column(String(32), default="search")
    query_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    query_length: Mapped[int] = mapped_column(Integer, default=0)
    mode: Mapped[str] = mapped_column(String(32), default="hybrid")
    filters_json: Mapped[str] = mapped_column(Text, default="{}")
    results_json: Mapped[str] = mapped_column(Text, default="[]")
    dropped_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """Append-only security & governance audit ledger."""
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    actor_user_id: Mapped[Optional[str]] = mapped_column(String(64))
    actor_email: Mapped[Optional[str]] = mapped_column(String(256))
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
