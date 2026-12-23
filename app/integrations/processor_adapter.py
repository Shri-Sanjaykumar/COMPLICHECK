"""Integration Adapter for the Document Processing Module (Built-in Pipeline or External Microservice)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import httpx

from app.config import settings
from app.processing.pipeline import process_document_file
from app.security.pii_redactor import redact_pii_text


def _normalize_external_paragraphs(document_id: str, payload: Any) -> List[Dict[str, Any]]:
    """Normalize both {"paragraphs": [...]} and {"status": "success", "data": {"paragraphs": [...]}} payloads."""
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), dict) and "paragraphs" in payload["data"]:
            raw_list = payload["data"]["paragraphs"]
        elif "paragraphs" in payload:
            raw_list = payload["paragraphs"]
        else:
            raw_list = []
    elif isinstance(payload, list):
        raw_list = payload
    else:
        raw_list = []

    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_list, start=1):
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        page_num = int(item.get("page_number") or 1)
        sec_idx = int(item.get("section_index") or item.get("paragraph_index") or idx)
        pid = str(item.get("paragraph_id") or f"{document_id}-P{page_num:03d}-S{sec_idx:04d}")
        normalized.append(
            {
                "paragraph_id": pid,
                "page_number": page_num,
                "section_index": sec_idx,
                "heading_context": item.get("heading_context") or "General",
                "text": text,
                "redacted_text": item.get("redacted_text") or redact_pii_text(text),
                "char_count": int(item.get("char_count") or len(text)),
                "word_count": int(item.get("word_count") or len(text.split())),
                "is_ocr": bool(item.get("is_ocr", False)),
            }
        )
    return normalized


def extract_paragraphs_for_document(
    *,
    document_id: str,
    file_path: Path,
    extension: str,
) -> List[Dict[str, Any]]:
    """Call external processor service if configured, otherwise run built-in document processing pipeline."""
    ext = extension.lower()
    if settings.processor_service_url:
        base_url = settings.processor_service_url.rstrip("/")
        # If wired directly to a PDF-only microservice (/api/documents/process-pdf), handle non-PDFs locally
        if base_url.endswith("/process-pdf") and ext != ".pdf":
            return process_document_file(
                document_id=document_id,
                file_path=file_path,
                extension=ext,
            ).paragraphs

        target_url = (
            base_url
            if base_url.endswith(("/process", "/process-pdf"))
            else f"{base_url}/process"
        )
        try:
            with open(file_path, "rb") as f, httpx.Client(timeout=30.0, trust_env=False) as client:
                resp = client.post(
                    target_url,
                    data={"document_id": document_id},
                    files={"file": (file_path.name, f)},
                )
            resp.raise_for_status()
            return _normalize_external_paragraphs(document_id, resp.json())
        except httpx.HTTPError as exc:
            raise RuntimeError(f"External document processing service error: {exc}") from exc

    result = process_document_file(
        document_id=document_id,
        file_path=file_path,
        extension=ext,
    )
    return result.paragraphs
