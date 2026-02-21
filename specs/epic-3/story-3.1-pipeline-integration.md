---
id: "3.1"
epic: 3
title: "Integration test: ingest fixture PDF through segmentation and atomization to atoms in SQLite"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
covers: ["FR-6", "FR-7", "FR-8", "FR-16", "FR-17", "FR-18", "G-1", "SM-3"]
priority: critical
estimation: large
depends_on: ["1.1", "1.2"]
batch: 2
---

# Story 3.1 — Integration test: ingest fixture PDF through segmentation and atomization to atoms in SQLite

## User Story
As a developer, I want a single integration test that exercises the complete pipeline from a fixture PDF on disk through text extraction, normalization, segmentation, artifact/segment storage, atomization via the claude shim, and atom/atom_source writes into SQLite — so that the full provenance chain (artifact -> segments -> atoms -> atom_sources) is verified end-to-end and regressions across module boundaries are caught automatically.

## Technical Context
The pipeline modules (`ingest.py`, `segmenter.py`, `atomizer.py`, `llm.py`) have individual unit tests, but no test validates the complete flow across all boundaries in a single execution. This story creates that integration test.

The test flow mirrors the production pipeline:
1. **Ingestion** (`run_ingestion`): Takes `sample_resume.pdf` from `tests/fixtures/`, extracts text via `pipeline/extractors/pdf.py`, normalizes via `normalize_text`, segments via `segment_text`, and stores the artifact row and segment rows in a single transaction via `_store_artifact_and_segments`.
2. **Atomization** (`atomize`): Queries eligible segments (type `bullet` or `paragraph`, not `boilerplate_generic`) from the database, invokes the LLM (via claude shim) for each, validates the response against `AtomizerOutput` (Pydantic), and stores valid atoms in `atoms` with provenance in `atom_sources`.
3. **Provenance verification**: The test asserts the full chain of foreign key relationships — every `atom_sources` row references a valid `atom_id`, `segment_id`, and `artifact_id` that exist in their respective tables.

Key infrastructure:
- `temp_db` fixture (`tests/conftest.py`): provides a fresh SQLite database with migrations applied per test, using `tmp_path` so no real user directories are touched.
- `mock_claude` fixture (`tests/conftest.py`): patches `CLAUDE_CLI_PATH` to `tests/fixtures/claude_shim.py`, which returns valid `AtomizerOutput` JSON by default.
- `sample_artifacts_dir` fixture (`tests/conftest.py`): copies fixture files (including `sample_resume.pdf`) into a temp inbox directory.
- The shim returns hardcoded `artifact_id` and `segment_id` values in its `evidence_refs`. The atomizer stores whatever the LLM returns, so the test must account for the shim's hardcoded IDs in `evidence_refs` JSON while the `atom_sources` table rows use the actual IDs from `_store_atom`.
- The `atoms` table CHECK constraint limits `review_status` to `('pending', 'accepted', 'rejected', 'merged')`. New atoms from the atomizer are always `'pending'`.

Database tables involved:
- `artifacts` — one row per ingested file (artifact_id, artifact_type, text_raw, text_clean, file_hash).
- `segments` — N rows per artifact (segment_id, artifact_id, segment_text, segment_type, start_offset, end_offset, boilerplate_status).
- `atoms` — one row per extracted career claim (atom_id, atom_type, text_canonical, evidence_refs JSON, review_status).
- `atom_sources` — join table (atom_id, segment_id, artifact_id, start_offset, end_offset, quote).
- `failed_atomization` — quarantine table for invalid LLM outputs (should have zero rows in the happy-path test).

## Acceptance Criteria

### AC1: Ingestion creates artifact and segments from fixture PDF
- **Given** `sample_resume.pdf` is in the temp inbox directory and the temp database has migrations applied
- **When** `run_ingestion(inbox_path, db_path)` is called
- **Then** exactly one row exists in the `artifacts` table with `artifact_type='resume'`, non-empty `text_raw`, non-empty `text_clean`, and a valid SHA-256 `file_hash`; and at least one row exists in `segments` whose `artifact_id` matches the artifact, each with a valid `segment_type` from the allowed enum values and non-overlapping `start_offset`/`end_offset` pairs

### AC2: Atomization produces atoms with correct schema from eligible segments
- **Given** the artifact and segments from AC1 exist in the database, and the claude shim is active (returning valid `AtomizerOutput` JSON)
- **When** `atomize(conn, claude_cli=shim_path)` is called
- **Then** at least one row exists in the `atoms` table with `review_status='pending'`, a valid `atom_type` from the `AtomType` enum (`achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`), a non-empty `text_canonical`, and a non-empty `evidence_refs` JSON array; and `atomize` returns stats with `atoms_created >= 1` and `failures == 0`

### AC3: Atom sources establish complete provenance chain
- **Given** atoms exist from AC2
- **When** the `atom_sources` table is queried
- **Then** every atom in `atoms` has at least one corresponding row in `atom_sources`; each `atom_sources` row references an `atom_id` that exists in `atoms`, a `segment_id` that exists in `segments`, and an `artifact_id` that exists in `artifacts`; and each row has a non-empty `quote` string

### AC4: No rows in failed_atomization for happy-path run
- **Given** the full pipeline (ingestion + atomization) has completed with the valid shim
- **When** the `failed_atomization` table is queried
- **Then** zero rows exist, confirming no segment failed validation or parsing

### AC5: Only eligible segments are sent to atomization
- **Given** the segments table contains rows of various `segment_type` values (bullet, paragraph, header, contact_block, signature, boilerplate_candidate) after ingestion
- **When** `atomize(conn, claude_cli=shim_path)` is called
- **Then** the number of segments processed (from `atomize` return stats `segments_processed`) equals the count of segments in the database with `segment_type IN ('bullet', 'paragraph') AND boilerplate_status NOT IN ('boilerplate_generic')`; no atom's provenance chain traces back to a segment with type `header`, `contact_block`, `signature`, or `boilerplate_candidate`

## Test Definition

### Integration Tests
- `test_full_pipeline_ingestion_creates_artifact`: Run `run_ingestion` with `sample_resume.pdf` in temp inbox. Assert exactly 1 artifact row with `artifact_type='resume'`, non-empty `text_raw` and `text_clean`, and valid `file_hash`.
- `test_full_pipeline_ingestion_creates_segments`: After ingestion, assert `segments` table has >= 1 row, all with `artifact_id` matching the artifact, valid `segment_type`, and `start_offset < end_offset`.
- `test_full_pipeline_atomization_creates_atoms`: After ingestion, run `atomize` with shim. Assert `atoms` table has >= 1 row with `review_status='pending'`, valid `atom_type`, non-empty `text_canonical`.
- `test_full_pipeline_atomization_stats`: Assert `atomize` return dict has `atoms_created >= 1`, `segments_processed >= 1`, and `failures == 0`.
- `test_full_pipeline_atom_sources_provenance_chain`: For every `atom_sources` row, assert the referenced `atom_id` exists in `atoms`, `segment_id` exists in `segments`, `artifact_id` exists in `artifacts`, and `quote` is non-empty.
- `test_full_pipeline_no_failed_atomization`: Assert `failed_atomization` table has 0 rows after the full run.
- `test_full_pipeline_only_eligible_segments_atomized`: Count segments with `segment_type IN ('bullet', 'paragraph') AND boilerplate_status NOT IN ('boilerplate_generic')`. Assert this equals `stats['segments_processed']` from `atomize`.
- `test_full_pipeline_evidence_refs_json_valid`: For each atom, parse `evidence_refs` JSON, assert it is a non-empty list where each entry has keys `artifact_id`, `segment_id`, `char_offset_start`, `char_offset_end`, and `quote` with `quote` non-empty.

### Integration/E2E Tests (if applicable)
All tests in this story are integration tests. They exercise the real `run_ingestion` and `atomize` functions against a real (temp) SQLite database with real fixture files, with only the `claude -p` subprocess mocked via the shim.

## Prerequisites (from premortem analysis)

### P1: Create `tests/integration/` directory
The `tests/integration/` directory does not exist. Create it with an `__init__.py` before writing the test file.

### P2: Fix claude shim to echo back real IDs
The `claude_shim.py` returns hardcoded `artifact_id` and `segment_id` values in `evidence_refs`. With `PRAGMA foreign_keys = ON`, these will cause `IntegrityError` when `_store_atom()` inserts into `atom_sources`. The shim must be updated to parse the interpolated `artifact_id` and `segment_id` from the prompt text and use them in the response. This is a blocking prerequisite for all integration tests that exercise atomization.

### P3: DB connection management
`run_ingestion(inbox_path, db_path)` creates and closes its own database connection internally. Tests must NOT use the `temp_db` fixture for the ingestion step. Instead, derive `db_path` from `tmp_path`, call `run_ingestion()`, then open a separate connection for `atomize()` and assertion queries. The `temp_db` fixture can be used for tests that only call `atomize()` on pre-seeded data.

## Files to Create/Modify
- `tests/integration/__init__.py` -- Empty package init for integration test directory (create)
- `tests/fixtures/claude_shim.py` -- Update shim to parse artifact_id and segment_id from prompt and echo them back in evidence_refs (modify)
- `tests/integration/test_pipeline_integration.py` -- New integration test file exercising the full pipeline: ingestion of `sample_resume.pdf`, atomization via claude shim, and verification of the complete provenance chain across artifacts, segments, atoms, and atom_sources tables (create)
