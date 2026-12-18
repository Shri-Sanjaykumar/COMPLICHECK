"""Deterministic Semantic Feature-Hash Vectorizer + Pluggable HTTP Embedding Client.

Generates 256-dimensional L2-normalized dense embeddings combining word unigrams,
bigrams, and character 3-4-grams (capturing Indian regulatory terminology & stems)
with zero external dependencies—while supporting external OpenAI/HTTP embeddings
if COMPLICHECK_EMBEDDING_URL is configured.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from typing import List

import httpx

EMBEDDING_DIM = 256
EMBEDDING_MODEL_NAME = "complicheck-hybrid-256"

_STOPWORDS = {
    "the", "and", "for", "with", "that", "must", "from", "into", "this", "each",
    "under", "only", "when", "have", "will", "not", "all", "are", "was", "were",
    "any", "such", "may", "shall", "being", "been", "other", "than", "their",
}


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
        resp = httpx.post(ext_url, json={"input": text[:8000]}, timeout=20.0)
        resp.raise_for_status()
        vec = resp.json()["embedding"]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    vec = [0.0] * dim
    words = [w for w in re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if w not in _STOPWORDS]
    if not words:
        return vec

    # 1. Word unigrams (weight 2.0)
    for w in words:
        idx, sign = _signed_hash_bucket(f"w:{w}", dim)
        vec[idx] += 2.0 * sign

    # 2. Word bigrams (weight 1.5)
    for i in range(len(words) - 1):
        idx, sign = _signed_hash_bucket(f"b:{words[i]}_{words[i + 1]}", dim)
        vec[idx] += 1.5 * sign

    # 3. Character 4-grams (weight 0.8) for morphological similarity (cyber/cybersecurity, consent/consented)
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
