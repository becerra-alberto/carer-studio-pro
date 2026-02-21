---
id: "2.2"
epic: 2
title: "Add scan_inbox filtering and artifact type inference tests"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: medium
estimation: small
depends_on: []
batch: 1
---

# Story 2.2 — Add scan_inbox filtering and artifact type inference tests

## User Story
As a developer, I want tests that verify `scan_inbox` correctly discovers only supported files in the inbox directory and `_infer_artifact_type` correctly maps filenames to artifact types — so that unsupported formats, hidden files, and empty directories never reach the extraction stage, and artifact classification is provably correct from filename heuristics.

## Technical Context
The `scan_inbox` function in `pipeline/ingest.py` is the entry point of the ingestion pipeline. It iterates over a directory and returns only files whose extensions are in `SUPPORTED_EXTENSIONS` (`.pdf`, `.docx`, `.txt`, `.md`), sorted by name. It also skips hidden files (those starting with `.`) because `Path.iterdir()` returns them but they fail the `suffix in SUPPORTED_EXTENSIONS` check unless they happen to end in a supported extension. The function returns an empty list if the directory does not exist (with a warning log), which is the correct behavior for a missing or empty inbox.

The `_infer_artifact_type` function applies case-insensitive filename stem matching to classify files: stems containing "resume" or "cv" map to `"resume"`, "cover" maps to `"cover_letter"`, "perf" or "review" maps to `"perf_review"`, and everything else defaults to `"other"`.

`SUPPORTED_EXTENSIONS` is defined in `pipeline/extractors/__init__.py` as `{".pdf": "pdf", ".docx": "docx", ".txt": "text", ".md": "text"}`.

These tests cover FR-1 (supported extension filtering), FR-2 (SHA-256 hash — indirectly via file presence), FR-3 (hash existence check — indirectly via dedup path), FR-4 (artifact type inference), and FR-5 (normalize_text — indirectly via the scan-to-infer chain). The primary focus is FR-1 and FR-4 as direct unit tests.

All tests use `tmp_path` pytest fixtures to create isolated inbox directories with test files. No real user directories are accessed.

## Acceptance Criteria

### AC1: Only Supported Extensions Are Returned
- **Given** an inbox directory containing files with extensions `.pdf`, `.docx`, `.txt`, `.md`, `.jpg`, `.png`, `.exe`, and `.csv`
- **When** `scan_inbox` is called on that directory
- **Then** only the `.pdf`, `.docx`, `.txt`, and `.md` files are returned, and no unsupported files appear in the result

### AC2: Hidden Files Are Excluded
- **Given** an inbox directory containing `.hidden_resume.pdf` and `resume.pdf`
- **When** `scan_inbox` is called on that directory
- **Then** only `resume.pdf` is returned; the hidden file is excluded because its suffix (after the last dot) is `.pdf` but the leading dot makes the stem empty and the file is a dotfile
- **Note** If the implementation does include hidden files with valid extensions, this test documents that behavior and the AC is adjusted accordingly

### AC3: Empty Directory Returns Empty List
- **Given** an inbox directory that exists but contains no files
- **When** `scan_inbox` is called on that directory
- **Then** an empty list is returned and no error is raised

### AC4: Non-Existent Directory Returns Empty List with Warning
- **Given** a path that does not exist on disk
- **When** `scan_inbox` is called with that path
- **Then** an empty list is returned and a warning is logged containing the path

### AC5: Artifact Type Is Correctly Inferred from Filename
- **Given** files named `my_resume_2024.pdf`, `CV_latest.docx`, `cover_letter_v2.txt`, `perf_self_assessment.pdf`, `annual_review.docx`, and `random_notes.txt`
- **When** `_infer_artifact_type` is called for each file path
- **Then** the results are `"resume"`, `"resume"`, `"cover_letter"`, `"perf_review"`, `"perf_review"`, and `"other"` respectively

## Test Definition

### Unit Tests
- `test_scan_inbox_returns_supported_extensions_only`: Create a `tmp_path` inbox with `.pdf`, `.docx`, `.txt`, `.md`, `.jpg`, `.png`, `.exe`, `.csv` files. Call `scan_inbox`. Assert result contains exactly the 4 supported files.
- `test_scan_inbox_results_sorted_by_name`: Create files `c.pdf`, `a.txt`, `b.docx` in inbox. Assert returned list is sorted alphabetically by filename.
- `test_scan_inbox_skips_hidden_files`: Create `.hidden.pdf` and `visible.pdf`. Assert only `visible.pdf` is returned.
- `test_scan_inbox_empty_directory`: Create an empty `tmp_path` directory. Assert `scan_inbox` returns `[]`.
- `test_scan_inbox_nonexistent_directory`: Pass a non-existent path. Assert `scan_inbox` returns `[]` and a warning is logged.
- `test_scan_inbox_skips_subdirectories`: Create a subdirectory named `subdir.pdf` inside inbox. Assert it is not returned (only files, not directories).
- `test_scan_inbox_case_insensitive_extensions`: Create files with `.PDF`, `.Docx`, `.TXT` extensions. Assert they are included (since `suffix.lower()` is used).
- `test_infer_artifact_type_resume`: Assert `_infer_artifact_type(Path("my_resume.pdf"))` returns `"resume"`.
- `test_infer_artifact_type_cv`: Assert `_infer_artifact_type(Path("CV_2024.docx"))` returns `"resume"`.
- `test_infer_artifact_type_cover_letter`: Assert `_infer_artifact_type(Path("cover_letter_v2.txt"))` returns `"cover_letter"`.
- `test_infer_artifact_type_perf_review`: Assert `_infer_artifact_type(Path("perf_self_assessment.pdf"))` returns `"perf_review"`.
- `test_infer_artifact_type_review_keyword`: Assert `_infer_artifact_type(Path("annual_review.docx"))` returns `"perf_review"`.
- `test_infer_artifact_type_default_other`: Assert `_infer_artifact_type(Path("random_notes.txt"))` returns `"other"`.
- `test_infer_artifact_type_case_insensitive`: Assert `_infer_artifact_type(Path("MY_RESUME.pdf"))` returns `"resume"` (stem is lowercased before matching).

## Files to Create/Modify
- `tests/unit/test_scan_inbox.py` — New test file with all unit tests for `scan_inbox` filtering and `_infer_artifact_type` inference (create)
