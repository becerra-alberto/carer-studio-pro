---
id: "3.4"
epic: 3
title: "Implement ingest_artifacts CLI Command with Hash-Based Skip and DB Writes"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: large
depends_on: ["1.1", "1.3", "3.1", "3.2"]
---

# Story 3.4 — Implement ingest_artifacts CLI Command with Hash-Based Skip and DB Writes

## User Story
As a job seeker, I want to run a single CLI command that scans my inbox for career documents, skips files I have already processed, extracts and normalizes their text, and stores structured records in my local database so that my documents are reliably ingested without duplicates or partial records.

## Technical Context
The `ingest_artifacts` CLI command orchestrates the full ingestion flow:

1. **Scan** `~/Documents/JobApps/inbox/artifacts/` for supported files (`.pdf`, `.docx`, `.txt`, `.md`)
2. **Hash** each file with SHA-256
3. **Skip** files whose hash already exists in the `artifacts` table
4. **Extract** text via the Story 3.1 extractor factory
5. **Normalize** `text_raw` into `text_clean`: unify whitespace (collapse runs of spaces/tabs to single space, normalize line endings to `\n`), normalize unicode bullets/dashes to ASCII equivalents, strip repeated headers/footers (detect via page-boundary repetition)
6. **Store** artifact record with `file_path`, `file_hash`, `file_type`, `text_raw`, `text_clean`, `parse_meta`, `ingested_at`
7. **Segment** `text_clean` via the Story 3.2 segmenter
8. **Store** segments with `artifact_id`, `segment_type`, `text`, `start_offset`, `end_offset`
9. **Report** summary: "X new files found, Y skipped (already processed), Z successfully processed, W failed"

All database writes for a single file (artifact + its segments) are wrapped in a single transaction. If any step fails for a file, the transaction rolls back and the file is logged as failed — processing continues with the next file.

DB path is configurable via `--db` flag (default `~/Documents/JobApps/pipeline.db`). The command supports `--help`.

## Acceptance Criteria

### AC1: New Files Extracted and Stored Transactionally
- **Given** 3 new PDF/DOCX/TXT files in the inbox that have not been processed before
- **When** `ingest_artifacts` runs
- **Then** each file has an artifact record and associated segment records in the database, all written within a single transaction per file

### AC2: Hash-Based Skip for Already-Processed Files
- **Given** 2 files in the inbox where 1 has a SHA-256 hash already in the `artifacts` table
- **When** `ingest_artifacts` runs
- **Then** the already-processed file is skipped (no re-extraction, no duplicate record), and the new file is processed normally

### AC3: Text Normalization Applied Correctly
- **Given** a document with unicode bullet characters (e.g., `\u2022`, `\u2013`), inconsistent whitespace, and repeated header text on each page
- **When** the ingestion pipeline normalizes the text
- **Then** `text_clean` has ASCII bullet/dash equivalents, collapsed whitespace, normalized line endings, and repeated headers/footers stripped; `text_raw` remains unchanged

### AC4: Crash Safety via Transactional Writes
- **Given** a file whose extraction succeeds but segmentation raises an unexpected error
- **When** the transaction for that file rolls back
- **Then** no partial artifact or segment records exist for that file in the database, and the next file continues processing normally

### AC5: CLI Summary Report and Help
- **Given** a run that finds 5 files (2 skipped, 2 processed, 1 failed)
- **When** the command completes
- **Then** stdout displays "5 new files found, 2 skipped (already processed), 2 successfully processed, 1 failed" and `--help` prints usage information with flag descriptions

## Test Definition

### Unit Tests
- `test_sha256_hash_computation`: Known file content produces expected hash
- `test_skip_existing_hash`: File with existing hash in DB is not re-extracted
- `test_normalize_unicode_bullets`: `\u2022` replaced with `- `, `\u2013` with `-`
- `test_normalize_whitespace`: Multiple spaces/tabs collapsed, line endings unified to `\n`
- `test_strip_repeated_headers`: Text with identical header on 3 pages has headers removed in text_clean
- `test_artifact_record_fields`: Stored artifact has all required fields (file_path, file_hash, file_type, text_raw, text_clean, parse_meta, ingested_at)
- `test_segments_stored_with_artifact_id`: Segments reference correct artifact_id
- `test_transaction_rollback_on_error`: Simulated segmenter error leaves no partial records
- `test_processing_continues_after_failure`: Failed file does not block subsequent files
- `test_summary_report_counts`: Verify report string matches actual skip/process/fail counts

### Integration/E2E Tests (if applicable)
- `test_ingest_end_to_end`: Place 3 fixture files in a temp inbox, run ingest, verify DB contains 3 artifacts with correct segments
- `test_ingest_idempotent`: Run ingest twice on same files, verify no duplicates on second run
- `test_ingest_mixed_formats`: Inbox with one PDF, one DOCX, one TXT — all processed correctly
- `test_help_flag`: `ingest_artifacts --help` exits 0 and prints usage text

## Files to Create/Modify
- `pipeline/ingest.py` — CLI entry point, scan/hash/skip logic, text normalization, orchestration of extract + segment + store with transactional writes (create)
