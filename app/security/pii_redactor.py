"""Indian PII Redactor applied before passing paragraph text to AI classification/evaluation."""

from __future__ import annotations

import re
from typing import Tuple

_PII_PATTERNS: list[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[REDACTED_PAN]"),
    (re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), "[REDACTED_IFSC]"),
    (re.compile(r"\b[2-9]\d{3}[\s\-]?\d{4}[\s\-]?\d{4}\b"), "[REDACTED_AADHAAR]"),
    (re.compile(r"(?<!\d)(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)"), "[REDACTED_PHONE]"),
]


def redact_pii_text(text: str) -> str:
    if not text:
        return ""
    masked = text
    for pat, repl in _PII_PATTERNS:
        masked = pat.sub(repl, masked)
    return masked
