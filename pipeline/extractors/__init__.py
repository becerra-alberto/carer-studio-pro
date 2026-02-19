"""File extractors — factory + shared types for PDF, DOCX, TXT, Markdown."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Consistent return type for all extractors: (raw_text, metadata_dict)
ExtractResult = tuple[str, dict[str, Any]]

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "text",
    ".md": "text",
}


class UnsupportedFormatError(Exception):
    """Raised when a file extension has no registered extractor."""


def extract(path: str | Path) -> ExtractResult:
    """Dispatch *path* to the correct format extractor.

    Returns ``(text_raw, parse_meta)`` on success.
    Raises :class:`UnsupportedFormatError` for unknown extensions.
    """
    path = Path(path)
    ext = path.suffix.lower()

    if ext not in SUPPORTED_EXTENSIONS:
        accepted = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise UnsupportedFormatError(
            f"Unsupported file format '{ext}'. Accepted extensions: {accepted}"
        )

    kind = SUPPORTED_EXTENSIONS[ext]

    if kind == "pdf":
        from pipeline.extractors.pdf import extract_pdf

        return extract_pdf(path)
    elif kind == "docx":
        from pipeline.extractors.docx import extract_docx

        return extract_docx(path)
    else:
        from pipeline.extractors.text import extract_text

        return extract_text(path)
