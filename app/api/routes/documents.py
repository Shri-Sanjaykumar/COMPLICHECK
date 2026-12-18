"""Structured & Generic Document Upload, Metadata Tagging, AI Classification & Evaluation APIs."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, session_scope
from app.integrations.ai_adapter import (
    evaluate_document_paragraphs,
    suggest_document_classification,
)
from app.integrations.processor_adapter import extract_paragraphs_for_document
from app.models import (
    Document,
    DocumentDomainTag,
    DocumentParagraph,
    EvaluationResult,
    Organization,
    User,
)
from app.schemas import (
    ClassificationConfirmRequest,
    DocumentStatusOut,
    DocumentTagsUpdateRequest,
    EvaluateDocumentRequest,
    EvaluationReviewRequest,
)
from app.security.auth import get_current_user, require_roles
from app.security.tenant import enforce_org_access, write_audit_log
from app.security.upload_guard import validate_and_store_upload
from app.vectordb.vector_store import index_document_paragraphs

router = APIRouter(prefix="/api/v1/documents", tags=["Documents & Evaluation"])


def _serialize_doc(doc: Document) -> dict:
    tags = [
        {
            "domain_code": t.domain_code,
            "is_ai_suggested": t.is_ai_suggested,
            "is_confirmed": t.is_confirmed,
        }
        for t in doc.domain_tags
    ]
    return {
        "document_id": doc.document_id,
        "organization_id": doc.organization_id,
        "upload_mode": doc.upload_mode,
        "title": doc.title,
        "custom_description": doc.custom_description,
        "original_filename": doc.original_filename,
        "file_size_bytes": doc.file_size_bytes,
        "sha256_hash": doc.sha256_hash,
        "industry_category": doc.industry_category,
        "primary_domain_code": doc.primary_domain_code,
        "document_group_code": doc.document_group_code,
        "document_type_id": doc.document_type_id,
        "domain_tags": tags,
        "ai_classification": {
            "suggested_category": doc.ai_suggested_category,
            "suggested_domains": json.loads(doc.ai_suggested_domains_json or "[]"),
            "suggested_doc_type": doc.ai_suggested_doc_type,
            "confidence": doc.ai_confidence,
            "uncertainty_flag": doc.ai_uncertainty_flag,
        },
        "classification_status": doc.classification_status,
        "confirmed_by": doc.confirmed_by,
        "applicability_status": doc.applicability_status,
        "owner": doc.owner,
        "effective_date": doc.effective_date,
        "version": doc.version,
        "processing_status": doc.processing_status,
        "processing_error": doc.processing_error,
        "section_count": doc.section_count,
        "evaluation_status": doc.evaluation_status,
        "evaluation_error": doc.evaluation_error,
        "created_at": doc.created_at.isoformat(),
    }


def _process_and_classify_core(
    db: Session,
    *,
    doc: Document,
    stored_path: Path,
    extension: str,
    mode: str,
    parsed_domains: List[str],
) -> None:
    para_objs: List[DocumentParagraph] = []
    try:
        extracted = extract_paragraphs_for_document(
            document_id=doc.document_id,
            file_path=stored_path,
            extension=extension,
        )
        db.query(DocumentParagraph).filter_by(document_id=doc.document_id).delete()
        for item in extracted:
            p_obj = DocumentParagraph(
                paragraph_id=item["paragraph_id"],
                document_id=doc.document_id,
                organization_id=doc.organization_id,
                page_number=item["page_number"],
                section_index=item["section_index"],
                heading_context=item.get("heading_context", "General"),
                text=item["text"],
                redacted_text=item.get("redacted_text", item["text"]),
                char_count=item.get("char_count", len(item["text"])),
                word_count=item.get("word_count", len(item["text"].split())),
                is_ocr=bool(item.get("is_ocr", False)),
            )
            db.add(p_obj)
            para_objs.append(p_obj)
        if not para_objs:
            doc.processing_status = "FAILED"
            doc.processing_error = "No readable text or paragraphs found in uploaded document."
            doc.section_count = 0
        else:
            db.flush()
            index_document_paragraphs(db, doc.document_id)
            doc.processing_status = "COMPLETED"
            doc.processing_error = None
            doc.section_count = len(para_objs)
    except Exception as exc:
        doc.processing_status = "FAILED"
        doc.processing_error = str(exc)

    if doc.processing_status == "COMPLETED" and (mode == "GENERIC" or not parsed_domains):
        try:
            suggestion = suggest_document_classification(document=doc, paragraphs=para_objs)
            doc.ai_suggested_category = suggestion.get("suggested_category")
            sugg_doms = suggestion.get("suggested_domains", [])
            doc.ai_suggested_domains_json = json.dumps(sugg_doms)
            doc.ai_suggested_doc_type = suggestion.get("suggested_doc_type")
            doc.ai_confidence = suggestion.get("confidence")
            doc.ai_uncertainty_flag = bool(suggestion.get("uncertainty_flag", False))
            doc.classification_status = "AI_SUGGESTED_NEEDS_CONFIRMATION"
            for dom in sugg_doms:
                if dom not in parsed_domains:
                    db.add(DocumentDomainTag(document_id=doc.document_id, domain_code=dom, is_ai_suggested=True, is_confirmed=False))
            if not doc.primary_domain_code and sugg_doms:
                doc.primary_domain_code = sugg_doms[0]
        except Exception:
            doc.classification_status = "AI_SUGGESTED_NEEDS_CONFIRMATION"
            doc.ai_uncertainty_flag = True


def _bg_process_and_classify(
    document_id: str,
    stored_path_str: str,
    extension: str,
    mode: str,
    parsed_domains: List[str],
) -> None:
    with session_scope() as db:
        doc = db.query(Document).filter_by(document_id=document_id).first()
        if not doc:
            return
        _process_and_classify_core(
            db,
            doc=doc,
            stored_path=Path(stored_path_str),
            extension=extension,
            mode=mode,
            parsed_domains=parsed_domains,
        )


def _run_evaluation_core(
    db: Session,
    *,
    doc: Document,
    doms: List[str],
    top_k_rules: int,
) -> None:
    try:
        findings = evaluate_document_paragraphs(
            db,
            document=doc,
            paragraphs=sorted(doc.paragraphs, key=lambda x: x.section_index),
            domain_codes=doms,
            top_k_rules=top_k_rules,
        )
        db.query(EvaluationResult).filter_by(document_id=doc.document_id).delete()
        for f in findings:
            db.add(
                EvaluationResult(
                    evaluation_id=f["evaluation_id"],
                    document_id=doc.document_id,
                    organization_id=doc.organization_id,
                    paragraph_id=f["paragraph_id"],
                    page_number=f["page_number"],
                    rule_id=f["rule_id"],
                    compliance_status=f["compliance_status"],
                    explanation=f["explanation"],
                    source_reference=f.get("source_reference"),
                    official_source_url=f.get("official_source_url"),
                    confidence=f.get("confidence", 0.8),
                    human_review_required=bool(f.get("human_review_required", False)),
                )
            )
        doc.evaluation_status = "COMPLETED"
        doc.evaluation_error = None
    except Exception as exc:
        doc.evaluation_status = "FAILED"
        doc.evaluation_error = str(exc)


def _bg_evaluate_document(document_id: str, doms: List[str], top_k_rules: int) -> None:
    with session_scope() as db:
        doc = db.query(Document).filter_by(document_id=document_id).first()
        if not doc:
            return
        _run_evaluation_core(db, doc=doc, doms=doms, top_k_rules=top_k_rules)


@router.post("/upload", status_code=201)
async def upload_document(
    background_tasks: BackgroundTasks,
    organization_id: str = Form(...),
    upload_mode: str = Form("STRUCTURED"),  # STRUCTURED | GENERIC
    title: Optional[str] = Form(None),
    custom_description: Optional[str] = Form(None),
    industry_category: Optional[str] = Form(None),
    domain_codes: Optional[str] = Form(None, description="Comma-separated domain codes, e.g. DPP,ITC"),
    document_group_code: Optional[str] = Form(None),
    document_type_id: Optional[str] = Form(None),
    owner: Optional[str] = Form(None),
    effective_date: Optional[str] = Form(None),
    version: str = Form("1.0"),
    async_mode: bool = Form(False, description="Set true for large files to process in background and poll /status"),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Accept BOTH structured taxonomy uploads and generic/unlisted uploads securely."""
    enforce_org_access(db, user=user, target_org_id=organization_id, resource_type="DocumentUpload", resource_id=organization_id)
    org = db.query(Organization).filter_by(org_id=organization_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    mode = upload_mode.strip().upper()
    if mode not in {"STRUCTURED", "GENERIC"}:
        raise HTTPException(status_code=400, detail="upload_mode must be STRUCTURED or GENERIC")

    raw_bytes = await file.read()
    stored = validate_and_store_upload(
        organization_id=organization_id,
        filename=file.filename or "document.txt",
        raw_bytes=raw_bytes,
    )

    doc_id = f"DOC-{uuid.uuid4().hex[:10].upper()}"
    parsed_domains = [d.strip().upper() for d in (domain_codes or "").split(",") if d.strip()]
    primary_dom = parsed_domains[0] if parsed_domains else None
    resolved_cat = industry_category or org.industry_category

    doc = Document(
        document_id=doc_id,
        organization_id=organization_id,
        upload_mode=mode,
        title=(title or stored.safe_original_name).strip(),
        custom_description=custom_description,
        original_filename=stored.safe_original_name,
        stored_path=str(stored.stored_path),
        mime_type=file.content_type,
        file_size_bytes=stored.file_size_bytes,
        sha256_hash=stored.sha256_hash,
        industry_category=resolved_cat,
        primary_domain_code=primary_dom,
        document_group_code=document_group_code,
        document_type_id=document_type_id or ("GENERIC_UPLOAD" if mode == "GENERIC" else None),
        classification_status="PENDING_AI" if mode == "GENERIC" else "USER_SELECTED",
        owner=owner,
        effective_date=effective_date,
        version=version,
        processing_status="PROCESSING",
        created_by=user.user_id,
    )
    db.add(doc)
    db.flush()

    for dom in parsed_domains:
        db.add(DocumentDomainTag(document_id=doc_id, domain_code=dom, is_ai_suggested=False, is_confirmed=True))

    if async_mode:
        background_tasks.add_task(
            _bg_process_and_classify,
            doc_id,
            str(stored.stored_path),
            stored.extension,
            mode,
            parsed_domains,
        )
    else:
        _process_and_classify_core(
            db,
            doc=doc,
            stored_path=stored.stored_path,
            extension=stored.extension,
            mode=mode,
            parsed_domains=parsed_domains,
        )

    write_audit_log(
        db,
        action="DOCUMENT_UPLOADED",
        resource_type="Document",
        resource_id=doc_id,
        user=user,
        organization_id=organization_id,
        details={
            "upload_mode": mode,
            "async_mode": async_mode,
            "filename": stored.safe_original_name,
            "sha256": stored.sha256_hash,
            "processing_status": doc.processing_status,
            "section_count": doc.section_count,
        },
    )
    db.commit()
    db.refresh(doc)
    return _serialize_doc(doc)


@router.get("")
def list_documents(
    organization_id: Optional[str] = Query(default=None),
    domain_code: Optional[str] = Query(default=None),
    processing_status: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_org = organization_id or user.organization_id
    if user.role == "org_user":
        if not target_org:
            return []
        enforce_org_access(db, user=user, target_org_id=target_org, resource_type="DocumentList", resource_id=target_org)

    q = db.query(Document).filter_by(is_deleted=False)
    if target_org:
        q = q.filter_by(organization_id=target_org)
    if processing_status:
        q = q.filter_by(processing_status=processing_status)

    docs = q.order_by(Document.created_at.desc()).all()
    if domain_code:
        dc = domain_code.upper()
        docs = [d for d in docs if d.primary_domain_code == dc or any(t.domain_code == dc for t in d.domain_tags)]
    return [_serialize_doc(d) for d in docs]


@router.get("/{document_id}")
def get_document_detail(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="Document", resource_id=document_id)

    payload = _serialize_doc(doc)
    payload["paragraphs"] = [
        {
            "paragraph_id": p.paragraph_id,
            "page_number": p.page_number,
            "section_index": p.section_index,
            "heading_context": p.heading_context,
            "char_count": p.char_count,
            "word_count": p.word_count,
            "is_ocr": p.is_ocr,
            "text": p.text,
        }
        for p in sorted(doc.paragraphs, key=lambda x: x.section_index)
    ]
    return payload


@router.post("/{document_id}/reprocess")
def reprocess_document(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Re-run Ved's paragraph extraction + Kathan's paragraph vector indexing."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="DocumentReprocess", resource_id=document_id)

    stored_path = Path(doc.stored_path)
    if not stored_path.exists():
        raise HTTPException(status_code=404, detail="Original uploaded file missing from storage")

    parsed_domains = [t.domain_code for t in doc.domain_tags]
    _process_and_classify_core(
        db,
        doc=doc,
        stored_path=stored_path,
        extension=stored_path.suffix.lower(),
        mode=doc.upload_mode,
        parsed_domains=parsed_domains,
    )
    write_audit_log(
        db,
        action="DOCUMENT_REPROCESSED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details={"processing_status": doc.processing_status, "section_count": doc.section_count},
    )
    db.commit()
    db.refresh(doc)
    return _serialize_doc(doc)


@router.patch("/{document_id}/tags")
def update_document_tags(
    document_id: str,
    payload: DocumentTagsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="DocumentTags", resource_id=document_id)

    db.query(DocumentDomainTag).filter_by(document_id=document_id).delete()
    clean_domains = [d.strip().upper() for d in payload.domain_codes if d.strip()]
    for dom in clean_domains:
        db.add(DocumentDomainTag(document_id=document_id, domain_code=dom, is_ai_suggested=False, is_confirmed=True))

    doc.primary_domain_code = (payload.primary_domain_code or clean_domains[0]).upper()
    if payload.document_group_code:
        doc.document_group_code = payload.document_group_code
    if payload.document_type_id:
        doc.document_type_id = payload.document_type_id

    write_audit_log(
        db,
        action="DOCUMENT_TAGS_UPDATED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details={"domain_codes": clean_domains},
    )
    db.commit()
    db.refresh(doc)
    return _serialize_doc(doc)


@router.post("/{document_id}/classify")
def classify_document_endpoint(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Run or re-run AI-assisted document classification (Ayush Part 1) and return suggested tags."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="Classification", resource_id=document_id)

    if doc.processing_status != "COMPLETED" or not doc.paragraphs:
        raise HTTPException(status_code=400, detail="Document text extraction must complete before AI classification.")

    try:
        suggestion = suggest_document_classification(
            document=doc,
            paragraphs=sorted(doc.paragraphs, key=lambda x: x.section_index),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    doc.ai_suggested_category = suggestion.get("suggested_category")
    sugg_doms = suggestion.get("suggested_domains", [])
    doc.ai_suggested_domains_json = json.dumps(sugg_doms)
    doc.ai_suggested_doc_type = suggestion.get("suggested_doc_type")
    doc.ai_confidence = suggestion.get("confidence")
    doc.ai_uncertainty_flag = bool(suggestion.get("uncertainty_flag", False))
    doc.classification_status = "AI_SUGGESTED_NEEDS_CONFIRMATION"

    existing_doms = {t.domain_code for t in doc.domain_tags}
    for dom in sugg_doms:
        if dom not in existing_doms:
            db.add(DocumentDomainTag(document_id=document_id, domain_code=dom, is_ai_suggested=True, is_confirmed=False))

    write_audit_log(
        db,
        action="DOCUMENT_AI_CLASSIFIED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details=suggestion,
    )
    db.commit()
    db.refresh(doc)
    return _serialize_doc(doc)


@router.post("/{document_id}/classification/confirm")
def confirm_document_classification(
    document_id: str,
    payload: ClassificationConfirmRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """User confirms or overrides AI-suggested classification tags (separate from legal applicability)."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="Classification", resource_id=document_id)

    doc.industry_category = payload.confirmed_category
    doc.document_type_id = payload.confirmed_doc_type
    if payload.confirmed_group_code:
        doc.document_group_code = payload.confirmed_group_code
    clean_doms = [d.strip().upper() for d in payload.confirmed_domains if d.strip()]
    doc.primary_domain_code = clean_doms[0]
    doc.classification_status = "CONFIRMED" if payload.accept_ai_suggestion else "OVERRIDDEN"
    doc.confirmed_by = user.user_id
    doc.confirmed_at = datetime.now(timezone.utc)
    doc.reviewer_notes = payload.reviewer_notes

    db.query(DocumentDomainTag).filter_by(document_id=document_id).delete()
    for dom in clean_doms:
        db.add(DocumentDomainTag(document_id=document_id, domain_code=dom, is_ai_suggested=False, is_confirmed=True))

    write_audit_log(
        db,
        action="CLASSIFICATION_CONFIRMED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details={"status": doc.classification_status, "domains": clean_doms, "doc_type": payload.confirmed_doc_type},
    )
    db.commit()
    db.refresh(doc)
    return _serialize_doc(doc)


@router.get("/{document_id}/download")
def download_document(
    document_id: str,
    disposition: str = Query(default="inline", pattern="^(inline|attachment)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Securely download/preview an uploaded document with tenant isolation and path-traversal checks."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="DocumentDownload", resource_id=document_id)

    storage_root = Path(settings.storage_dir).resolve()
    file_path = Path(doc.stored_path).resolve()
    if not file_path.is_relative_to(storage_root) or not file_path.exists():
        raise HTTPException(status_code=404, detail="Stored file not found or outside authorized storage boundary")

    write_audit_log(
        db,
        action="DOCUMENT_DOWNLOADED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details={"disposition": disposition},
    )
    db.commit()
    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type or "application/octet-stream",
        filename=doc.original_filename,
        content_disposition_type=disposition,
    )


@router.post("/{document_id}/evaluate")
def evaluate_document(
    document_id: str,
    background_tasks: BackgroundTasks,
    payload: EvaluateDocumentRequest = EvaluateDocumentRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Trigger Ayush's Rule Retrieval + Paragraph-level AI Evaluation (sync or async_mode=true)."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="Evaluation", resource_id=document_id)

    if doc.processing_status != "COMPLETED" or not doc.paragraphs:
        raise HTTPException(status_code=400, detail="Document text extraction must complete before evaluation.")

    doc.evaluation_status = "RUNNING"
    doms = payload.domain_filter or [t.domain_code for t in doc.domain_tags] or ([doc.primary_domain_code] if doc.primary_domain_code else [])

    if payload.async_mode:
        write_audit_log(
            db,
            action="DOCUMENT_EVALUATION_QUEUED",
            resource_type="Document",
            resource_id=document_id,
            user=user,
            organization_id=doc.organization_id,
            details={"async_mode": True, "domains": doms},
        )
        db.commit()
        background_tasks.add_task(_bg_evaluate_document, document_id, doms, payload.top_k_rules)
        return {
            "document_id": document_id,
            "organization_id": doc.organization_id,
            "evaluation_status": "RUNNING",
            "message": "Evaluation queued in background; poll /status until COMPLETED.",
        }

    db.flush()
    _run_evaluation_core(db, doc=doc, doms=doms, top_k_rules=payload.top_k_rules)
    write_audit_log(
        db,
        action="DOCUMENT_EVALUATED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
        details={"evaluation_status": doc.evaluation_status, "domains": doms},
    )
    db.commit()
    return get_document_evaluation(document_id=document_id, user=user, db=db)


@router.get("/{document_id}/status", response_model=DocumentStatusOut)
def get_document_status(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lightweight status endpoint for Jagadish's frontend polling."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="DocumentStatus", resource_id=document_id)

    return DocumentStatusOut(
        document_id=doc.document_id,
        organization_id=doc.organization_id,
        upload_mode=doc.upload_mode,
        processing_status=doc.processing_status,
        processing_error=doc.processing_error,
        section_count=doc.section_count,
        classification_status=doc.classification_status,
        ai_suggested_category=doc.ai_suggested_category,
        ai_suggested_domains=json.loads(doc.ai_suggested_domains_json or "[]"),
        ai_suggested_doc_type=doc.ai_suggested_doc_type,
        ai_confidence=doc.ai_confidence,
        ai_uncertainty_flag=doc.ai_uncertainty_flag,
        evaluation_status=doc.evaluation_status,
        evaluation_error=doc.evaluation_error,
    )


@router.get("/{document_id}/evaluation")
def get_document_evaluation(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return structured JSON paragraph-level compliance results for Jagadish's dashboard."""
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="EvaluationResult", resource_id=document_id)

    results = (
        db.query(EvaluationResult)
        .filter_by(document_id=document_id)
        .order_by(EvaluationResult.page_number, EvaluationResult.paragraph_id)
        .all()
    )
    summary = {
        "COMPLIANT": sum(1 for r in results if r.compliance_status == "COMPLIANT"),
        "NON_COMPLIANT": sum(1 for r in results if r.compliance_status == "NON_COMPLIANT"),
        "INSUFFICIENT_EVIDENCE": sum(1 for r in results if r.compliance_status == "INSUFFICIENT_EVIDENCE"),
        "NEEDS_REVIEW": sum(1 for r in results if r.compliance_status == "NEEDS_REVIEW"),
    }
    return {
        "document_id": doc.document_id,
        "organization_id": doc.organization_id,
        "title": doc.title,
        "industry_category": doc.industry_category,
        "evaluation_status": doc.evaluation_status,
        "summary": summary,
        "total_findings": len(results),
        "findings": [
            {
                "evaluation_id": r.evaluation_id,
                "document_id": r.document_id,
                "paragraph_id": r.paragraph_id,
                "page_number": r.page_number,
                "rule_id": r.rule_id,
                "compliance_status": r.compliance_status,
                "explanation": r.explanation,
                "source_reference": r.source_reference,
                "official_source_url": r.official_source_url,
                "confidence": r.confidence,
                "human_review_required": r.human_review_required,
                "reviewed_by": r.reviewed_by,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
                "reviewer_notes": r.reviewer_notes,
            }
            for r in results
        ],
    }


@router.patch("/{document_id}/evaluations/{evaluation_id}/review")
def review_evaluation_finding(
    document_id: str,
    evaluation_id: str,
    payload: EvaluationReviewRequest,
    user: User = Depends(require_roles("reviewer", "admin")),
    db: Session = Depends(get_db),
):
    """Human compliance reviewer sign-off / override for NEEDS_REVIEW or INSUFFICIENT_EVIDENCE findings."""
    finding = db.query(EvaluationResult).filter_by(document_id=document_id, evaluation_id=evaluation_id).first()
    if not finding:
        raise HTTPException(status_code=404, detail="Evaluation finding not found")

    prev_status = finding.compliance_status
    finding.compliance_status = payload.compliance_status
    finding.human_review_required = payload.human_review_required
    finding.reviewed_by = user.email
    finding.reviewed_at = datetime.now(timezone.utc)
    if payload.reviewer_notes is not None:
        finding.reviewer_notes = payload.reviewer_notes

    write_audit_log(
        db,
        action="FINDING_HUMAN_REVIEWED",
        resource_type="EvaluationResult",
        resource_id=evaluation_id,
        user=user,
        organization_id=finding.organization_id,
        details={
            "document_id": document_id,
            "previous_status": prev_status,
            "new_status": payload.compliance_status,
            "notes": payload.reviewer_notes,
        },
    )
    db.commit()
    db.refresh(finding)
    return {
        "evaluation_id": finding.evaluation_id,
        "document_id": finding.document_id,
        "compliance_status": finding.compliance_status,
        "human_review_required": finding.human_review_required,
        "reviewed_by": finding.reviewed_by,
        "reviewed_at": finding.reviewed_at.isoformat() if finding.reviewed_at else None,
        "reviewer_notes": finding.reviewer_notes,
    }


@router.get("/{document_id}/evaluation/export")
def export_document_evaluation(
    document_id: str,
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export compliance evaluation report as CSV or JSON for audit sign-off."""
    data = get_document_evaluation(document_id=document_id, user=user, db=db)
    if format == "json":
        return PlainTextResponse(
            json.dumps(data, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{document_id}_evaluation.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Evaluation ID", "Document ID", "Paragraph ID", "Page", "Rule ID",
        "Compliance Status", "Human Review Required", "Reviewed By",
        "Reviewer Notes", "Source Reference", "Official URL", "Explanation",
    ])
    for f in data["findings"]:
        writer.writerow([
            f["evaluation_id"], f["document_id"], f["paragraph_id"], f["page_number"],
            f["rule_id"], f["compliance_status"], f["human_review_required"],
            f["reviewed_by"] or "", f["reviewer_notes"] or "",
            f["source_reference"] or "", f["official_source_url"] or "", f["explanation"],
        ])
    return PlainTextResponse(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{document_id}_evaluation.csv"'},
    )


@router.delete("/{document_id}")
def delete_document(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = db.query(Document).filter_by(document_id=document_id, is_deleted=False).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    enforce_org_access(db, user=user, target_org_id=doc.organization_id, resource_type="DocumentDelete", resource_id=document_id)

    doc.is_deleted = True
    write_audit_log(
        db,
        action="DOCUMENT_DELETED",
        resource_type="Document",
        resource_id=document_id,
        user=user,
        organization_id=doc.organization_id,
    )
    db.commit()
    return {"status": "deleted", "document_id": document_id}
