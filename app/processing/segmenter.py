"""Heading-aware, clause-preserving paragraph segmentation module."""

from __future__ import annotations

import re
from typing import Any, Dict, List

_HEADING_RE = re.compile(
    r"^(?:Section\s+\d+[^\n]*|Chapter\s+[IVXLC0-9]+[^\n]*|Part\s+[A-Z0-9]+[^\n]*|Para(?:graph)?\s+\d+[^\n]*|Rule\s+\d+[^\n]*|\d+(?:\.\d+)*\s+[A-Z][A-Za-z\s\-&,]{2,80}|[A-Z][A-Z\s\-&/]{4,60})$"
)

MAX_PARAGRAPH_CHARS = 1500


def _clean_whitespace(text: str) -> str:
    """Normalize internal spaces/tabs per line while collapsing soft newlines inside a paragraph."""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines() if ln.strip()]
    return " ".join(lines).strip()


def _split_oversized_block(text: str, max_chars: int = MAX_PARAGRAPH_CHARS) -> List[str]:
    if len(text) <= max_chars:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: List[str] = []
    current = ""
    for sent in sentences:
        if len(current) + len(sent) + 1 <= max_chars:
            current = f"{current} {sent}".strip()
        else:
            if current:
                chunks.append(current)
            if len(sent) <= max_chars:
                current = sent
            else:
                for i in range(0, len(sent), max_chars):
                    chunks.append(sent[i : i + max_chars].strip())
                current = ""
    if current:
        chunks.append(current)
    return chunks or [text[:max_chars]]


def segment_text_into_paragraphs(
    page_text: str,
    initial_heading: str = "General",
) -> List[Dict[str, Any]]:
    """Split page/block text into structured paragraphs while preserving heading context."""
    cleaned = (page_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        return []

    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n+", cleaned) if b.strip()]
    if len(raw_blocks) == 1 and "\n" in raw_blocks[0]:
        lines = [ln.strip() for ln in raw_blocks[0].splitlines() if ln.strip()]
        grouped: List[str] = []
        buf: List[str] = []
        for ln in lines:
            if _HEADING_RE.match(ln) and buf:
                grouped.append("\n".join(buf))
                buf = [ln]
            else:
                buf.append(ln)
        if buf:
            grouped.append("\n".join(buf))
        raw_blocks = grouped

    results: List[Dict[str, Any]] = []
    current_heading = initial_heading or "General"

    for block in raw_blocks:
        lines_in_block = [re.sub(r"[ \t]+", " ", ln).strip() for ln in block.splitlines() if ln.strip()]
        if not lines_in_block:
            continue
        first_line = lines_in_block[0]
        if _HEADING_RE.match(first_line):
            current_heading = first_line[:120]

        normalized_block = _clean_whitespace("\n".join(lines_in_block))
        if not normalized_block:
            continue

        for piece in _split_oversized_block(normalized_block):
            words = re.findall(r"\S+", piece)
            results.append(
                {
                    "text": piece,
                    "heading_context": current_heading,
                    "char_count": len(piece),
                    "word_count": len(words),
                }
            )

    return results
