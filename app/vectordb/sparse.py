"""BM25 Sparse Lexical Scoring & Deterministic Reciprocal Rank Fusion (RRF, k=60)."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, List, Sequence, Tuple

BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


def tokenize(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]{2,}", (text or "").lower())


def bm25_scores(
    query_text: str,
    corpus_docs: Sequence[Tuple[str, str]],
    *,
    k1: float = BM25_K1,
    b: float = BM25_B,
) -> Dict[str, float]:
    """Compute real corpus-wide BM25 lexical scores for candidate (doc_id, text) pairs."""
    if not corpus_docs:
        return {}
    q_tokens = tokenize(query_text)
    if not q_tokens:
        return {doc_id: 0.0 for doc_id, _ in corpus_docs}

    tokenized_docs: List[Tuple[str, Counter[str], int]] = []
    df: Counter[str] = Counter()
    total_len = 0

    for doc_id, txt in corpus_docs:
        toks = tokenize(txt)
        tf = Counter(toks)
        total_len += len(toks)
        for t in tf:
            df[t] += 1
        tokenized_docs.append((doc_id, tf, len(toks)))

    n_docs = len(tokenized_docs)
    avg_dl = (total_len / n_docs) or 1.0
    scores: Dict[str, float] = {}

    for doc_id, tf, dl in tokenized_docs:
        s = 0.0
        for qt in q_tokens:
            freq = tf.get(qt, 0)
            if freq <= 0:
                continue
            doc_freq = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * (dl / avg_dl))
            s += idf * ((freq * (k1 + 1.0)) / (denom or 1.0))
        scores[doc_id] = round(s, 6)
    return scores


def reciprocal_rank_fusion(
    rankings: Dict[str, List[str]],
    *,
    k: int = RRF_K,
) -> List[Tuple[str, float, Dict[str, int]]]:
    """Fuse ranked ID lists deterministically via RRF (ties broken alphabetically by ID)."""
    fused: Dict[str, float] = {}
    ranks: Dict[str, Dict[str, int]] = {}
    for list_name, ordered_ids in rankings.items():
        for rank_pos, item_id in enumerate(ordered_ids, start=1):
            fused[item_id] = fused.get(item_id, 0.0) + 1.0 / (k + rank_pos)
            ranks.setdefault(item_id, {})[list_name] = rank_pos

    return [
        (item_id, round(fused[item_id], 6), ranks[item_id])
        for item_id in sorted(fused, key=lambda x: (-fused[x], x))
    ]
