"""Vector Database & Hybrid BM25 + RRF Semantic Rule Retrieval Module."""

from app.vectordb.embeddings import (
    EMBEDDING_DIM,
    EMBEDDING_MODEL_NAME,
    compute_embedding,
    cosine_similarity,
    get_active_embedder_info,
)
from app.vectordb.sparse import BM25_B, BM25_K1, RRF_K, bm25_scores, reciprocal_rank_fusion
from app.vectordb.vector_store import (
    index_all_rules,
    index_document_paragraphs,
    semantic_rule_search,
)

__all__ = [
    "EMBEDDING_DIM",
    "EMBEDDING_MODEL_NAME",
    "BM25_K1",
    "BM25_B",
    "RRF_K",
    "compute_embedding",
    "cosine_similarity",
    "get_active_embedder_info",
    "bm25_scores",
    "reciprocal_rank_fusion",
    "index_all_rules",
    "index_document_paragraphs",
    "semantic_rule_search",
]
