"""Tests for PDF extractor with Apple Vision OCR fallback."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from pipeline.extractors.pdf import (
    _MIN_PAGE_CHARS,
    _BINARY_PATH,
    _SWIFT_SOURCE,
    _ensure_vision_ocr_binary,
    _ocr_page_image,
    extract_pdf,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_page(text: str | None) -> MagicMock:
    """Create a mock pdfplumber page that returns *text* from extract_text()."""
    page = MagicMock()
    page.extract_text.return_value = text

    # Mock to_image() -> PageImage whose .original is a Pillow Image
    mock_image = MagicMock()
    mock_image.original.save = MagicMock()
    page.to_image.return_value = mock_image
    return page


def _mock_pdf_open(pages):
    """Return a context-manager mock suitable for patching pdfplumber.open."""
    mock_pdf = MagicMock()
    mock_pdf.pages = pages
    mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
    mock_pdf.__exit__ = MagicMock(return_value=False)
    return mock_pdf


# ---------------------------------------------------------------------------
# extract_pdf -- text-only PDF (no OCR triggered)
# ---------------------------------------------------------------------------

class TestExtractPdfTextOnly:
    def test_text_only_pdf_no_ocr(self, tmp_path):
        """PDF with text layer on every page -- OCR should not be triggered."""
        pages = [_mock_page("This is page one with plenty of text content."),
                 _mock_page("This is page two with plenty of text content.")]

        dummy_path = tmp_path / "text_only.pdf"
        dummy_path.touch()

        with patch("pdfplumber.open", return_value=_mock_pdf_open(pages)):
            text, meta = extract_pdf(dummy_path)

        assert "page one" in text
        assert "page two" in text
        assert meta["extractor"] == "pdfplumber"
        assert meta["page_count"] == 2
        assert meta["ocr_pages"] == 0
        assert meta["ocr_failures"] == 0
        assert meta["confidence"] == 1.0


# ---------------------------------------------------------------------------
# extract_pdf -- scanned PDF with OCR fallback
# ---------------------------------------------------------------------------

class TestExtractPdfOcrFallback:
    def test_ocr_fallback_used_for_empty_pages(self, tmp_path):
        """Pages with no text trigger OCR; OCR text is used in output."""
        pages = [_mock_page(""), _mock_page("")]

        dummy_path = tmp_path / "scanned.pdf"
        dummy_path.touch()

        with (
            patch("pdfplumber.open", return_value=_mock_pdf_open(pages)),
            patch("pipeline.extractors.pdf._ensure_vision_ocr_binary") as mock_binary,
            patch("pipeline.extractors.pdf._ocr_page_image") as mock_ocr,
        ):
            mock_binary.return_value = Path("/fake/bin/vision_ocr")
            mock_ocr.return_value = "OCR recognised text for this page."

            text, meta = extract_pdf(dummy_path)

        assert "OCR recognised text" in text
        assert meta["extractor"] == "pdfplumber+vision_ocr"
        assert meta["ocr_pages"] == 2
        assert meta["ocr_failures"] == 0
        assert meta["confidence"] == 1.0

    def test_mixed_text_and_ocr_pages(self, tmp_path):
        """Mix of text and scanned pages -- only scanned pages use OCR."""
        pages = [
            _mock_page("Text layer present on page one with enough chars."),
            _mock_page(""),  # scanned
        ]

        dummy_path = tmp_path / "mixed.pdf"
        dummy_path.touch()

        with (
            patch("pdfplumber.open", return_value=_mock_pdf_open(pages)),
            patch("pipeline.extractors.pdf._ensure_vision_ocr_binary") as mock_binary,
            patch("pipeline.extractors.pdf._ocr_page_image") as mock_ocr,
        ):
            mock_binary.return_value = Path("/fake/bin/vision_ocr")
            mock_ocr.return_value = "OCR text for scanned page."

            text, meta = extract_pdf(dummy_path)

        assert "page one" in text
        assert "OCR text for scanned page" in text
        assert meta["extractor"] == "pdfplumber+vision_ocr"
        assert meta["ocr_pages"] == 1
        assert meta["page_count"] == 2


# ---------------------------------------------------------------------------
# extract_pdf -- OCR failure (graceful degradation)
# ---------------------------------------------------------------------------

class TestExtractPdfOcrFailure:
    def test_ocr_failure_graceful(self, tmp_path):
        """OCR subprocess failure -- empty text for that page, no exception raised."""
        pages = [_mock_page("")]

        dummy_path = tmp_path / "scanned_fail.pdf"
        dummy_path.touch()

        with (
            patch("pdfplumber.open", return_value=_mock_pdf_open(pages)),
            patch("pipeline.extractors.pdf._ensure_vision_ocr_binary") as mock_binary,
            patch("pipeline.extractors.pdf._ocr_page_image") as mock_ocr,
        ):
            mock_binary.return_value = Path("/fake/bin/vision_ocr")
            mock_ocr.return_value = ""  # OCR returned nothing

            text, meta = extract_pdf(dummy_path)

        assert meta["ocr_failures"] == 1
        assert meta["ocr_pages"] == 0
        assert meta["confidence"] == 0.0

    def test_binary_compilation_failure_graceful(self, tmp_path):
        """If swiftc compilation fails, all scanned pages log ocr_failures."""
        pages = [_mock_page(""), _mock_page("")]

        dummy_path = tmp_path / "scanned.pdf"
        dummy_path.touch()

        with (
            patch("pdfplumber.open", return_value=_mock_pdf_open(pages)),
            patch("pipeline.extractors.pdf._ensure_vision_ocr_binary") as mock_binary,
        ):
            mock_binary.side_effect = RuntimeError("swiftc not found")

            text, meta = extract_pdf(dummy_path)

        assert meta["ocr_failures"] == 2
        assert meta["ocr_pages"] == 0


# ---------------------------------------------------------------------------
# _ensure_vision_ocr_binary
# ---------------------------------------------------------------------------

class TestEnsureBinary:
    def test_compiles_when_missing(self, tmp_path, monkeypatch):
        """Binary does not exist -- swiftc should be invoked."""
        fake_source = tmp_path / "vision_ocr.swift"
        fake_source.write_text("// fake")
        fake_bin_dir = tmp_path / "bin"
        fake_bin = fake_bin_dir / "vision_ocr"

        monkeypatch.setattr("pipeline.extractors.pdf._SWIFT_SOURCE", fake_source)
        monkeypatch.setattr("pipeline.extractors.pdf._BINARY_DIR", fake_bin_dir)
        monkeypatch.setattr("pipeline.extractors.pdf._BINARY_PATH", fake_bin)

        result = MagicMock()
        result.returncode = 0
        result.stderr = ""

        with patch("pipeline.extractors.pdf.subprocess.run", return_value=result) as mock_run:
            path = _ensure_vision_ocr_binary()

        assert path == fake_bin
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert args[0] == "swiftc"
        assert "-O" in args

    def test_cached_binary_not_recompiled(self, tmp_path, monkeypatch):
        """Binary exists and is newer than source -- no recompilation."""
        import time

        fake_source = tmp_path / "vision_ocr.swift"
        fake_source.write_text("// fake")

        fake_bin_dir = tmp_path / "bin"
        fake_bin_dir.mkdir()
        fake_bin = fake_bin_dir / "vision_ocr"
        # Ensure binary is newer
        time.sleep(0.05)
        fake_bin.write_text("binary")

        monkeypatch.setattr("pipeline.extractors.pdf._SWIFT_SOURCE", fake_source)
        monkeypatch.setattr("pipeline.extractors.pdf._BINARY_DIR", fake_bin_dir)
        monkeypatch.setattr("pipeline.extractors.pdf._BINARY_PATH", fake_bin)

        with patch("pipeline.extractors.pdf.subprocess.run") as mock_run:
            path = _ensure_vision_ocr_binary()

        assert path == fake_bin
        mock_run.assert_not_called()
