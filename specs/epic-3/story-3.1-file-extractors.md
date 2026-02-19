---
id: "3.1"
epic: 3
title: "Implement File Extractors for PDF, DOCX, TXT, and Markdown"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.3"]
---

# Story 3.1 — Implement File Extractors for PDF, DOCX, TXT, and Markdown

## User Story
As a job seeker, I want my career documents in PDF, DOCX, TXT, and Markdown formats to be reliably parsed into raw text so that the pipeline can process any common document format I use for resumes, cover letters, and portfolios.

## Technical Context
Each file format requires a dedicated extractor that returns a consistent `(text_raw, parse_meta)` tuple. PDF extraction uses `pdfplumber` to preserve page boundaries, line breaks, and bullet characters. DOCX extraction uses `python-docx` to walk paragraphs and tables. TXT and Markdown files are read as-is with encoding detection. A factory function maps file extensions to the correct extractor, raising a clear error for unsupported formats. All extractors live under `pipeline/extractors/` with a shared protocol/base interface defined in `__init__.py`.

The `parse_meta` dict must include at minimum: `extractor` (name string), `page_count` (int, 1 for non-paginated formats), and `confidence` (float 0.0-1.0 indicating extraction quality — e.g., lower for image-heavy PDFs with little extractable text).

## Acceptance Criteria

### AC1: PDF Extraction Preserves Structure
- **Given** a PDF file containing multi-page content with bullets, headers, and line breaks
- **When** the PDF extractor processes the file
- **Then** the returned `text_raw` preserves page boundaries (delimited by `\f`), retains bullet characters, and maintains line break structure; `parse_meta` contains `extractor="pdfplumber"`, accurate `page_count`, and `confidence` between 0.0 and 1.0

### AC2: DOCX Extraction Captures All Text Content
- **Given** a DOCX file containing paragraphs, bullet lists, and tables
- **When** the DOCX extractor processes the file
- **Then** the returned `text_raw` includes all paragraph text, list item text (with bullet markers), and table cell text in reading order; `parse_meta` contains `extractor="python-docx"`, `page_count=1`, and `confidence=1.0`

### AC3: TXT and Markdown Read As-Is
- **Given** a plain text or Markdown file with UTF-8 content
- **When** the text extractor processes the file
- **Then** the returned `text_raw` is the exact file content decoded as UTF-8 (with fallback to latin-1); `parse_meta` contains `extractor="text"`, `page_count=1`, and `confidence=1.0`

### AC4: Factory Function Selects Correct Extractor
- **Given** files with extensions `.pdf`, `.docx`, `.txt`, `.md`, and `.unsupported`
- **When** the factory function `extract(path)` is called for each
- **Then** the correct extractor is dispatched for supported formats, and an `UnsupportedFormatError` is raised for `.unsupported` with a message listing accepted extensions

### AC5: Graceful Handling of Corrupt or Empty Files
- **Given** a corrupt PDF, an empty DOCX, or a zero-byte TXT file
- **When** the respective extractor processes the file
- **Then** the extractor returns `(text_raw="", parse_meta)` with `confidence=0.0` and logs a warning rather than raising an unhandled exception

## Test Definition

### Unit Tests
- `test_pdf_extracts_multipage`: Feed a 3-page PDF, verify `text_raw` contains two `\f` delimiters and `page_count=3`
- `test_pdf_preserves_bullets`: PDF with bullet list, verify bullet characters present in output
- `test_pdf_confidence_low_for_image_only`: Image-only PDF returns `confidence < 0.3`
- `test_docx_extracts_paragraphs`: DOCX with 5 paragraphs, verify all text present
- `test_docx_extracts_tables`: DOCX with a table, verify cell contents appear in output
- `test_txt_reads_utf8`: UTF-8 file with unicode characters, verify exact match
- `test_txt_fallback_latin1`: Latin-1 encoded file, verify decoding succeeds
- `test_md_reads_as_is`: Markdown file with headers/links, verify raw content preserved
- `test_factory_dispatches_pdf`: `extract("resume.pdf")` uses PDF extractor
- `test_factory_dispatches_docx`: `extract("resume.docx")` uses DOCX extractor
- `test_factory_dispatches_txt`: `extract("notes.txt")` uses text extractor
- `test_factory_dispatches_md`: `extract("notes.md")` uses text extractor
- `test_factory_rejects_unsupported`: `extract("file.xlsx")` raises `UnsupportedFormatError`
- `test_corrupt_pdf_returns_empty`: Corrupt PDF returns empty text with `confidence=0.0`
- `test_empty_file_returns_empty`: Zero-byte TXT returns empty text with `confidence=0.0`

### Integration/E2E Tests (if applicable)
- `test_extract_real_resume_pdf`: Process a real-world resume PDF fixture, verify non-empty text with reasonable structure
- `test_extract_real_resume_docx`: Process a real-world resume DOCX fixture, verify non-empty text

## Files to Create/Modify
- `pipeline/extractors/__init__.py` — Define `ExtractResult` type alias, `UnsupportedFormatError`, and `extract()` factory function (create)
- `pipeline/extractors/pdf.py` — PDF extractor using pdfplumber (create)
- `pipeline/extractors/docx.py` — DOCX extractor using python-docx (create)
- `pipeline/extractors/text.py` — TXT/Markdown extractor with encoding fallback (create)
