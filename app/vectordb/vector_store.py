"""Vector Database Indexing & Hybrid Native pgvector + BM25 + RRF (k=60) Rule Retrieval Engine."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import (
    ComplianceRule,
    DocumentParagraph,
    ParagraphEmbedding,
    RetrievalLog,
    RuleApplicabilityCondition,
    RuleEmbedding,
    RuleEvidenceMapping,
)
from app.vectordb.embeddings import (
    compute_embedding,
    compute_embeddings_batch,
    cosine_similarity,
    get_active_embedder_info,
)
from app.vectordb.sparse import RRF_K, bm25_scores, reciprocal_rank_fusion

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


def _vector_literal(vec: List[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


def _is_pgvector_ready(db: Session, table_name: str = "rule_embeddings") -> bool:
    bind = db.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return False
    row = db.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = :tbl AND column_name = 'embedding'"
        ),
        {"tbl": table_name},
    ).fetchone()
    if not row:
        return False
    ext = db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).fetchone()
    return bool(ext)


def _sync_pgvector_row(db: Session, *, table_name: str, id_col: str, row_id: str, vec: List[float]) -> None:
    if len(vec) != 256:
        return
    db.execute(
        text(f"UPDATE {table_name} SET embedding = CAST(:v AS vector) WHERE {id_col} = :rid"),
        {"v": _vector_literal(vec), "rid": row_id},
    )


def _build_rule_index_text(rule: ComplianceRule) -> str:
    return (
        f"{rule.rule_id} | {rule.compliance_domain} | {rule.rule_description} | "
        f"{rule.clause_reference or ''} | {rule.clause_text or ''} | "
        f"{rule.relevant_document_types or ''} | {rule.expected_evidence or ''}"
    )


def index_all_rules(db: Session, force: bool = False) -> int:
    """Generate and persist semantic + native pgvector embeddings for all ComplianceRule rows."""
    model_name, dim = get_active_embedder_info()
    rules = db.query(ComplianceRule).all()
    existing_map = {r.rule_id: r for r in db.query(RuleEmbedding).all()} if not force else {}

    pending: List[tuple[ComplianceRule, str]] = []
    for rule in rules:
        existing = existing_map.get(rule.rule_id)
        if not force and existing and existing.embedding_model == model_name and existing.dimension == dim:
            continue
        pending.append((rule, _build_rule_index_text(rule)))

    if not pending:
        return 0

    vectors = compute_embeddings_batch([item[1] for item in pending], dim=dim)
    pg_ready = _is_pgvector_ready(db, "rule_embeddings")
    indexed = 0

    for (rule, idx_text), vec in zip(pending, vectors):
        row = db.query(RuleEmbedding).filter_by(rule_id=rule.rule_id).first()
        if row:
            row.vector_json = json.dumps(vec)
            row.indexed_text = idx_text
            row.embedding_model = model_name
            row.dimension = len(vec)
        else:
            db.add(
                RuleEmbedding(
                    rule_id=rule.rule_id,
                    embedding_model=model_name,
                    dimension=len(vec),
                    vector_json=json.dumps(vec),
                    indexed_text=idx_text,
                )
            )
        indexed += 1

    db.flush()
    if pg_ready:
        for (rule, _idx_text), vec in zip(pending, vectors):
            _sync_pgvector_row(db, table_name="rule_embeddings", id_col="rule_id", row_id=rule.rule_id, vec=vec)
        db.flush()
    return indexed


def index_document_paragraphs(db: Session, document_id: str) -> int:
    """Embed extracted DocumentParagraphs into ParagraphEmbedding (+ native pgvector when available)."""
    model_name, dim = get_active_embedder_info()
    paras = db.query(DocumentParagraph).filter_by(document_id=document_id).all()
    db.query(ParagraphEmbedding).filter_by(document_id=document_id).delete()
    if not paras:
        db.flush()
        return 0

    vectors = compute_embeddings_batch([p.redacted_text for p in paras], dim=dim)
    pg_ready = _is_pgvector_ready(db, "paragraph_embeddings")
    count = 0
    for p, vec in zip(paras, vectors):
        db.add(
            ParagraphEmbedding(
                paragraph_id=p.paragraph_id,
                document_id=p.document_id,
                organization_id=p.organization_id,
                embedding_model=model_name,
                dimension=len(vec),
                vector_json=json.dumps(vec),
            )
        )
        count += 1
    db.flush()
    if pg_ready:
        for p, vec in zip(paras, vectors):
            _sync_pgvector_row(db, table_name="paragraph_embeddings", id_col="paragraph_id", row_id=p.paragraph_id, vec=vec)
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
    mode: str = "hybrid",
    organization_id: Optional[str] = None,
    document_id: Optional[str] = None,
    log_retrieval: bool = True,
) -> List[Dict[str, Any]]:
    """Hybrid Native pgvector/Cosine + Sparse BM25 + RRF (k=60) Rule Retrieval with Traceability & Logging."""
    if mode not in {"hybrid", "dense", "sparse"}:
        mode = "hybrid"

    model_name, dim = get_active_embedder_info()
    if db.query(RuleEmbedding).count() == 0:
        index_all_rules(db)
        db.commit()

    query_vec = compute_embedding(query_text, dim=dim)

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

    candidates: List[tuple[ComplianceRule, RuleEmbedding]] = []
    dropped: List[Dict[str, Any]] = []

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

        missing_trace = [
            k
            for k, val in (
                ("rule_id", rule.rule_id),
                ("source_document", rule.source_document),
                ("clause_reference", rule.clause_reference),
                ("official_source_url", rule.official_source_url),
            )
            if not (val and str(val).strip())
        ]
        if missing_trace:
            dropped.append({"rule_id": rule.rule_id, "reason": f"missing traceability fields: {missing_trace}"})
            continue

        candidates.append((rule, emb))

    # 1. Dense cosine scoring: use PostgreSQL pgvector (<=>) natively when available, else Python fallback
    dense_scores: Dict[str, float] = {}
    cand_ids = [rule.rule_id for rule, _ in candidates]
    if cand_ids and len(query_vec) == 256 and _is_pgvector_ready(db, "rule_embeddings"):
        pg_rows = db.execute(
            text(
                "SELECT rule_id, 1.0 - (embedding <=> CAST(:qvec AS vector)) AS cosine_sim "
                "FROM rule_embeddings "
                "WHERE embedding IS NOT NULL AND embedding_model = :model"
            ),
            {"qvec": _vector_literal(query_vec), "model": model_name},
        ).fetchall()
        cand_id_set = set(cand_ids)
        for rid, cos_val in pg_rows:
            if rid in cand_id_set and cos_val is not None:
                dense_scores[rid] = round(max(-1.0, min(1.0, float(cos_val))), 6)

    for rule, emb in candidates:
        if rule.rule_id in dense_scores:
            continue
        rule_vec = json.loads(emb.vector_json)
        if len(rule_vec) != len(query_vec) or emb.embedding_model != model_name:
            rule_vec = compute_embedding(emb.indexed_text, dim=len(query_vec))
        dense_scores[rule.rule_id] = round(cosine_similarity(query_vec, rule_vec), 6)

    # 2. Sparse BM25 scoring
    bm25_map = bm25_scores(
        query_text,
        [(rule.rule_id, emb.indexed_text) for rule, emb in candidates],
    )

    dense_ranked = sorted(dense_scores.keys(), key=lambda rid: (-dense_scores[rid], rid))
    sparse_ranked = sorted(bm25_map.keys(), key=lambda rid: (-bm25_map[rid], rid))

    rankings: Dict[str, List[str]] = {}
    if mode in {"hybrid", "dense"}:
        rankings["dense"] = dense_ranked
    if mode in {"hybrid", "sparse"}:
        rankings["sparse"] = sparse_ranked

    fused = reciprocal_rank_fusion(rankings, k=RRF_K)
    cand_lookup = {rule.rule_id: (rule, emb) for rule, emb in candidates}

    ranked_rows: List[Dict[str, Any]] = []
    for rid, rrf_score, per_list_ranks in fused:
        rule, _emb = cand_lookup[rid]
        cos_val = dense_scores.get(rid, 0.0)
        bm25_val = bm25_map.get(rid, 0.0)
        doc_boost = 0.005 if rid in doc_mapped_rules else 0.0
        combined_score = round(rrf_score + doc_boost, 6)
        display_sim = round(min(0.99, max(0.0, cos_val * 0.70 + min(0.25, bm25_val * 0.03) + (0.08 if doc_boost else 0.0))), 4)

        ranked_rows.append(
            {
                "rule_id": rule.rule_id,
                "similarity_score": display_sim,
                "rrf_score": combined_score,
                "vector_cosine": round(cos_val, 4),
                "bm25_score": round(bm25_val, 4),
                "dense_rank": per_list_ranks.get("dense"),
                "sparse_rank": per_list_ranks.get("sparse"),
                "industry_category": rule.industry_category,
                "compliance_domain": rule.compliance_domain,
                "applicability_status": app_map.get(rule.rule_id, "Conditional/check"),
                "rule_description": rule.rule_description,
                "regulatory_authority": rule.regulatory_authority,
                "source_document": rule.source_document,
                "clause_reference": rule.clause_reference,
                "clause_text": rule.clause_text,
                "interpretation_note": rule.interpretation_note,
                "regulatory_source_id": rule.regulatory_source_id,
                "official_source_url": rule.official_source_url,
                "evaluation_type": rule.evaluation_type,
                "expected_evidence": rule.expected_evidence,
                "assessment_limitation": rule.assessment_limitation,
                "human_review_status": rule.human_review_status,
                "requirement_classification": rule.requirement_classification,
                "rule_obj": rule,
            }
        )

    ranked_rows.sort(key=lambda x: (-x["rrf_score"], -x["vector_cosine"], x["rule_id"]))
    top_hits = ranked_rows[:top_k]

    log_id: Optional[str] = None
    if log_retrieval:
        log_id = f"RTV-{uuid.uuid4().hex[:12].upper()}"
        db.add(
            RetrievalLog(
                log_id=log_id,
                organization_id=organization_id,
                document_id=document_id,
                operation="search",
                query_sha256=hashlib.sha256((query_text or "").encode("utf-8")).hexdigest(),
                query_length=len(query_text or ""),
                mode=mode,
                filters_json=json.dumps(
                    {
                        "industry_category": industry_category,
                        "domain_codes": domain_codes,
                        "document_type_name": document_type_name,
                        "top_k": top_k,
                    }
                ),
                results_json=json.dumps(
                    [
                        {
                            "rule_id": h["rule_id"],
                            "rrf_score": h["rrf_score"],
                            "dense_rank": h["dense_rank"],
                            "sparse_rank": h["sparse_rank"],
                        }
                        for h in top_hits
                    ]
                ),
                dropped_json=json.dumps(dropped),
            )
        )
        db.flush()

    for h in top_hits:
        h["retrieval_log_id"] = log_id

    return top_hits
