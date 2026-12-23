"""Semantic Vectorizer: Offline Neural SentenceTransformer (when enabled) + Deterministic Hybrid 256d + HTTP Adapter."""

from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache
from typing import List

import httpx

EMBEDDING_DIM = 256
EMBEDDING_MODEL_NAME = "complicheck-hybrid-256"

_STOPWORDS = {
    "the", "and", "for", "with", "that", "must", "from", "into", "this", "each",
    "under", "only", "when", "have", "will", "not", "all", "are", "was", "were",
    "any", "such", "may", "shall", "being", "been", "other", "than", "their",
}


def get_active_embedder_info() -> tuple[str, int]:
    mode = os.environ.get("COMPLICHECK_EMBEDDER_MODE", "hybrid").strip().lower()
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


def _signed_hash_bucket(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % dim
    sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
    return idx, sign


def compute_embedding(text: str, dim: int = EMBEDDING_DIM) -> List[float]:
    """Compute an L2-normalized semantic vector for regulatory text or document paragraphs."""
    ext_url = os.environ.get("COMPLICHECK_EMBEDDING_URL", "").strip()
    if ext_url:
        with httpx.Client(timeout=20.0, trust_env=False) as client:
            resp = client.post(ext_url, json={"input": text[:8000]})
        resp.raise_for_status()
        vec = resp.json()["embedding"]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    mode = os.environ.get("COMPLICHECK_EMBEDDER_MODE", "hybrid").strip().lower()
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

    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0.0:
        return vec
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Cosine similarity for L2-normalized vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    return max(-1.0, min(1.0, dot))
