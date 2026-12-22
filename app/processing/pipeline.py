"""Unified Document Processing Pipeline (PyMuPDF Text-Block PDF, DOCX, TXT/MD, OCR & Metadata Preservation)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import docx
import pymupdf
from pypdf import PdfReader

from app.processing.exceptions import (
    CorruptedDocumentError,
    EncryptedPDFError,
    ScannedPDFRequiresOCRError,
    UnsupportedFormatError,
)
from app.processing.ocr import is_ocr_available, ocr_pdf_page
from app.processing.segmenter import segment_text_into_paragraphs
from app.security.pii_redactor import redact_pii_text


@dataclass
class ProcessingResult:
    document_id: str
    page_count: int
    section_count: int
    ocr_pages: List[int] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    paragraphs: List[Dict[str, Any]] = field(default_factory=list)


def _extract_pdf_pages_pymupdf(file_path: Path) -> List[Dict[str, Any]]:
    """Primary PDF extractor using PyMuPDF reading-order text blocks."""
    try:
        document = pymupdf.open(str(file_path))
    except Exception as exc:
        raise CorruptedDocumentError(f"Failed to parse PDF structure: {exc}") from exc

    pages: List[Dict[str, Any]] = []
    try:
        if document.needs_pass:
            raise EncryptedPDFError("PDF is password-protected/encrypted; decrypt before uploading.")
        if document.page_count == 0:
            raise CorruptedDocumentError("PDF contains zero pages.")

        for page_index, page in enumerate(document):
            page_text = (page.get_text("text", sort=True) or "").strip()
            raw_blocks = page.get_text("blocks", sort=True)
            text_blocks = [
                block[4].strip()
                for block in raw_blocks
                if len(block) > 6 and block[6] == 0 and str(block[4]).strip()
            ]
            pages.append(
                {
                    "page_number": page_index + 1,
                    "text": page_text,
                    "text_blocks": text_blocks,
                }
            )
    except (EncryptedPDFError, CorruptedDocumentError):
        raise
    except Exception as exc:
        raise CorruptedDocumentError(f"Failed to extract PDF pages: {exc}") from exc
    finally:
        document.close()

    return pages


def _extract_pdf_pages_pypdf_fallback(file_path: Path) -> List[Dict[str, Any]]:
    """Fallback PDF extractor via pypdf."""
    try:
        reader = PdfReader(str(file_path))
    except Exception as exc:
        raise CorruptedDocumentError(f"Failed to parse PDF structure: {exc}") from exc

    if reader.is_encrypted:
        raise EncryptedPDFError("PDF is password-protected/encrypted; decrypt before uploading.")
    if len(reader.pages) == 0:
        raise CorruptedDocumentError("PDF contains zero pages.")

    pages: List[Dict[str, Any]] = []
    for page_num, page in enumerate(reader.pages, 1):
        try:
            raw_txt = (page.extract_text() or "").strip()
        except Exception:
            raw_txt = ""
        pages.append({"page_number": page_num, "text": raw_txt, "text_blocks": None})
    return pages


def process_document_file(
    *,
    document_id: str,
    file_path: Path,
    extension: str,
) -> ProcessingResult:
    """Extract text, preserve page numbers, segment into unique paragraph IDs, and handle errors cleanly."""
    ext = extension.lower()
    if ext not in {".pdf", ".docx", ".txt", ".md"}:
        raise UnsupportedFormatError(f"Unsupported extension '{ext}' for document processing.")

    paragraphs_out: List[Dict[str, Any]] = []
    ocr_pages: List[int] = []
    warnings: List[str] = []
    section_idx = 0
    page_count = 1
    current_heading = "General"

    if ext == ".pdf":
        try:
            pages = _extract_pdf_pages_pymupdf(file_path)
        except (EncryptedPDFError, CorruptedDocumentError):
            raise
        except Exception:
            pages = _extract_pdf_pages_pypdf_fallback(file_path)

        page_count = max(len(pages), 1)
        empty_pages: List[int] = []

        for p_info in pages:
            page_num = p_info["page_number"]
            raw_txt = (p_info.get("text") or "").strip()
            text_blocks = p_info.get("text_blocks")
            used_ocr = False

            if len(raw_txt) < 15:
                ocr_txt = ocr_pdf_page(file_path, page_num)
                if ocr_txt:
                    raw_txt = ocr_txt
                    text_blocks = None
                    used_ocr = True
                    ocr_pages.append(page_num)
                else:
                    empty_pages.append(page_num)
                    continue

            sources = text_blocks if text_blocks else [raw_txt]
            for block_txt in sources:
                for seg in segment_text_into_paragraphs(block_txt, initial_heading=current_heading):
                    current_heading = seg["heading_context"]
                    section_idx += 1
                    paragraphs_out.append(
                        {
                            "paragraph_id": f"{document_id}-P{page_num:03d}-S{section_idx:04d}",
                            "page_number": page_num,
                            "section_index": section_idx,
                            "heading_context": seg["heading_context"],
                            "text": seg["text"],
                            "redacted_text": redact_pii_text(seg["text"]),
                            "char_count": seg["char_count"],
                            "word_count": seg["word_count"],
                            "is_ocr": used_ocr,
                        }
                    )

        if not paragraphs_out and empty_pages:
            if not is_ocr_available():
                raise ScannedPDFRequiresOCRError(
                    f"PDF pages {empty_pages} appear to be scanned images and OCR (pytesseract/pdf2image) is not configured."
                )
            raise ScannedPDFRequiresOCRError(f"No readable text found on scanned PDF pages {empty_pages}.")

        if empty_pages:
            warnings.append(f"No text extracted from page(s): {empty_pages} (possibly blank or image-only).")

    elif ext == ".docx":
        try:
            document = docx.Document(str(file_path))
        except Exception as exc:
            raise CorruptedDocumentError(f"Failed to parse DOCX file: {exc}") from exc

        for p in document.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            style_name = (p.style.name if p.style else "") or ""
            if "Heading" in style_name or "Title" in style_name:
                current_heading = t[:120]
            for seg in segment_text_into_paragraphs(t, initial_heading=current_heading):
                current_heading = seg["heading_context"]
                section_idx += 1
                paragraphs_out.append(
                    {
                        "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                        "page_number": 1,
                        "section_index": section_idx,
                        "heading_context": current_heading,
                        "text": seg["text"],
                        "redacted_text": redact_pii_text(seg["text"]),
                        "char_count": seg["char_count"],
                        "word_count": seg["word_count"],
                        "is_ocr": False,
                    }
                )
        for tbl in document.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip())
                if row_txt:
                    section_idx += 1
                    paragraphs_out.append(
                        {
                            "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                            "page_number": 1,
                            "section_index": section_idx,
                            "heading_context": "Table Extract",
                            "text": row_txt,
                            "redacted_text": redact_pii_text(row_txt),
                            "char_count": len(row_txt),
                            "word_count": len(row_txt.split()),
                            "is_ocr": False,
                        }
                    )

    else:  # .txt / .md
        raw_txt = file_path.read_text(encoding="utf-8-sig")
        for seg in segment_text_into_paragraphs(raw_txt, initial_heading=current_heading):
            current_heading = seg["heading_context"]
            section_idx += 1
            paragraphs_out.append(
                {
                    "paragraph_id": f"{document_id}-P001-S{section_idx:04d}",
                    "page_number": 1,
                    "section_index": section_idx,
                    "heading_context": seg["heading_context"],
                    "text": seg["text"],
                    "redacted_text": redact_pii_text(seg["text"]),
                    "char_count": seg["char_count"],
                    "word_count": seg["word_count"],
                    "is_ocr": False,
                }
            )

    return ProcessingResult(
        document_id=document_id,
        page_count=page_count,
        section_count=len(paragraphs_out),
        ocr_pages=ocr_pages,
        warnings=warnings,
        paragraphs=paragraphs_out,
    )
