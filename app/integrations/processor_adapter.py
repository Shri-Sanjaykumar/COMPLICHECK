"""Integration Adapter for Ved Amte's Document Processing Module (Role 6).

Supports:
  1. External HTTP microservice (when COMPLICHECK_PROCESSOR_SERVICE_URL is set)
  2. Built-in local PDF/DOCX/TXT page-preserving paragraph extractor matching Ved's contract.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Dict, List

import docx
import httpx
from pypdf import PdfReader

from app.config import settings
from app.security.pii_redactor import redact_pii_text


def _split_paragraphs(text: str) -> List[str]:
    blocks = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    if blocks:
        return blocks
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines if lines else ([text.strip()] if text.strip() else [])


def extract_paragraphs_for_document(
    *,
    document_id: str,
    file_path: Path,
    extension: str,
) -> List[Dict[str, Any]]:
    """Call Ved's processing service or run built-in page/paragraph extraction."""
    if settings.processor_service_url:
        url = settings.processor_service_url.rstrip("/") + "/process"
        with open(file_path, "rb") as f:
            resp = httpx.post(
                url,
                data={"document_id": document_id},
                files={"file": (file_path.name, f)},
                timeout=30.0,
            )
        resp.raise_for_status()
        data = resp.json()
        return data.get("paragraphs", data)

    ext = extension.lower()
    paragraphs: List[Dict[str, Any]] = []
    section_idx = 0

    if ext == ".pdf":
        reader = PdfReader(str(file_path))
        for page_num, page in enumerate(reader.pages, 1):
            page_txt = (page.extract_text() or "").strip()
            if not page_txt:
                continue
            for block in _split_paragraphs(page_txt):
                section_idx += 1
                paragraphs.append(
                    {
                        "paragraph_id": f"{document_id}-P{page_num:03d}-S{section_idx:04d}",
                        "page_number": page_num,
                        "section_index": section_idx,
                        "text": block,
                        "redacted_text": redact_pii_text(block),
                        "char_count": len(block),
                    }
                )
    elif ext == ".docx":
        document = docx.Document(str(file_path))
        for p in document.paragraphs:
            t = p.text.strip()
            if t:
                section_idx += 1
                paragraphs.append(
                    {
                        "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                        "page_number": 1,
                        "section_index": section_idx,
                        "text": t,
                        "redacted_text": redact_pii_text(t),
                        "char_count": len(t),
                    }
                )
        for tbl in document.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip())
                if row_txt:
                    section_idx += 1
                    paragraphs.append(
                        {
                            "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                            "page_number": 1,
                            "section_index": section_idx,
                            "text": row_txt,
                            "redacted_text": redact_pii_text(row_txt),
                            "char_count": len(row_txt),
                        }
                    )
    else:
        raw_txt = file_path.read_text(encoding="utf-8")
        for block in _split_paragraphs(raw_txt):
            section_idx += 1
            paragraphs.append(
                {
                    "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                    "page_number": 1,
                    "section_index": section_idx,
                    "text": block,
                    "redacted_text": redact_pii_text(block),
                    "char_count": len(block),
                }
            )

    return paragraphs
