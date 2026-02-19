"""Plain text / Markdown extractor with encoding fallback."""

from __future__ import annotations

import logging
from pathlib import Path

from pipeline.extractors import ExtractResult

logger = logging.getLogger(__name__)


def extract_text(path: Path) -> ExtractResult:
    """Read a plain text or Markdown file.

    Attempts UTF-8 first, falls back to latin-1.
    Returns exact file content with no transformation.
    """
    meta: dict = {"extractor": "text", "page_count": 1, "confidence": 1.0}

    try:
        raw_bytes = path.read_bytes()
    except Exception as exc:
        logger.warning("Failed to read file %s: %s", path, exc)
        meta["confidence"] = 0.0
        return ("", meta)

    if len(raw_bytes) == 0:
        meta["confidence"] = 0.0
        return ("", meta)

    # Try UTF-8 first, fall back to latin-1 (which never fails)
    try:
        text_raw = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text_raw = raw_bytes.decode("latin-1")

    return (text_raw, meta)
