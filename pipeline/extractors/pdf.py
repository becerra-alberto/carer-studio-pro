"""PDF extractor using pdfplumber — preserves page boundaries and structure.

Falls back to Apple Vision OCR (via Swift CLI subprocess) for scanned-image
pages that yield no extractable text from pdfplumber.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from pathlib import Path

from pipeline.extractors import ExtractResult

logger = logging.getLogger(__name__)

# Minimum characters for a page to be considered "has text" — below this
# threshold we attempt OCR.
_MIN_PAGE_CHARS = 10

# Paths relative to project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_SWIFT_SOURCE = _PROJECT_ROOT / "tools" / "vision_ocr.swift"
_BINARY_DIR = _PROJECT_ROOT / ".local" / "bin"
_BINARY_PATH = _BINARY_DIR / "vision_ocr"


def _ensure_vision_ocr_binary() -> Path:
    """Compile the Swift Vision OCR CLI if the binary is missing or stale.

    Returns the path to the compiled binary.
    Raises RuntimeError if compilation fails.
    """
    if not _SWIFT_SOURCE.exists():
        raise RuntimeError(f"Swift source not found: {_SWIFT_SOURCE}")

    needs_compile = (
        not _BINARY_PATH.exists()
        or _SWIFT_SOURCE.stat().st_mtime > _BINARY_PATH.stat().st_mtime
    )

    if not needs_compile:
        return _BINARY_PATH

    _BINARY_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("Compiling vision_ocr binary: %s", _BINARY_PATH)
    result = subprocess.run(
        ["swiftc", "-O", str(_SWIFT_SOURCE), "-o", str(_BINARY_PATH)],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to compile vision_ocr.swift (exit {result.returncode}):\n"
            f"{result.stderr}"
        )

    return _BINARY_PATH


def _ocr_page_image(page, binary_path: Path) -> str:
    """Render a pdfplumber page to a temp PNG and OCR it via the Swift CLI.

    Returns recognised text or empty string on failure.
    """
    tmp_path = None
    try:
        # pdfplumber's .to_image() returns a PageImage whose .original is a
        # Pillow Image instance.
        img = page.to_image(resolution=300)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp_path = tmp.name
            img.original.save(tmp_path, format="PNG")

        result = subprocess.run(
            [str(binary_path), tmp_path],
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            logger.warning(
                "vision_ocr failed for page (exit %d): %s",
                result.returncode,
                result.stderr.strip(),
            )
            return ""

        return result.stdout

    except Exception as exc:
        logger.warning("OCR failed for page: %s", exc)
        return ""

    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def extract_pdf(path: Path) -> ExtractResult:
    """Extract text from a PDF file.

    Pages are delimited by form-feed (``\\f``) characters.  For each page,
    pdfplumber text extraction is tried first.  If a page yields fewer than
    10 characters, Apple Vision OCR is attempted as a fallback.

    Returns ``(text_raw, parse_meta)`` with confidence reflecting how much
    extractable text was found.
    """
    import pdfplumber

    meta: dict = {
        "extractor": "pdfplumber",
        "page_count": 0,
        "confidence": 0.0,
        "ocr_pages": 0,
        "ocr_failures": 0,
    }

    try:
        with pdfplumber.open(path) as pdf:
            page_count = len(pdf.pages)
            meta["page_count"] = page_count

            if page_count == 0:
                return ("", meta)

            # Lazy-compile the OCR binary only if we actually need it
            ocr_binary: Path | None = None
            page_texts: list[str] = []
            ocr_pages = 0
            ocr_failures = 0

            for page in pdf.pages:
                text = page.extract_text() or ""

                if len(text.strip()) <= _MIN_PAGE_CHARS:
                    # Attempt OCR fallback for this page
                    if ocr_binary is None:
                        try:
                            ocr_binary = _ensure_vision_ocr_binary()
                        except RuntimeError as exc:
                            logger.warning("Cannot compile OCR binary: %s", exc)
                            # Mark as a special sentinel so we don't retry
                            ocr_binary = Path("/dev/null")

                    if ocr_binary != Path("/dev/null"):
                        ocr_text = _ocr_page_image(page, ocr_binary)
                        if ocr_text.strip():
                            text = ocr_text
                            ocr_pages += 1
                        else:
                            ocr_failures += 1
                    else:
                        ocr_failures += 1

                page_texts.append(text)

            text_raw = "\f".join(page_texts)

            # Update metadata
            if ocr_pages > 0:
                meta["extractor"] = "pdfplumber+vision_ocr"
            meta["ocr_pages"] = ocr_pages
            meta["ocr_failures"] = ocr_failures

            # Confidence: ratio of pages that yielded meaningful text
            pages_with_text = sum(
                1 for t in page_texts if len(t.strip()) > _MIN_PAGE_CHARS
            )
            if page_count > 0:
                meta["confidence"] = round(pages_with_text / page_count, 2)

            return (text_raw, meta)

    except Exception as exc:
        logger.warning("Failed to extract PDF %s: %s", path, exc)
        return ("", meta)
