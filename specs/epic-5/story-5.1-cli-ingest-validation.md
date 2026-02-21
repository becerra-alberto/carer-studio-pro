---
id: "5.1"
epic: 5
title: "Validate ingest_artifacts CLI end-to-end with programmatic args, summary output, and DB creation"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: medium
depends_on: ["3.1"]
batch: 3
covers: ["FR-31", "FR-33", "G-5", "SM-8", "AC-1.1", "AC-1.2", "AC-1.3", "AC-1.4", "AC-1.5"]
---

# Story 5.1 — Validate ingest_artifacts CLI end-to-end with programmatic args, summary output, and DB creation

## User Story
As a developer, I want automated tests that invoke the `ingest_artifacts` CLI entry point with explicit `--inbox` and `--db` arguments and verify it creates the database, processes fixture documents, produces a structured summary report, and returns correct exit codes — so that the CLI contract is provably correct and never accidentally touches real user directories.

## Technical Context
The `ingest_artifacts` function in `pipeline/cli.py` is a thin wrapper around `run_ingestion()` from `pipeline/ingest.py`. It:

1. Parses `--inbox`, `--db`, and `--debug` flags via `argparse` (accepting an optional `argv` list for programmatic invocation).
2. Resolves paths through `Settings` defaults or explicit CLI overrides.
3. Delegates to `run_ingestion(inbox_path, db_path)`, which orchestrates scan, hash, extract, normalize, segment, and store.
4. Prints the summary report string returned by `run_ingestion()`.

The CLI is registered as a console script (`ingest-artifacts = "pipeline.cli:ingest_artifacts"` in `pyproject.toml`), but tests should invoke the Python function directly with `argv` to avoid subprocess overhead and keep test isolation simple.

Key behaviors under test:
- **DB auto-creation**: `run_ingestion()` calls `db_path.parent.mkdir(parents=True, exist_ok=True)` and `run_migrations()` before any writes, so the database file and its parent directories are created on first run.
- **Summary report format**: The report follows the pattern `"{N} new files found, {M} skipped (already processed), {P} successfully processed, {F} failed"`.
- **Path isolation**: Tests must pass `--inbox` and `--db` pointing to `tmp_path`-based directories. The `Settings` defaults (`~/Documents/JobApps/...`) must never be reached.
- **Exit behavior**: The function returns `None` on success (implicit exit code 0). Unhandled exceptions would cause a non-zero exit when run as a console script, but FR-33 requires clean error handling.

Existing fixtures from `tests/conftest.py`:
- `temp_db` -- provides a pre-migrated SQLite connection (but for this story we need to test DB *creation*, so some tests will use a raw `tmp_path` without `temp_db`).
- `sample_artifacts_dir` -- copies fixture PDFs, DOCXs, and TXTs into a temp inbox directory.

## Acceptance Criteria

### AC1: CLI Accepts --inbox and --db Arguments and Processes Fixture Documents
- **Given** a temporary inbox directory containing fixture documents (PDF, DOCX, TXT) and a non-existent database path under `tmp_path`
- **When** `ingest_artifacts(["--inbox", str(inbox_dir), "--db", str(db_path)])` is called
- **Then** the function completes without raising an exception, the database file exists at `db_path`, and the `artifacts` table contains one row per fixture document with non-empty `text_raw` and `text_clean` columns, and each artifact has at least one row in the `segments` table

### AC2: Database Is Created If It Does Not Already Exist
- **Given** a `db_path` pointing to a file inside a directory that does not yet exist (e.g., `tmp_path / "nested" / "dir" / "test.db"`)
- **When** `ingest_artifacts` is called with that `--db` path
- **Then** the parent directories are created, the database file is created, migrations are applied (the `artifacts` table exists), and ingestion proceeds normally

### AC3: Summary Report Contains Correct Counts
- **Given** an inbox with N supported fixture files and a fresh (empty) database
- **When** `ingest_artifacts` is called and its stdout is captured
- **Then** the printed output matches the pattern `"{N} new files found, 0 skipped (already processed), {N} successfully processed, 0 failed"` where N equals the number of fixture files

### AC4: Exit Code Is Zero on Success, Non-Zero on Fatal Error
- **Given** a valid inbox and database path
- **When** `ingest_artifacts` completes successfully
- **Then** it returns `None` (no exception), which translates to exit code 0 when run as a console script
- **Given** an inbox path that is a file (not a directory) or otherwise triggers a fatal error
- **When** `ingest_artifacts` is called
- **Then** the function either raises `SystemExit` with a non-zero code or logs the error and exits cleanly without writing partial data

### AC5: CLI Never Touches Real User Directories
- **Given** the test passes explicit `--inbox` and `--db` arguments pointing to `tmp_path`
- **When** `ingest_artifacts` runs
- **Then** no file I/O occurs under `~/Documents/JobApps/` or any other real user directory; the `Settings` defaults are bypassed entirely by the explicit CLI arguments

## Test Definition

### Unit Tests (`tests/unit/test_cli_ingest.py`)

- `test_ingest_cli_creates_db_and_processes_files`: Call `ingest_artifacts` with `--inbox` and `--db` pointing to temp directories. Assert the DB file exists, `artifacts` table has rows matching fixture file count, each artifact has non-empty `text_raw` and `text_clean`, and each artifact has at least one segment.
- `test_ingest_cli_creates_nested_db_directory`: Use a `--db` path with multiple non-existent parent directories. Assert the full directory tree and DB file are created.
- `test_ingest_cli_summary_output_format`: Capture stdout via `capsys`. Assert the printed line matches `"{N} new files found, 0 skipped (already processed), {N} successfully processed, 0 failed"`.
- `test_ingest_cli_summary_with_skipped_files`: Run ingestion twice on the same inbox. On the second run, capture stdout and assert the skipped count equals N and processed count equals 0.
- `test_ingest_cli_exit_code_zero_on_success`: Call `ingest_artifacts` with valid args. Assert it returns `None` (no exception raised).
- `test_ingest_cli_handles_empty_inbox`: Call with an empty temp directory. Assert no exception, DB is created, `artifacts` table has 0 rows, and summary shows "0 new files found".
- `test_ingest_cli_handles_nonexistent_inbox`: Call with a `--inbox` path that does not exist. Assert the function completes without unhandled exception (FR-33) and summary shows 0 files.
- `test_ingest_cli_artifact_type_inference`: Call with fixture files named `sample_resume.pdf` and `cover_letter_sample.docx`. Assert the corresponding `artifact_type` values are `"resume"` and `"cover_letter"`.
- `test_ingest_cli_does_not_touch_user_dirs`: Monkeypatch `Path.home()` to raise an error. Pass explicit `--inbox` and `--db` args. Assert the function completes successfully (proving it never resolves `~` via defaults).
- `test_ingest_cli_debug_flag`: Call with `--debug`. Assert logging level is set to `DEBUG`.

### Integration/E2E Tests (if applicable)
- None for this story. CLI integration is validated via direct function invocation with `argv` injection, which exercises the full code path without subprocess overhead.

## Files to Create/Modify
- `tests/unit/test_cli_ingest.py` -- New test file (create). Contains all tests listed above. Uses `sample_artifacts_dir` and `tmp_path` fixtures. No dependency on `temp_db` fixture (tests verify DB creation from scratch).
