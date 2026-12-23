"""Live OCR extraction for scanned PDF pages using PyMuPDF rendering + Tesseract OCR."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

import pymupdf


def is_ocr_available() -> bool:
    """Verify both Tesseract binary and pytesseract + Pillow are available."""
    if not shutil.which("tesseract"):
        return False
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def ocr_pdf_page(pdf_path: Path, page_number: int) -> Optional[str]:
    """Render a 1-indexed PDF page via PyMuPDF and run live Tesseract OCR."""
    if not is_ocr_available():
        return None
    try:
        import pytesseract
        from PIL import Image

        doc = pymupdf.open(str(pdf_path))
        try:
            idx = page_number - 1
            if idx < 0 or idx >= doc.page_count:
                return None
            page = doc.load_page(idx)
            pix = page.get_pixmap(dpi=220, colorspace=pymupdf.csRGB, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            text = pytesseract.image_to_string(img, lang="eng")
            return (text or "").strip() or None
        finally:
            doc.close()
    except Exception:
        return None
