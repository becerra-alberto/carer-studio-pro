---
id: "5.4"
epic: 5
title: "Unit Tests for Hash-Based Skip, Transactional Integrity, and Review Queue State"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["3.4", "3.7", "4.2"]
---

# Story 5.4 — Unit Tests for Hash-Based Skip, Transactional Integrity, and Review Queue State

## User Story
As a developer, I want unit tests that verify already-processed files are skipped via content hash, database transactions are atomic (no partial writes on failure), and the review queue correctly transitions atom states — so that incremental processing, crash safety, and the HITL workflow are provably correct.

## Technical Context
These tests validate three critical pipeline invariants:

**Hash-based skip** (Story 3.4): When `ingest_artifacts` encounters a file whose SHA-256 hash already exists in the `artifacts` table, it skips the file and logs "already processed". This is the foundation of incremental processing — re-running the pipeline on the same documents is a no-op.

**Transactional integrity** (FR-43): All writes are wrapped in SQLite transactions. If a crash or exception occurs mid-write (e.g., after inserting an artifact but before inserting its segments), the transaction rolls back and the database is unchanged. Tests simulate this by injecting exceptions at specific points in the write path.

**Review queue** (Story 3.7): `review_atoms` presents pending atoms and supports Accept, Reject, and Skip actions. Accept sets `review_status="accepted"`, Reject sets `"rejected"`, Skip leaves `"pending"`. Progress is persisted — restarting the review resumes from the first pending atom, not from the beginning.

All tests use the `temp_db` fixture and `sample_artifacts_dir` fixture from conftest.py. No real user directories are accessed.

## Acceptance Criteria

### AC1: File with Existing Hash Is Skipped
- **Given** a file has been ingested and its SHA-256 hash is recorded in the `artifacts` table
- **When** `ingest_artifacts` encounters the same file again
- **Then** the file is skipped, no new rows are inserted into `artifacts` or `segments`, and the log contains "already processed"

### AC2: New Files Are Processed Alongside Skipped Files
- **Given** an inbox containing one already-processed file and one new file
- **When** `ingest_artifacts` runs
- **Then** exactly one new artifact record is created (for the new file), the skipped file count is 1, and the processed file count is 1

### AC3: Mid-Write Failure Leaves Database Unchanged
- **Given** the pipeline begins inserting an artifact and its segments within a transaction
- **When** an exception is raised after the artifact INSERT but before segment INSERTs complete
- **Then** the transaction rolls back, the `artifacts` table has zero new rows, the `segments` table has zero new rows, and the database is in the same state as before the attempted write

### AC4: Review Queue Accept/Reject/Skip Transitions
- **Given** an atom exists with `review_status="pending"`
- **When** the user selects "Accept" in the review queue
- **Then** `review_status` is updated to `"accepted"` and `updated_at` is refreshed
- **When** the user selects "Reject" on a different pending atom
- **Then** `review_status` is updated to `"rejected"`
- **When** the user selects "Skip" on a third pending atom
- **Then** `review_status` remains `"pending"`

### AC5: Review Queue Resumes from Last Position
- **Given** 5 pending atoms exist and the user accepts the first 2 then exits
- **When** `review_atoms` is restarted
- **Then** the first atom presented is the 3rd atom (first remaining pending), not the 1st; the pending count displayed is 3

## Test Definition

### Unit Tests
- `test_hash_skip_existing_file`: Insert artifact with known hash, call ingest on the same file, assert no new artifact rows.
- `test_hash_skip_logs_message`: Mock the logger, ingest an already-processed file, assert log contains "already processed".
- `test_hash_skip_new_file_processed`: Insert one artifact, ingest a dir with that file plus a new file, assert exactly one new artifact row.
- `test_hash_computed_correctly`: Compute SHA-256 of `sample_resume.pdf` manually, ingest it, assert stored hash matches.
- `test_hash_skip_modified_file_reprocessed`: Ingest a file, modify its content (different hash), re-ingest, assert a new artifact row is created.
- `test_transaction_rollback_on_artifact_error`: Monkeypatch the segment insertion to raise an exception, attempt ingest, assert `artifacts` table unchanged (zero new rows).
- `test_transaction_rollback_on_segment_error`: Insert artifact succeeds but segment insert raises, assert both artifact and segment tables are unchanged.
- `test_transaction_rollback_preserves_existing_data`: Pre-populate DB with one artifact, trigger a failed ingest of a new file, assert the existing artifact is untouched.
- `test_transaction_success_commits_all`: Ingest one file successfully, assert both artifact and its segments are present.
- `test_review_accept_sets_accepted`: Create a pending atom, call review accept action, assert `review_status == "accepted"`.
- `test_review_reject_sets_rejected`: Create a pending atom, call review reject action, assert `review_status == "rejected"`.
- `test_review_skip_remains_pending`: Create a pending atom, call review skip action, assert `review_status == "pending"`.
- `test_review_accept_updates_timestamp`: Record `updated_at` before accept, call accept, assert `updated_at` has changed.
- `test_review_resume_skips_accepted`: Create 3 atoms (1 accepted, 2 pending), start review, assert first presented atom is the first pending one.
- `test_review_resume_shows_correct_pending_count`: Create 5 atoms (2 accepted, 3 pending), start review, assert pending count displayed is 3.
- `test_review_empty_queue`: Create zero pending atoms, start review, assert message "No pending atoms to review" and clean exit.

### Integration/E2E Tests (if applicable)
- `test_full_ingest_idempotent`: Run `ingest_artifacts` on fixture dir twice, assert artifact count is the same after both runs and no duplicate segments exist.

## Files to Create/Modify
- `tests/unit/test_ingest.py` — Unit tests for hash-based skip logic and transactional integrity during ingestion (create)
- `tests/unit/test_review.py` — Unit tests for review queue state transitions, resume behavior, and edge cases (create)
