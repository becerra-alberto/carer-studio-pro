"""Tests for pipeline.extractors — PDF, DOCX, TXT, Markdown extractors.

Story 5.1: Unit tests validating extraction correctness against fixture
documents from tests/fixtures/ and edge cases (empty, corrupt, encoding).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.extractors import ExtractResult, UnsupportedFormatError, extract
from tests.fixtures import SAMPLE_COVER_PATH, SAMPLE_PLAIN_PATH, SAMPLE_RESUME_PATH


# ---------------------------------------------------------------------------
# Helpers to build fixture files on the fly (for edge-case tests)
# ---------------------------------------------------------------------------

def _make_pdf_multipage(path: Path, pages: list[str]) -> None:
    """Create a multi-page PDF using reportlab."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    for i, text in enumerate(pages):
        y = 750
        for line in text.split("\n"):
            c.drawString(72, y, line)
            y -= 14
        if i < len(pages) - 1:
            c.showPage()
    c.save()


def _make_docx(
    path: Path,
    paragraphs: list[str],
    *,
    table: list[list[str]] | None = None,
    use_list_style: bool = False,
) -> None:
    """Create a DOCX with paragraphs and optionally a table."""
    from docx import Document

    doc = Document()
    for text in paragraphs:
        if use_list_style:
            doc.add_paragraph(text, style="List Bullet")
        else:
            doc.add_paragraph(text)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row_data in enumerate(table):
            for c_idx, cell_text in enumerate(row_data):
                t.rows[r].cells[c_idx].text = cell_text
    doc.save(str(path))


# ---------------------------------------------------------------------------
# PDF tests — fixture: sample_resume.pdf (2 pages)
# ---------------------------------------------------------------------------

class TestPdfExtractor:
    """Tests against the canonical sample_resume.pdf fixture."""

    @pytest.fixture(autouse=True)
    def _extract(self):
        self.text_raw, self.parse_meta = extract(SAMPLE_RESUME_PATH)

    def test_pdf_extract_page_count(self):
        assert self.parse_meta["page_count"] == 2

    def test_pdf_extract_page_boundaries(self):
        assert self.text_raw.count("\f") == 1

    def test_pdf_extract_preserves_bullets(self):
        assert "\u2022" in self.text_raw or "-" in self.text_raw

    def test_pdf_extract_known_content(self):
        assert "Increased throughput by 40%" in self.text_raw

    def test_pdf_extract_meta_values(self):
        assert self.parse_meta["extractor"] == "pdfplumber"
        assert 0.0 <= self.parse_meta["confidence"] <= 1.0


class TestPdfEdgeCases:
    """Edge-case PDF tests using synthetic fixtures."""

    def test_corrupt_pdf_returns_empty_text(self, tmp_path):
        pdf_path = tmp_path / "corrupt.pdf"
        pdf_path.write_bytes(b"NOT_A_REAL_PDF_FILE_CONTENT")

        text, meta = extract(pdf_path)

        assert text == ""
        assert meta["confidence"] == 0.0

    def test_pdf_confidence_low_for_image_only(self, tmp_path):
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        pdf_path = tmp_path / "image_only.pdf"
        c = canvas.Canvas(str(pdf_path), pagesize=letter)
        c.rect(100, 600, 200, 100, fill=1)
        c.save()

        text, meta = extract(pdf_path)
        assert meta["confidence"] < 0.3


# ---------------------------------------------------------------------------
# DOCX tests — fixture: sample_cover.docx
# ---------------------------------------------------------------------------

class TestDocxExtractor:
    """Tests against the canonical sample_cover.docx fixture."""

    @pytest.fixture(autouse=True)
    def _extract(self):
        self.text_raw, self.parse_meta = extract(SAMPLE_COVER_PATH)

    def test_docx_extract_paragraphs(self):
        assert "Senior Software Engineer at Acme Corp" in self.text_raw

    def test_docx_extract_bullets(self):
        assert "Reduced deployment time by 40%" in self.text_raw

    def test_docx_extract_boilerplate_text(self):
        assert "I am writing to express my interest in the position" in self.text_raw

    def test_docx_extract_meta_values(self):
        assert self.parse_meta["extractor"] == "python-docx"
        assert self.parse_meta["page_count"] == 1
        assert self.parse_meta["confidence"] == 1.0


class TestDocxEdgeCases:
    """Edge-case DOCX tests using synthetic fixtures."""

    def test_docx_extracts_tables(self, tmp_path):
        docx_path = tmp_path / "table.docx"
        table_data = [["Name", "Role"], ["Alice", "Engineer"]]
        _make_docx(docx_path, ["Intro paragraph"], table=table_data)

        text, meta = extract(docx_path)

        assert "Alice" in text
        assert "Engineer" in text

    def test_empty_docx_returns_empty(self, tmp_path):
        docx_path = tmp_path / "empty.docx"
        _make_docx(docx_path, [])

        text, meta = extract(docx_path)

        assert text.strip() == ""
        assert meta["confidence"] == 0.0


# ---------------------------------------------------------------------------
# TXT / Markdown tests — fixture: sample_plain.txt
# ---------------------------------------------------------------------------

class TestTextExtractor:
    """Tests against the canonical sample_plain.txt fixture."""

    @pytest.fixture(autouse=True)
    def _extract(self):
        self.text_raw, self.parse_meta = extract(SAMPLE_PLAIN_PATH)

    def test_txt_extract_exact_match(self):
        expected = SAMPLE_PLAIN_PATH.read_text("utf-8")
        assert self.text_raw == expected

    def test_txt_extract_meta_values(self):
        assert self.parse_meta["extractor"] == "text"
        assert self.parse_meta["page_count"] == 1
        assert self.parse_meta["confidence"] == 1.0


class TestTextEdgeCases:
    """Edge-case text extraction tests."""

    def test_empty_file_returns_empty_text(self, tmp_path):
        txt_path = tmp_path / "empty.txt"
        txt_path.write_bytes(b"")

        text, meta = extract(txt_path)

        assert text == ""
        assert meta["confidence"] == 0.0

    def test_txt_reads_utf8(self, tmp_path):
        txt_path = tmp_path / "unicode.txt"
        content = "Héllo wörld — résumé café ñ"
        txt_path.write_text(content, encoding="utf-8")

        text, meta = extract(txt_path)

        assert text == content
        assert meta["confidence"] == 1.0

    def test_txt_fallback_latin1(self, tmp_path):
        txt_path = tmp_path / "latin1.txt"
        content = "Héllo résumé"
        txt_path.write_bytes(content.encode("latin-1"))

        text, meta = extract(txt_path)

        assert "r" in text  # latin-1 decoded — characters present
        assert meta["confidence"] == 1.0

    def test_md_reads_as_text(self, tmp_path):
        md_path = tmp_path / "readme.md"
        content = "# Title\n\n- item 1\n- item 2"
        md_path.write_text(content, encoding="utf-8")

        text, meta = extract(md_path)

        assert text == content
        assert meta["extractor"] == "text"
        assert meta["page_count"] == 1


# ---------------------------------------------------------------------------
# Factory dispatch tests
# ---------------------------------------------------------------------------

class TestFactory:
    """Verify extract() dispatches to the correct extractor by extension."""

    def test_factory_pdf(self):
        text, meta = extract(SAMPLE_RESUME_PATH)
        assert meta["extractor"] == "pdfplumber"

    def test_factory_docx(self):
        text, meta = extract(SAMPLE_COVER_PATH)
        assert meta["extractor"] == "python-docx"

    def test_factory_txt(self):
        text, meta = extract(SAMPLE_PLAIN_PATH)
        assert meta["extractor"] == "text"

    def test_factory_md(self, tmp_path):
        md_path = tmp_path / "notes.md"
        md_path.write_text("# hello", encoding="utf-8")

        text, meta = extract(md_path)
        assert meta["extractor"] == "text"

    def test_factory_unsupported_raises(self):
        with pytest.raises(UnsupportedFormatError, match="Unsupported file format"):
            extract("file.xlsx")


# ---------------------------------------------------------------------------
# parse_meta structural validation (AC5)
# ---------------------------------------------------------------------------

class TestParseMetaStructure:
    """Verify parse_meta has correct keys and value types for all formats."""

    @pytest.mark.parametrize("fixture_path", [
        SAMPLE_RESUME_PATH,
        SAMPLE_COVER_PATH,
        SAMPLE_PLAIN_PATH,
    ])
    def test_parse_meta_keys_and_types(self, fixture_path):
        text_raw, parse_meta = extract(fixture_path)

        assert isinstance(parse_meta["extractor"], str)
        assert len(parse_meta["extractor"]) > 0

        assert isinstance(parse_meta["page_count"], int)
        assert parse_meta["page_count"] > 0

        assert isinstance(parse_meta["confidence"], float)
        assert 0.0 <= parse_meta["confidence"] <= 1.0
