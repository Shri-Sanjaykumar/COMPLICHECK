"""Semantic Vectorizer: OpenAI Embeddings (256d), Offline SentenceTransformer, HTTP Adapter & Hybrid 256d."""

from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache
from typing import List

import httpx

from app.config import settings

EMBEDDING_DIM = 256
EMBEDDING_MODEL_NAME = "complicheck-hybrid-256"

_STOPWORDS = {
    "the", "and", "for", "with", "that", "must", "from", "into", "this", "each",
    "under", "only", "when", "have", "will", "not", "all", "are", "was", "were",
    "any", "such", "may", "shall", "being", "been", "other", "than", "their",
}


def get_active_embedder_info() -> tuple[str, int]:
    mode = settings.resolved_embedder_mode
    if mode == "openai" and settings.resolved_openai_api_key:
        return settings.openai_embedding_model, EMBEDDING_DIM
    if mode == "sentence_transformer":
        model_id = os.environ.get("COMPLICHECK_ST_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        st = _load_offline_st(model_id)
        return model_id, int(st.get_sentence_embedding_dimension() or 384)
    return EMBEDDING_MODEL_NAME, EMBEDDING_DIM


@lru_cache(maxsize=2)
def _load_offline_st(model_id: str):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_id, device="cpu", local_files_only=True)


def _normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return [0.0 for _ in vec]
    return [round(float(v) / norm, 6) for v in vec]


def _signed_hash_bucket(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % dim
    sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
    return idx, sign


def _openai_embeddings_batch(texts: List[str], dim: int = EMBEDDING_DIM) -> List[List[float]]:
    api_key = settings.resolved_openai_api_key
    if not api_key:
        raise RuntimeError("OpenAI embeddings selected but COMPLICHECK_OPENAI_API_KEY is not set.")
    cleaned = [(t or " ")[:8000] for t in texts]
    url = settings.openai_base_url.rstrip("/") + "/embeddings"
    payload = {
        "model": settings.openai_embedding_model,
        "input": cleaned,
        "dimensions": dim,
    }
    with httpx.Client(timeout=45.0, trust_env=False) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"OpenAI Embeddings API error ({resp.status_code}): {resp.text[:300]}")
    data = resp.json().get("data", [])
    ordered = sorted(data, key=lambda item: item.get("index", 0))
    return [_normalize(item["embedding"]) for item in ordered]


def compute_embeddings_batch(texts: List[str], dim: int = EMBEDDING_DIM) -> List[List[float]]:
    """Batch-compute L2-normalized vectors efficiently across OpenAI, SentenceTransformer, or Hybrid 256d."""
    if not texts:
        return []
    ext_url = os.environ.get("COMPLICHECK_EMBEDDING_URL", "").strip()
    if ext_url:
        return [compute_embedding(t, dim=dim) for t in texts]

    mode = settings.resolved_embedder_mode
    if mode == "openai" and settings.resolved_openai_api_key:
        return _openai_embeddings_batch(texts, dim=dim)

    if mode == "sentence_transformer":
        model_id = os.environ.get("COMPLICHECK_ST_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        st = _load_offline_st(model_id)
        rows = st.encode([t or "" for t in texts], normalize_embeddings=True)
        return [[round(float(x), 6) for x in r.tolist()] for r in rows]

    return [compute_embedding(t, dim=dim) for t in texts]


def compute_embedding(text: str, dim: int = EMBEDDING_DIM) -> List[float]:
    """Compute an L2-normalized semantic vector for regulatory text or document paragraphs."""
    ext_url = os.environ.get("COMPLICHECK_EMBEDDING_URL", "").strip()
    if ext_url:
        with httpx.Client(timeout=20.0, trust_env=False) as client:
            resp = client.post(ext_url, json={"input": (text or "")[:8000]})
        resp.raise_for_status()
        return _normalize(resp.json()["embedding"])

    mode = settings.resolved_embedder_mode
    if mode == "openai" and settings.resolved_openai_api_key:
        return _openai_embeddings_batch([text], dim=dim)[0]

    if mode == "sentence_transformer":
        model_id = os.environ.get("COMPLICHECK_ST_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        st = _load_offline_st(model_id)
        raw = st.encode([text or ""], normalize_embeddings=True)[0]
        return [round(float(x), 6) for x in raw.tolist()]

    vec = [0.0] * dim
    words = [w for w in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if w not in _STOPWORDS]
    if not words:
        return vec

    for w in words:
        idx, sign = _signed_hash_bucket(f"w:{w}", dim)
        vec[idx] += 2.0 * sign

    for i in range(len(words) - 1):
        idx, sign = _signed_hash_bucket(f"b:{words[i]}_{words[i + 1]}", dim)
        vec[idx] += 1.5 * sign

    for w in words:
        if len(w) >= 4:
            for j in range(len(w) - 3):
                idx, sign = _signed_hash_bucket(f"c:{w[j:j+4]}", dim)
                vec[idx] += 0.8 * sign

    return _normalize(vec)


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Cosine similarity for L2-normalized vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    return max(-1.0, min(1.0, dot))
