"""Tests for Ved Amte (Role 6): Document Processing, Heading Context, Segmentation, OCR & Error Handling."""

from __future__ import annotations

from pathlib import Path

import docx
import pytest

from app.processing.exceptions import CorruptedDocumentError, UnsupportedFormatError
from app.processing.pipeline import process_document_file


def test_ved_txt_heading_preservation_and_paragraph_ids(tmp_path: Path):
    sample = tmp_path / "policy.txt"
    sample.write_text(
        "Section 1: Governance Policy\n"
        "The Board shall establish a Risk Management Committee.\n\n"
        "Section 2: Data Privacy\n"
        "Customer PAN ABCDE1234F and email test@nbfc.in must be masked.",
        encoding="utf-8",
    )
    res = process_document_file(document_id="DOC-VED-1", file_path=sample, extension=".txt")
    assert res.section_count == 2
    assert res.paragraphs[0]["paragraph_id"] == "DOC-VED-1-P001-S0001"
    assert res.paragraphs[0]["heading_context"] == "Section 1: Governance Policy"
    assert res.paragraphs[1]["paragraph_id"] == "DOC-VED-1-P001-S0002"
    assert "[REDACTED_PAN]" in res.paragraphs[1]["redacted_text"]
    assert "[REDACTED_EMAIL]" in res.paragraphs[1]["redacted_text"]


def test_ved_docx_extraction_including_tables(tmp_path: Path):
    docx_path = tmp_path / "sop.docx"
    d = docx.Document()
    d.add_heading("LSP Due Diligence SOP", level=1)
    d.add_paragraph("Enhanced due diligence is performed prior to contract signing.")
    tbl = d.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "Control"
    tbl.rows[0].cells[1].text = "Pre-contractual approval"
    d.save(str(docx_path))

    res = process_document_file(document_id="DOC-VED-2", file_path=docx_path, extension=".docx")
    assert res.section_count >= 3
    assert any("Pre-contractual approval" in p["text"] for p in res.paragraphs)


def test_ved_corrupted_pdf_and_unsupported_extension_raise_clean_errors(tmp_path: Path):
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-body")
    with pytest.raises(CorruptedDocumentError):
        process_document_file(document_id="DOC-VED-BAD", file_path=bad_pdf, extension=".pdf")

    bad_ext = tmp_path / "file.exe"
    bad_ext.write_bytes(b"MZ")
    with pytest.raises(UnsupportedFormatError):
        process_document_file(document_id="DOC-VED-EXT", file_path=bad_ext, extension=".exe")
