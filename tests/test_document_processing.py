"""Tests for Document Processing Pipeline: PyMuPDF Blocks, Heading Context, Segmentation, OCR & Error Handling."""

from __future__ import annotations

import base64
from pathlib import Path

import docx
import pymupdf
import pytest

from app.processing.exceptions import (
    CorruptedDocumentError,
    EncryptedPDFError,
    ScannedPDFRequiresOCRError,
    UnsupportedFormatError,
)
from app.processing.pipeline import process_document_file


def test_txt_heading_preservation_bom_whitespace_and_paragraph_ids(tmp_path: Path):
    sample = tmp_path / "policy.txt"
    sample.write_text(
        "\ufeffSection 1: Governance Policy\n"
        "The Board shall establish a Risk Management Committee.\n\n"
        "Section 2: Data Privacy\n"
        "Customer   PAN ABCDE1234F and email test@nbfc.in must be masked.",
        encoding="utf-8",
    )
    res = process_document_file(document_id="DOC-PROC-1", file_path=sample, extension=".txt")
    assert res.section_count == 2
    assert res.paragraphs[0]["paragraph_id"] == "DOC-PROC-1-P001-S0001"
    assert res.paragraphs[0]["heading_context"] == "Section 1: Governance Policy"
    assert res.paragraphs[1]["paragraph_id"] == "DOC-PROC-1-P001-S0002"
    assert "Customer PAN" in res.paragraphs[1]["text"]
    assert "[REDACTED_PAN]" in res.paragraphs[1]["redacted_text"]
    assert "[REDACTED_EMAIL]" in res.paragraphs[1]["redacted_text"]


def test_pymupdf_multi_block_multi_page_and_heading_continuity(tmp_path: Path):
    pdf_path = tmp_path / "multi_blocks.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Section 1: Governance Charter")
    p1.insert_text((72, 140), "Quarterly liquidity risk review by Board Risk Management Committee.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Customer phone 9876543210 is protected under Data Privacy.")
    doc.save(str(pdf_path))
    doc.close()

    res = process_document_file(document_id="DOC-PYMUPDF", file_path=pdf_path, extension=".pdf")
    assert res.page_count == 2
    assert res.section_count == 3
    assert res.paragraphs[0]["page_number"] == 1
    assert res.paragraphs[1]["page_number"] == 1
    assert res.paragraphs[1]["heading_context"] == "Section 1: Governance Charter"
    assert res.paragraphs[2]["page_number"] == 2
    assert "[REDACTED_PHONE]" in res.paragraphs[2]["redacted_text"]


def test_docx_extraction_including_tables(tmp_path: Path):
    docx_path = tmp_path / "sop.docx"
    d = docx.Document()
    d.add_heading("LSP Due Diligence SOP", level=1)
    d.add_paragraph("Enhanced due diligence is performed prior to contract signing.")
    tbl = d.add_table(rows=1, cols=2)
    tbl.rows[0].cells[0].text = "Control"
    tbl.rows[0].cells[1].text = "Pre-contractual approval"
    d.save(str(docx_path))

    res = process_document_file(document_id="DOC-PROC-2", file_path=docx_path, extension=".docx")
    assert res.section_count >= 3
    assert any("Pre-contractual approval" in p["text"] for p in res.paragraphs)


def test_scanned_encrypted_corrupted_and_unsupported_files_raise_clean_errors(tmp_path: Path):
    # 1. Image-only scanned PDF
    png_data = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
        "/x8AAwMCAO+/WioAAAAASUVORK5CYII="
    )
    scanned_pdf = tmp_path / "scanned.pdf"
    sdoc = pymupdf.open()
    spage = sdoc.new_page()
    spage.insert_image(spage.rect, stream=png_data)
    sdoc.save(str(scanned_pdf))
    sdoc.close()
    with pytest.raises(ScannedPDFRequiresOCRError):
        process_document_file(document_id="DOC-SCAN", file_path=scanned_pdf, extension=".pdf")

    # 2. Password-protected PDF
    enc_pdf = tmp_path / "encrypted.pdf"
    edoc = pymupdf.open()
    epage = edoc.new_page()
    epage.insert_text((72, 72), "Confidential policy text.")
    edoc.save(str(enc_pdf), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner123", user_pw="user123")
    edoc.close()
    with pytest.raises(EncryptedPDFError):
        process_document_file(document_id="DOC-ENC", file_path=enc_pdf, extension=".pdf")

    # 3. Corrupted PDF
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-body")
    with pytest.raises(CorruptedDocumentError):
        process_document_file(document_id="DOC-PROC-BAD", file_path=bad_pdf, extension=".pdf")

    # 4. Unsupported extension
    bad_ext = tmp_path / "file.exe"
    bad_ext.write_bytes(b"MZ")
    with pytest.raises(UnsupportedFormatError):
        process_document_file(document_id="DOC-PROC-EXT", file_path=bad_ext, extension=".exe")
