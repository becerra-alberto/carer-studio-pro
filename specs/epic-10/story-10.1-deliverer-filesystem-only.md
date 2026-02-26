---
id: "10.1"
epic: 10
title: "Deliverer Filesystem-Only Refactoring"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: []
---

# Story 10.1 — Deliverer Filesystem-Only Refactoring

## User Story
As a pipeline developer, I want the deliverer to perform only filesystem operations so that all run-level DB writes are consolidated in generate.py, eliminating split-ownership bugs where a crash between the deliverer's DB commit and generate's finalization could leave runs in an inconsistent state.

## Technical Context

Currently `pipeline/deliverer.py` performs both filesystem operations (writing PDFs, JSON, and run_summary.md to the delivery directory) and database operations (upserting `run_outputs` and updating `runs.status` to `'success'`). This dual responsibility creates a split-ownership risk: if the deliverer commits to the DB but generate.py fails before its own finalization, the run record is left in an inconsistent state.

Decision 13 (locked): `generate` is the single owner of all run DB writes. `deliverer` is filesystem-only.

### Refactoring Plan

1. **Remove all DB operations from `deliver()` in `pipeline/deliverer.py`.** Delete the `db_conn` parameter entirely. The function no longer imports `sqlite3` or touches the database.

2. **Return a `DeliveryResult` dataclass** instead of a bare `str` (delivery directory path). The dataclass captures everything generate.py needs to write the DB records:

```python
from dataclasses import dataclass, field

@dataclass
class DeliveryResult:
    resume_path: str | None
    cover_letter_path: str | None
    delivery_dir: str
    delivered_at: str  # ISO 8601 timestamp
    files: list[dict]  # [{filename, size_bytes, sha256}]
```

Each entry in `files` records the filename, size in bytes, and SHA-256 hash of every file written to the delivery directory. This provides a verifiable manifest for downstream auditing.

3. **Update `generate.py` Stage 10-11.** Stage 10 calls `deliver()` (filesystem only) and receives `DeliveryResult`. Stage 11 commits all DB writes in a single transaction:
   - INSERT into `run_outputs` (resume_pdf_path, cover_letter_pdf_path, resume_json, cover_letter_json, lint_report_json, delivery_directory)
   - UPDATE `runs` (status='success', ended_at, timing_breakdown, prompt_versions, model_versions, template_versions, pipeline_version)

4. **Ordering guarantee:** Filesystem delivery precedes DB commit. If delivery succeeds but the DB commit fails, PDFs exist on disk but the run shows no outputs -- recoverable by re-triggering or manual DB fixup. The reverse (DB committed but files missing) is impossible under this ordering.

5. **Signature change in `deliver()`.** Remove `db_conn` and `run_id` parameters. The function only needs: company, role, date_str, resume_pdf, cover_letter_pdf, resume_dict, cover_letter_dict, lint_result, atoms, keywords_covered, must_haves_coverage, prompt_versions, model_versions, template_versions, settings. It returns `DeliveryResult`.

6. **generate.py Stage 11** already performs an upsert into `run_outputs` and updates `runs` -- the existing code at lines 918-968 is the target. After this refactoring, that code becomes the sole DB write path. The deliverer's DB writes (lines 378-409 in deliverer.py) are deleted.

## Acceptance Criteria

### AC1: Deliverer performs no DB operations
- **Given** the refactored `deliver()` function
- **When** it is called with valid inputs
- **Then** it writes files to the delivery directory and returns a `DeliveryResult` without any `sqlite3.Connection` parameter or DB interaction

### AC2: DeliveryResult contains all required fields
- **Given** a successful `deliver()` call
- **When** the returned `DeliveryResult` is inspected
- **Then** it has `resume_path` (str), `cover_letter_path` (str), `delivery_dir` (str), `delivered_at` (ISO 8601 string), and `files` (list of dicts with `filename`, `size_bytes`, `sha256` keys)

### AC3: File manifest is accurate
- **Given** a successful `deliver()` call that writes 6 files
- **When** the `files` list in `DeliveryResult` is inspected
- **Then** it contains exactly 6 entries, each with correct `filename`, `size_bytes` matching the actual file size, and `sha256` matching the actual file hash

### AC4: Generate Stage 11 commits all DB writes in a single transaction
- **Given** the pipeline reaches Stage 11 with a `DeliveryResult`
- **When** Stage 11 executes
- **Then** both the `run_outputs` INSERT and the `runs` status UPDATE are committed in a single `conn.commit()` call

### AC5: Filesystem-first ordering preserved
- **Given** the pipeline reaches Stage 10
- **When** `deliver()` is called and succeeds
- **Then** all files exist on disk before Stage 11 attempts any DB writes

### AC6: Delivery failure prevents DB writes
- **Given** the pipeline reaches Stage 10
- **When** `deliver()` raises a `DeliveryError`
- **Then** no `run_outputs` row is written and `runs.status` is not set to `'success'`

### AC7: Cleanup on partial delivery unchanged
- **Given** a filesystem write fails mid-delivery (e.g., after resume.pdf but before lint_report.json)
- **When** the `DeliveryError` is raised
- **Then** the partially written delivery directory is removed (best-effort cleanup, same as current behavior)

## Test Definition

### Unit Tests
- `test_deliver_returns_delivery_result` -- Call `deliver()` with valid inputs in a temp directory. Verify it returns a `DeliveryResult` instance with all fields populated.
- `test_delivery_result_file_manifest` -- After `deliver()`, verify `files` list has 6 entries with correct filenames (`resume.pdf`, `cover_letter.pdf`, `resume.json`, `cover_letter.json`, `lint_report.json`, `run_summary.md`), accurate `size_bytes`, and valid `sha256` hashes.
- `test_deliver_no_db_parameter` -- Verify `deliver()` signature has no `db_conn` or `conn` parameter (inspect the function signature).
- `test_deliver_no_sqlite_import` -- Verify `pipeline/deliverer.py` does not import `sqlite3` after refactoring.
- `test_generate_stage_11_single_transaction` -- Mock the connection and verify that `run_outputs` INSERT and `runs` UPDATE happen before a single `commit()` call.
- `test_delivery_error_prevents_db_writes` -- Simulate `deliver()` raising `DeliveryError`. Verify `run_outputs` table has no rows for the run_id and `runs.status` is not `'success'`.
- `test_delivery_result_paths_match_disk` -- Verify `resume_path` and `cover_letter_path` in `DeliveryResult` point to files that actually exist on disk.

### Integration/E2E Tests
- Covered by Story 10.6 (HITL E2E Tests) which exercises the full pipeline end-to-end, including the refactored delivery path.

## Files to Create/Modify
- `pipeline/deliverer.py` -- Remove `db_conn` parameter, remove all DB writes, add `DeliveryResult` dataclass, return `DeliveryResult` from `deliver()`, compute file manifest with size/hash (modify)
- `pipeline/generate.py` -- Update Stage 10 to receive `DeliveryResult`, consolidate all DB writes (run_outputs + runs status) into Stage 11 single transaction, remove duplicate upsert logic (modify)
- `tests/unit/test_deliverer_refactor.py` -- Unit tests for filesystem-only deliverer and DeliveryResult (create)
