---
id: "2.1"
epic: 2
title: "Add edge case tests for corrupt PDF, empty file, unsupported extension, zero-segment document"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: medium
depends_on: []
batch: 1
---

# Story 2.1 — Add Edge Case Tests for Corrupt PDF, Empty File, Unsupported Extension, Zero-Segment Document

## User Story
As a developer, I want tests that verify the ingestion pipeline handles corrupt PDFs, empty files, unsupported file extensions, and documents that produce zero segments — so that one bad file never crashes the pipeline and every failure mode is logged with a specific, actionable message.

## Technical Context
The ingestion pipeline (`pipeline/ingest.py`) orchestrates a per-file flow: `scan_inbox` -> `compute_sha256` -> `extract` -> `normalize_text` -> `segment_text` -> `_store_artifact_and_segments`. Each file is processed inside a try/except block so that a single failure increments the `failed` counter, logs the exception, and continues to the next file.

**Corrupt PDF handling**: `pipeline/extractors/pdf.py` wraps `pdfplumber.open()` in a try/except. A corrupt file (invalid bytes that are not valid PDF structure) will raise an exception caught by the extractor, which returns `("", meta)` with `confidence: 0.0`. The empty `text_raw` flows through normalization and segmentation. If `segment_text("")` returns zero segments, the artifact is still stored (with zero segments) but the pipeline does not crash. Alternatively, the extractor may raise before returning, which is caught by `run_ingestion`'s per-file exception handler.

**Empty file handling**: `pipeline/extractors/text.py` checks `len(raw_bytes) == 0` and returns `("", meta)` with `confidence: 0.0`. An empty string through `normalize_text` produces an empty string. `segment_text("")` returns an empty list. The artifact is stored with zero segments.

**Unsupported extension filtering**: `scan_inbox()` filters files by `SUPPORTED_EXTENSIONS` (`.pdf`, `.docx`, `.txt`, `.md`). Files with other extensions (e.g., `.xlsx`, `.png`, `.jpg`) are never yielded. They do not appear in the file list, are not hashed, and are not counted in the summary report. The `extract()` factory also raises `UnsupportedFormatError` for unknown extensions as a defense-in-depth measure.

**Zero-segment document**: A file that extracts to whitespace-only or very short text may produce zero segments after `segment_text`. The pipeline must store the artifact row (it was successfully extracted) but with zero associated segments. This is not an error — it is a valid outcome for trivially short documents.

All tests use `tmp_path` fixtures for isolation. No real user directories are accessed. Each test gets its own temporary SQLite database via the `_setup_db` helper pattern established in `tests/unit/test_ingest.py`.

**Relevant PRD references**: FR-1 (scan_inbox returns only supported extensions), FR-7 (run_ingestion orchestrates full flow with summary), G-4/SM-7 (edge case coverage for ingestion failures), AC-8.1 through AC-8.4 (corrupt PDF, empty file, unsupported extension, pipeline continuation).

## Acceptance Criteria

### AC1: Corrupt PDF Does Not Crash Pipeline (AC-8.1)
- **Given** an inbox directory containing a corrupt PDF file (invalid bytes, not valid PDF structure) alongside a valid TXT file
- **When** `run_ingestion` is called on that inbox
- **Then** the corrupt PDF is counted as either failed or processed-with-zero-segments (no unhandled exception), the valid TXT file is processed successfully, and the summary report reflects both outcomes

### AC2: Empty File Produces Zero Segments (AC-8.2)
- **Given** an inbox directory containing a 0-byte `.txt` file
- **When** `run_ingestion` is called on that inbox
- **Then** no exception is raised, an artifact row is created with empty `text_raw` and `text_clean`, the `segments` table has zero rows for that artifact, and the file is counted as successfully processed

### AC3: Unsupported Extension Is Ignored by scan_inbox (AC-8.3)
- **Given** an inbox directory containing files with extensions `.xlsx`, `.png`, and `.txt`
- **When** `scan_inbox` is called on that directory
- **Then** only the `.txt` file is returned in the result list; the `.xlsx` and `.png` files are excluded

### AC4: Pipeline Continues After Single File Failure (AC-8.4)
- **Given** an inbox containing three files where the second file triggers an extraction error
- **When** `run_ingestion` is called
- **Then** the first and third files are processed successfully, the second is counted as failed, and the summary report shows "2 successfully processed, 1 failed"

### AC5: Zero-Segment Document Stores Artifact Without Segments
- **Given** an inbox containing a `.txt` file with only whitespace content (e.g., spaces and newlines)
- **When** `run_ingestion` is called
- **Then** an artifact row exists in the database with the file's hash, `text_raw` contains the original whitespace, `text_clean` is empty after normalization, and the `segments` table has zero rows for that artifact

## Test Definition

### Unit Tests
- `test_corrupt_pdf_does_not_crash`: Create a file named `corrupt.pdf` with invalid bytes (`b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE"`), place alongside a valid `.txt` file in a temp inbox, run `run_ingestion`, assert no unhandled exception, assert the valid file is processed, assert summary report accounts for both files.
- `test_corrupt_pdf_logged_as_failed_or_zero_segments`: Same setup as above but verify via the summary report string that the corrupt PDF is either in the failed count or processed count (depending on whether the extractor returns empty text or raises).
- `test_empty_file_no_crash`: Create a 0-byte `empty.txt` in a temp inbox, run `run_ingestion`, assert no exception raised, assert the summary shows the file was processed.
- `test_empty_file_creates_artifact_with_zero_segments`: Create a 0-byte `empty.txt`, run `run_ingestion`, query `artifacts` for the row, assert `text_raw == ""` and `text_clean == ""`, query `segments` filtered by that `artifact_id`, assert count is 0.
- `test_unsupported_extension_excluded_by_scan`: Create files `data.xlsx`, `photo.png`, `notes.txt` in a temp directory, call `scan_inbox`, assert result contains only the `.txt` file path.
- `test_unsupported_extension_not_counted_in_report`: Create `data.xlsx` and `notes.txt` in inbox, run `run_ingestion`, assert summary shows "1 new files found" (only the `.txt` is counted).
- `test_pipeline_continues_after_failure`: Create three `.txt` files, monkeypatch `pipeline.ingest.extract` to raise on the second file, run `run_ingestion`, assert summary shows "2 successfully processed, 1 failed", assert 2 artifact rows in DB.
- `test_whitespace_only_file_zero_segments`: Create a `.txt` file containing only `"   \n\n   \n"`, run `run_ingestion`, assert artifact row exists with non-empty `text_raw`, assert `segments` count for that artifact is 0.

### Integration/E2E Tests (if applicable)
- `test_mixed_edge_case_inbox`: Create an inbox with a corrupt PDF, an empty TXT, an unsupported `.png`, a whitespace-only `.txt`, and one valid resume TXT. Run `run_ingestion`. Assert: unsupported file is not counted, valid file has segments, empty and whitespace files have zero segments, corrupt PDF is handled gracefully, and the pipeline completes without crashing.

## Files to Create/Modify
- `tests/unit/test_ingest_edge_cases.py` — New test file with all edge case tests for corrupt, empty, unsupported, and zero-segment scenarios (create)
- `tests/fixtures/corrupt.pdf` — Corrupt PDF fixture file containing invalid bytes (create, just `b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE"`)
- `tests/fixtures/empty.txt` — Empty 0-byte file fixture (create)
