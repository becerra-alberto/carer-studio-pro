"""PDF extractor using pdfplumber — preserves page boundaries and structure."""

from __future__ import annotations

import logging
from pathlib import Path

from pipeline.extractors import ExtractResult

logger = logging.getLogger(__name__)


def extract_pdf(path: Path) -> ExtractResult:
    """Extract text from a PDF file.

    Pages are delimited by form-feed (``\\f``) characters.
    Returns ``(text_raw, parse_meta)`` with confidence reflecting
    how much extractable text was found.
    """
    import pdfplumber

    meta: dict = {"extractor": "pdfplumber", "page_count": 0, "confidence": 0.0}

    try:
        with pdfplumber.open(path) as pdf:
            page_count = len(pdf.pages)
            meta["page_count"] = page_count

            if page_count == 0:
                return ("", meta)

            page_texts: list[str] = []
            chars_total = 0

            for page in pdf.pages:
                text = page.extract_text() or ""
                page_texts.append(text)
                chars_total += len(text.strip())

            text_raw = "\f".join(page_texts)

            # Confidence: ratio of pages that yielded meaningful text
            pages_with_text = sum(1 for t in page_texts if len(t.strip()) > 10)
            if page_count > 0:
                meta["confidence"] = round(pages_with_text / page_count, 2)

            return (text_raw, meta)

    except Exception as exc:
        logger.warning("Failed to extract PDF %s: %s", path, exc)
        return ("", meta)
