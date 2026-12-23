"""Adapter Bridge for External Vector Retrieval & Client Database Package (PostgreSQL + Qdrant Mode)."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional


def external_retrieval_available() -> bool:
    """Check whether external PostgreSQL + Qdrant retrieval environment variables are configured."""
    return bool(os.environ.get("COMPLICHECK_EXT_DB_URL") and os.environ.get("QDRANT_URL"))


def query_external_retrieval_service(
    *,
    query_text: str,
    category: Optional[str] = None,
    domains: Optional[List[str]] = None,
    document_types: Optional[List[str]] = None,
    top_k: int = 5,
    mode: str = "hybrid",
    include_drafts: bool = True,
) -> List[Dict[str, Any]]:
    """Bridge optional external complicheck_db.RetrievalService if configured in production."""
    from complicheck_db.config import get_qdrant_client
    from complicheck_db.embedding import load_embedder
    from complicheck_db.retrieval import Filters, RetrievalService
    from sqlalchemy import create_engine

    db_url = os.environ["COMPLICHECK_EXT_DB_URL"]
    embed_kind = os.environ.get("COMPLICHECK_EXT_EMBEDDER", "local")
    engine = create_engine(db_url)
    qdrant = get_qdrant_client()
    embedder = load_embedder(
        embed_kind,
        os.environ.get("E5_MODEL_ID"),
        int(os.environ["E5_DIM"]) if os.environ.get("E5_DIM") else None,
        os.environ.get("E5_MODEL_PATH"),
    )
    svc = RetrievalService(
        engine,
        qdrant,
        embedder,
        development_mode=include_drafts,
    )
    hits = svc.search(
        query_text,
        top_k=top_k,
        filters=Filters(
            category=category,
            domains=domains or None,
            document_types=document_types or None,
        ),
        include_drafts=include_drafts,
        mode=mode,
    )
    return [h.to_dict() for h in hits]
