---
id: "5.1"
epic: 5
title: "Unit Tests for Extractors: PDF, DOCX, TXT Extraction Correctness"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["3.1", "4.1", "4.2"]
---

# Story 5.1 — Unit Tests for Extractors: PDF, DOCX, TXT Extraction Correctness

## User Story
As a developer, I want comprehensive unit tests for all file extractors so that I can verify PDF, DOCX, and TXT extraction produces correct, well-structured output and regressions are caught immediately.

## Technical Context
These tests validate the extractors implemented in Story 3.1 (`pipeline/extractors/pdf.py`, `pipeline/extractors/docx.py`, `pipeline/extractors/text.py`, and the factory in `pipeline/extractors/__init__.py`). All tests use the fixture documents created in Story 4.1 and the `temp_db` fixture from Story 4.2.

Test strategy:
- Each extractor is tested against its corresponding fixture file with known content. Assertions check for specific strings, structural markers (page boundaries, bullet characters), and correct `parse_meta` values.
- The factory function is tested to verify correct dispatch based on file extension and proper error handling for unsupported formats.
- Edge cases include empty files (zero bytes), corrupt files (invalid headers), and files with non-UTF-8 encoding.
- Tests do not read from any real user directory. All input files come from `tests/fixtures/`.

## Acceptance Criteria

### AC1: PDF Extraction Preserves Page Boundaries and Bullets
- **Given** the fixture `sample_resume.pdf` with 2 pages of known content
- **When** the PDF extractor processes the file
- **Then** `text_raw` contains exactly one `\f` form-feed delimiter (separating 2 pages), bullet characters are present, and the string "Increased throughput by 40%" appears in the output

### AC2: DOCX Extraction Handles Paragraphs and Bulleted Lists
- **Given** the fixture `sample_cover.docx` with paragraphs and bullet lists
- **When** the DOCX extractor processes the file
- **Then** `text_raw` contains all paragraph text including bullet items, `parse_meta` reports `extractor="python-docx"` and `page_count=1`, and `confidence=1.0`

### AC3: TXT Extraction Reads Content As-Is
- **Given** the fixture `sample_plain.txt` with known UTF-8 content
- **When** the text extractor processes the file
- **Then** `text_raw` exactly matches the file content, `parse_meta` reports `extractor="text"`, `page_count=1`, and `confidence=1.0`

### AC4: Factory Dispatches Correctly and Rejects Unsupported Formats
- **Given** files with extensions `.pdf`, `.docx`, `.txt`, `.md`, and `.xlsx`
- **When** the factory `extract()` is called for each
- **Then** PDF, DOCX, TXT, and MD files are dispatched to the correct extractor, and `.xlsx` raises `UnsupportedFormatError` with a message listing accepted extensions

### AC5: parse_meta Is Correctly Populated for All Formats
- **Given** any fixture document processed by its extractor
- **When** the `(text_raw, parse_meta)` tuple is returned
- **Then** `parse_meta` contains the keys `extractor` (non-empty string), `page_count` (positive integer), and `confidence` (float between 0.0 and 1.0 inclusive)

## Test Definition

### Unit Tests
- `test_pdf_extract_page_count`: Extract `sample_resume.pdf`, assert `parse_meta["page_count"] == 2`.
- `test_pdf_extract_page_boundaries`: Assert `text_raw.count("\f") == 1` (one delimiter for 2 pages).
- `test_pdf_extract_preserves_bullets`: Assert bullet character (e.g., `\u2022` or `-`) appears in `text_raw`.
- `test_pdf_extract_known_content`: Assert `"Increased throughput by 40%"` in `text_raw`.
- `test_pdf_extract_meta_values`: Assert `parse_meta["extractor"] == "pdfplumber"` and `0.0 <= parse_meta["confidence"] <= 1.0`.
- `test_docx_extract_paragraphs`: Extract `sample_cover.docx`, assert known paragraph text appears.
- `test_docx_extract_bullets`: Assert at least one bullet item text appears in output.
- `test_docx_extract_boilerplate_text`: Assert `"I am writing to express my interest in the position"` in `text_raw`.
- `test_docx_extract_meta_values`: Assert `parse_meta["extractor"] == "python-docx"`, `page_count == 1`, `confidence == 1.0`.
- `test_txt_extract_exact_match`: Extract `sample_plain.txt`, assert `text_raw == Path(fixture_path).read_text("utf-8")`.
- `test_txt_extract_meta_values`: Assert `parse_meta["extractor"] == "text"`, `page_count == 1`, `confidence == 1.0`.
- `test_factory_pdf`: Call `extract(sample_resume_path)`, assert `parse_meta["extractor"] == "pdfplumber"`.
- `test_factory_docx`: Call `extract(sample_cover_path)`, assert `parse_meta["extractor"] == "python-docx"`.
- `test_factory_txt`: Call `extract(sample_plain_path)`, assert `parse_meta["extractor"] == "text"`.
- `test_factory_unsupported_raises`: Call `extract("file.xlsx")`, assert raises `UnsupportedFormatError`.
- `test_empty_file_returns_empty_text`: Create a zero-byte temp file, extract, assert `text_raw == ""` and `confidence == 0.0`.
- `test_corrupt_pdf_returns_empty_text`: Create a file with random bytes and `.pdf` extension, extract, assert `text_raw == ""` and `confidence == 0.0`.

### Integration/E2E Tests (if applicable)
- Not applicable — extraction correctness is fully covered by unit tests against fixture files.

## Files to Create/Modify
- `tests/unit/test_extractors.py` — Unit tests for PDF, DOCX, TXT extractors and the factory dispatch function, using fixture documents from `tests/fixtures/` (create)
