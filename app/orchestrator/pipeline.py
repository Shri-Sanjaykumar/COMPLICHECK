"""Unified Backend Orchestrator coordinating Ingestion, Processing, Vector Indexing, AI Classification & Evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.database import session_scope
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
)
from app.vectordb.vector_store import index_document_paragraphs


class ComplianceOrchestrator:
    """Central workflow orchestrator connecting Storage, Document Processing, Vector DB, and AI Services."""

    @staticmethod
    def process_and_classify(
        db: Session,
        *,
        doc: Document,
        stored_path: Path,
        extension: str,
        mode: str,
        parsed_domains: List[str],
    ) -> Dict[str, Any]:
        """Stage 1-3: Extract paragraphs, index vectors, and run AI classification when required."""
        para_objs: List[DocumentParagraph] = []
        stages: Dict[str, str] = {
            "extraction": "PENDING",
            "vector_indexing": "PENDING",
            "classification": "SKIPPED",
        }

        try:
            extracted = extract_paragraphs_for_document(
                document_id=doc.document_id,
                file_path=stored_path,
                extension=extension,
            )
            db.query(EvaluationResult).filter_by(document_id=doc.document_id).delete()
            doc.evaluation_status = "NOT_STARTED"
            doc.evaluation_error = None
            db.query(DocumentParagraph).filter_by(document_id=doc.document_id).delete()
            for idx, item in enumerate(extracted, start=1):
                p_obj = DocumentParagraph(
                    paragraph_id=item["paragraph_id"],
                    document_id=doc.document_id,
                    organization_id=doc.organization_id,
                    page_number=item.get("page_number", 1),
                    section_index=item.get("section_index") or item.get("paragraph_index") or idx,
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
                stages["extraction"] = "FAILED"
            else:
                db.flush()
                stages["extraction"] = "COMPLETED"
                index_document_paragraphs(db, doc.document_id)
                stages["vector_indexing"] = "COMPLETED"
                doc.processing_status = "COMPLETED"
                doc.processing_error = None
                doc.section_count = len(para_objs)
        except Exception as exc:
            doc.processing_status = "FAILED"
            doc.processing_error = str(exc)
            stages["extraction"] = "FAILED"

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
                        parsed_domains.append(dom)
                        db.add(
                            DocumentDomainTag(
                                document_id=doc.document_id,
                                domain_code=dom,
                                is_ai_suggested=True,
                                is_confirmed=False,
                            )
                        )
                if not doc.primary_domain_code and sugg_doms:
                    doc.primary_domain_code = sugg_doms[0]
                stages["classification"] = "COMPLETED"
            except Exception:
                doc.classification_status = "AI_SUGGESTED_NEEDS_CONFIRMATION"
                doc.ai_uncertainty_flag = True
                stages["classification"] = "NEEDS_REVIEW"

        return {
            "document_id": doc.document_id,
            "processing_status": doc.processing_status,
            "classification_status": doc.classification_status,
            "section_count": doc.section_count,
            "stages": stages,
        }

    @staticmethod
    def evaluate_document(
        db: Session,
        *,
        doc: Document,
        domain_codes: List[str],
        top_k_rules: int = 5,
    ) -> Dict[str, Any]:
        """Stage 4: Retrieve matching regulatory rules and evaluate every paragraph cleanly."""
        try:
            findings = evaluate_document_paragraphs(
                db,
                document=doc,
                paragraphs=sorted(doc.paragraphs, key=lambda x: x.section_index),
                domain_codes=domain_codes,
                top_k_rules=top_k_rules,
            )
            para_map = {p.paragraph_id: (p.text, p.redacted_text) for p in doc.paragraphs}
            db.query(EvaluationResult).filter_by(document_id=doc.document_id).delete()
            for f in findings:
                eq = f.get("evidence_quote")
                pid = f["paragraph_id"]
                p_txt, p_red = para_map.get(pid, ("", ""))
                eq_norm = " ".join((eq or "").split()).lower()
                qv = bool(eq_norm and (eq_norm in " ".join(p_txt.split()).lower() or eq_norm in " ".join(p_red.split()).lower()))
                db.add(
                    EvaluationResult(
                        evaluation_id=f["evaluation_id"],
                        document_id=doc.document_id,
                        organization_id=doc.organization_id,
                        paragraph_id=pid,
                        page_number=f["page_number"],
                        rule_id=f["rule_id"],
                        compliance_status=f["compliance_status"],
                        finding_kind=f.get("finding_kind", "UNCERTAIN"),
                        missing_items_json=json.dumps(f.get("missing_items", [])),
                        review_reasons_json=json.dumps(f.get("review_reasons", [])),
                        explanation=f["explanation"],
                        source_reference=f.get("source_reference"),
                        official_source_url=f.get("official_source_url"),
                        retrieval_log_id=f.get("retrieval_log_id"),
                        evidence_quote=eq,
                        quote_verified=qv,
                        confidence=f.get("confidence", 0.8),
                        human_review_required=bool(f.get("human_review_required", False)),
                    )
                )
            doc.evaluation_status = "COMPLETED"
            doc.evaluation_error = None
            return {"document_id": doc.document_id, "evaluation_status": "COMPLETED", "findings_count": len(findings)}
        except Exception as exc:
            doc.evaluation_status = "FAILED"
            doc.evaluation_error = str(exc)
            return {"document_id": doc.document_id, "evaluation_status": "FAILED", "error": str(exc)}

    def orchestrate_end_to_end(
        self,
        db: Session,
        *,
        doc: Document,
        reprocess: bool = False,
        top_k_rules: int = 5,
        domain_filter: List[str] | None = None,
    ) -> Dict[str, Any]:
        """Execute full orchestration across extraction, indexing, classification, and compliance evaluation."""
        stages: Dict[str, str] = {}
        existing_domains = [t.domain_code for t in doc.domain_tags]

        if reprocess or doc.processing_status != "COMPLETED" or not doc.paragraphs:
            ext = Path(doc.original_filename).suffix.lower() or Path(doc.stored_path).suffix.lower()
            proc_out = self.process_and_classify(
                db,
                doc=doc,
                stored_path=Path(doc.stored_path),
                extension=ext,
                mode=doc.upload_mode,
                parsed_domains=existing_domains,
            )
            stages.update(proc_out["stages"])
        else:
            index_document_paragraphs(db, doc.document_id)
            stages["extraction"] = "COMPLETED_CACHED"
            stages["vector_indexing"] = "COMPLETED"
            if not doc.ai_suggested_category and (doc.upload_mode == "GENERIC" or not existing_domains):
                suggestion = suggest_document_classification(document=doc, paragraphs=list(doc.paragraphs))
                doc.ai_suggested_category = suggestion.get("suggested_category")
                doc.ai_suggested_domains_json = json.dumps(suggestion.get("suggested_domains", []))
                doc.ai_suggested_doc_type = suggestion.get("suggested_doc_type")
                doc.ai_confidence = suggestion.get("confidence")
                doc.ai_uncertainty_flag = bool(suggestion.get("uncertainty_flag", False))
                stages["classification"] = "COMPLETED"
            else:
                stages["classification"] = "READY"

        if doc.processing_status != "COMPLETED":
            stages["evaluation"] = "BLOCKED"
            return {
                "document_id": doc.document_id,
                "organization_id": doc.organization_id,
                "processing_status": doc.processing_status,
                "classification_status": doc.classification_status,
                "evaluation_status": doc.evaluation_status,
                "section_count": doc.section_count,
                "findings_count": 0,
                "stages": stages,
                "error": doc.processing_error,
            }

        doms = (
            domain_filter
            or [t.domain_code for t in doc.domain_tags]
            or ([doc.primary_domain_code] if doc.primary_domain_code else [])
        )
        doc.evaluation_status = "RUNNING"
        db.flush()
        eval_out = self.evaluate_document(db, doc=doc, domain_codes=doms, top_k_rules=top_k_rules)
        stages["evaluation"] = eval_out["evaluation_status"]

        return {
            "document_id": doc.document_id,
            "organization_id": doc.organization_id,
            "processing_status": doc.processing_status,
            "classification_status": doc.classification_status,
            "evaluation_status": doc.evaluation_status,
            "section_count": doc.section_count,
            "findings_count": eval_out.get("findings_count", 0),
            "stages": stages,
            "error": doc.evaluation_error,
        }


orchestrator = ComplianceOrchestrator()


def bg_process_and_classify(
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
        orchestrator.process_and_classify(
            db,
            doc=doc,
            stored_path=Path(stored_path_str),
            extension=extension,
            mode=mode,
            parsed_domains=parsed_domains,
        )


def bg_evaluate_document(document_id: str, doms: List[str], top_k_rules: int) -> None:
    with session_scope() as db:
        doc = db.query(Document).filter_by(document_id=document_id).first()
        if not doc:
            return
        orchestrator.evaluate_document(db, doc=doc, domain_codes=doms, top_k_rules=top_k_rules)
