"""Optional OCR support for scanned PDF pages (graceful fallback if Tesseract/Poppler absent)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def is_ocr_available() -> bool:
    try:
        import pytesseract  # noqa: F401
        from pdf2image import convert_from_path  # noqa: F401
        return True
    except ImportError:
        return False


def ocr_pdf_page(pdf_path: Path, page_number: int) -> Optional[str]:
    """Attempt OCR on a single 1-indexed PDF page if pytesseract + pdf2image are installed."""
    if not is_ocr_available():
        return None
    try:
        import pytesseract
        from pdf2image import convert_from_path

        images = convert_from_path(str(pdf_path), first_page=page_number, last_page=page_number)
        if not images:
            return None
        text = pytesseract.image_to_string(images[0])
        return text.strip() or None
    except Exception:
        return None
