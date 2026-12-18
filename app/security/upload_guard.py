"""Secure File Upload Validation (Magic-Byte Verification, Filename Sanitization, SHA-256)."""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, status

from app.config import settings

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


@dataclass
class ValidatedUpload:
    safe_original_name: str
    extension: str
    stored_path: Path
    file_size_bytes: int
    sha256_hash: str
    raw_bytes: bytes


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal and unsafe characters from user-supplied filenames."""
    base = Path(filename or "uploaded_document.txt").name
    cleaned = re.sub(r"[^A-Za-z0-9._\-\s]", "_", base).strip()
    return cleaned[:200] or "uploaded_document.txt"


def validate_magic_bytes(ext: str, raw_bytes: bytes) -> None:
    """Verify file signatures match extension to block disguised executables/scripts."""
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    if ext == ".pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid PDF signature: file bytes do not match %PDF- header.",
            )
    elif ext == ".docx":
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid DOCX signature: file is not a valid OOXML ZIP container.",
            )
    elif ext in {".txt", ".md"}:
        if b"\x00" in raw_bytes[:4096]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Binary/null bytes detected in text upload.",
            )
        try:
            raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Text files must be valid UTF-8: {exc}",
            )


def validate_and_store_upload(
    *,
    organization_id: str,
    filename: str,
    raw_bytes: bytes,
) -> ValidatedUpload:
    """Validate extension, size, magic bytes, compute SHA-256, and store under isolated org dir."""
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    size = len(raw_bytes)
    if size > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size ({size} bytes) exceeds maximum limit ({settings.max_upload_bytes} bytes / 20 MB).",
        )

    validate_magic_bytes(ext, raw_bytes)
    sha256_hash = hashlib.sha256(raw_bytes).hexdigest()

    org_dir = Path(settings.storage_dir) / organization_id
    org_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{ext}"
    stored_path = org_dir / stored_name
    stored_path.write_bytes(raw_bytes)

    return ValidatedUpload(
        safe_original_name=safe_name,
        extension=ext,
        stored_path=stored_path,
        file_size_bytes=size,
        sha256_hash=sha256_hash,
        raw_bytes=raw_bytes,
    )
