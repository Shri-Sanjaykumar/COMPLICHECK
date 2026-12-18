"""Structured exceptions for unreadable, encrypted, corrupted, or scanned documents."""

from __future__ import annotations


class DocumentProcessingError(RuntimeError):
    """Base error for document extraction failures."""


class EncryptedPDFError(DocumentProcessingError):
    """Raised when a PDF is password-protected and cannot be read without decryption."""


class CorruptedDocumentError(DocumentProcessingError):
    """Raised when a PDF or DOCX file cannot be parsed due to structural corruption."""


class ScannedPDFRequiresOCRError(DocumentProcessingError):
    """Raised when a PDF contains image-only pages and no OCR engine is available."""


class UnsupportedFormatError(DocumentProcessingError):
    """Raised for unsupported document extensions."""
