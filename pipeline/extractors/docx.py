"""DOCX extractor using python-docx — paragraphs, lists, and tables."""

from __future__ import annotations

import logging
from pathlib import Path

from pipeline.extractors import ExtractResult

logger = logging.getLogger(__name__)


def extract_docx(path: Path) -> ExtractResult:
    """Extract text from a DOCX file.

    Paragraphs are joined by newlines. Bullet/numbered list items are
    prefixed with ``•``. Table cells are emitted row-by-row separated
    by tabs, rows by newlines.
    """
    from docx import Document
    from docx.opc.exceptions import PackageNotFoundError

    meta: dict = {"extractor": "python-docx", "page_count": 1, "confidence": 1.0}

    try:
        doc = Document(path)
    except (PackageNotFoundError, Exception) as exc:
        logger.warning("Failed to open DOCX %s: %s", path, exc)
        meta["confidence"] = 0.0
        return ("", meta)

    lines: list[str] = []

    # Paragraphs (including list items)
    for para in doc.paragraphs:
        text = para.text
        if not text:
            continue
        # Detect list items by style name containing "List"
        style_name = para.style.name if para.style else ""
        if "List" in style_name:
            text = f"• {text}"
        lines.append(text)

    # Tables
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text for cell in row.cells]
            lines.append("\t".join(cells))

    text_raw = "\n".join(lines)

    if not text_raw.strip():
        meta["confidence"] = 0.0

    return (text_raw, meta)
