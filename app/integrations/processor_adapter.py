"""Integration Adapter for Ved Amte's Document Processing Module (Role 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import httpx

from app.config import settings
from app.processing.pipeline import process_document_file


def extract_paragraphs_for_document(
    *,
    document_id: str,
    file_path: Path,
    extension: str,
) -> List[Dict[str, Any]]:
    """Call external processor service if configured, otherwise run built-in Ved pipeline."""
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

    result = process_document_file(
        document_id=document_id,
        file_path=file_path,
        extension=extension,
    )
    return result.paragraphs
