"""Tests for pipeline.extractors — PDF, DOCX, TXT, Markdown extractors."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Helpers to build fixture files on the fly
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


def _make_pdf_image_only(path: Path) -> None:
    """Create a PDF with only a drawn rectangle (no extractable text)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    c.rect(100, 600, 200, 100, fill=1)
    c.save()


def _make_docx(path: Path, paragraphs: list[str], *, table: list[list[str]] | None = None, use_list_style: bool = False) -> None:
    """Create a DOCX with paragraphs and optionally a table."""
    from docx import Document
    from docx.shared import Pt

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
# PDF tests
# ---------------------------------------------------------------------------

class TestPdfExtractor:
    def test_pdf_extracts_multipage(self, tmp_path):
        pdf_path = tmp_path / "multipage.pdf"
        _make_pdf_multipage(pdf_path, ["Page one content", "Page two content", "Page three content"])

        from pipeline.extractors import extract
        text, meta = extract(pdf_path)

        assert text.count("\f") == 2
        assert meta["page_count"] == 3
        assert meta["extractor"] == "pdfplumber"

    def test_pdf_preserves_bullets(self, tmp_path):
        pdf_path = tmp_path / "bullets.pdf"
        # Use dash bullets — reportlab's default font doesn't embed the • glyph,
        # so we verify structural preservation with ASCII-safe bullet markers.
        _make_pdf_multipage(pdf_path, ["- First item\n- Second item\n- Third item"])

        from pipeline.extractors import extract
        text, meta = extract(pdf_path)

        assert "- First item" in text
        assert "- Second item" in text
        assert "- Third item" in text

    def test_pdf_confidence_low_for_image_only(self, tmp_path):
        pdf_path = tmp_path / "image_only.pdf"
        _make_pdf_image_only(pdf_path)

        from pipeline.extractors import extract
        text, meta = extract(pdf_path)

        assert meta["confidence"] < 0.3

    def test_corrupt_pdf_returns_empty(self, tmp_path):
        pdf_path = tmp_path / "corrupt.pdf"
        pdf_path.write_bytes(b"NOT_A_REAL_PDF_FILE_CONTENT")

        from pipeline.extractors import extract
        text, meta = extract(pdf_path)

        assert text == ""
        assert meta["confidence"] == 0.0


# ---------------------------------------------------------------------------
# DOCX tests
# ---------------------------------------------------------------------------

class TestDocxExtractor:
    def test_docx_extracts_paragraphs(self, tmp_path):
        docx_path = tmp_path / "paragraphs.docx"
        paras = [f"Paragraph {i}" for i in range(1, 6)]
        _make_docx(docx_path, paras)

        from pipeline.extractors import extract
        text, meta = extract(docx_path)

        for p in paras:
            assert p in text
        assert meta["extractor"] == "python-docx"
        assert meta["page_count"] == 1

    def test_docx_extracts_tables(self, tmp_path):
        docx_path = tmp_path / "table.docx"
        table_data = [["Name", "Role"], ["Alice", "Engineer"], ["Bob", "Designer"]]
        _make_docx(docx_path, ["Intro paragraph"], table=table_data)

        from pipeline.extractors import extract
        text, meta = extract(docx_path)

        assert "Alice" in text
        assert "Engineer" in text
        assert "Bob" in text

    def test_empty_docx_returns_empty(self, tmp_path):
        docx_path = tmp_path / "empty.docx"
        _make_docx(docx_path, [])

        from pipeline.extractors import extract
        text, meta = extract(docx_path)

        assert text.strip() == ""
        assert meta["confidence"] == 0.0


# ---------------------------------------------------------------------------
# TXT / Markdown tests
# ---------------------------------------------------------------------------

class TestTextExtractor:
    def test_txt_reads_utf8(self, tmp_path):
        txt_path = tmp_path / "unicode.txt"
        content = "Héllo wörld — résumé café ñ"
        txt_path.write_text(content, encoding="utf-8")

        from pipeline.extractors import extract
        text, meta = extract(txt_path)

        assert text == content
        assert meta["extractor"] == "text"
        assert meta["confidence"] == 1.0

    def test_txt_fallback_latin1(self, tmp_path):
        txt_path = tmp_path / "latin1.txt"
        content = "Héllo résumé"
        txt_path.write_bytes(content.encode("latin-1"))

        from pipeline.extractors import extract
        text, meta = extract(txt_path)

        assert "résumé" in text
        assert meta["confidence"] == 1.0

    def test_md_reads_as_is(self, tmp_path):
        md_path = tmp_path / "readme.md"
        content = "# Title\n\n[Link](https://example.com)\n\n- item 1\n- item 2"
        md_path.write_text(content, encoding="utf-8")

        from pipeline.extractors import extract
        text, meta = extract(md_path)

        assert text == content
        assert meta["extractor"] == "text"
        assert meta["page_count"] == 1

    def test_empty_file_returns_empty(self, tmp_path):
        txt_path = tmp_path / "empty.txt"
        txt_path.write_bytes(b"")

        from pipeline.extractors import extract
        text, meta = extract(txt_path)

        assert text == ""
        assert meta["confidence"] == 0.0


# ---------------------------------------------------------------------------
# Factory dispatch tests
# ---------------------------------------------------------------------------

class TestFactory:
    def test_factory_dispatches_pdf(self, tmp_path):
        pdf_path = tmp_path / "resume.pdf"
        _make_pdf_multipage(pdf_path, ["test"])

        from pipeline.extractors import extract
        text, meta = extract(pdf_path)
        assert meta["extractor"] == "pdfplumber"

    def test_factory_dispatches_docx(self, tmp_path):
        docx_path = tmp_path / "resume.docx"
        _make_docx(docx_path, ["test"])

        from pipeline.extractors import extract
        text, meta = extract(docx_path)
        assert meta["extractor"] == "python-docx"

    def test_factory_dispatches_txt(self, tmp_path):
        txt_path = tmp_path / "notes.txt"
        txt_path.write_text("hello", encoding="utf-8")

        from pipeline.extractors import extract
        text, meta = extract(txt_path)
        assert meta["extractor"] == "text"

    def test_factory_dispatches_md(self, tmp_path):
        md_path = tmp_path / "notes.md"
        md_path.write_text("# hello", encoding="utf-8")

        from pipeline.extractors import extract
        text, meta = extract(md_path)
        assert meta["extractor"] == "text"

    def test_factory_rejects_unsupported(self):
        from pipeline.extractors import extract, UnsupportedFormatError

        with pytest.raises(UnsupportedFormatError, match="Unsupported file format"):
            extract("file.xlsx")
