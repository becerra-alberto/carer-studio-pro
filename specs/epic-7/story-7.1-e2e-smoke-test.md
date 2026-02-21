---
id: "7.1"
epic: 7
title: "End-to-end smoke test: ingest, boilerplate, atomize, dedup, verify full provenance chain"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: large
depends_on: ["3.1", "3.3", "4.1"]
batch: 4
---

# Story 7.1 — End-to-end smoke test: ingest, boilerplate, atomize, dedup, verify full provenance chain

## User Story

As a developer completing Phase 1 of the ingestion pipeline,
I want a single comprehensive smoke test that exercises the entire pipeline end-to-end — from file ingestion through boilerplate detection, atomization, and deduplication — verifying the full provenance chain at every stage,
so that I have confidence the pipeline modules compose correctly and no data integrity invariants are violated across module boundaries.

## Technical Context

This smoke test validates the cross-module integration that individual unit tests (Stories 5.1-5.4) cannot cover. It exercises the real pipeline functions in sequence against fixture documents, using only the `claude_shim.py` to avoid live LLM calls. The test operates on multiple document types (PDF resume, DOCX cover letter, TXT) to exercise all three extractors and produce enough cross-document segments for boilerplate detection to be meaningful.

The pipeline stages under test, in order:

1. **Ingestion** (`pipeline/ingest.py`) — `run_ingestion()` scans the inbox, computes SHA-256 hashes, extracts text via type-specific extractors, normalizes, segments, and stores artifacts + segments in a single transaction.
2. **Boilerplate detection** (`pipeline/boilerplate.py`) — `classify_segments()` + `apply_classification_to_db()` clusters segments across documents via MinHash/LSH and updates `segments.boilerplate_status`.
3. **Atomization** (`pipeline/atomizer.py`) — `atomize()` fetches eligible segments (bullet/paragraph, not boilerplate_generic), invokes the LLM shim, validates against `AtomizerOutput`, writes atoms + atom_sources, quarantines failures.
4. **Deduplication** (`pipeline/dedup.py`) — `run_dedup()` merges exact-duplicate atoms by `text_canonical` hash and flags near-duplicates by SimHash distance.

Key fixtures and infrastructure:
- `temp_db` — isolated SQLite database with migrations applied (from `conftest.py`).
- `sample_artifacts_dir` — temporary inbox directory populated with fixture files from `tests/fixtures/`.
- `mock_claude` — patches `CLAUDE_CLI_PATH` to point to `claude_shim.py`.
- Fixture files: `tests/fixtures/sample_resume.pdf`, `tests/fixtures/sample_cover.docx`, `tests/fixtures/sample_plain.txt`, `tests/fixtures/sample_resume.txt`.
- **Note:** The `sample_artifacts_dir` fixture copies ALL matching files from `tests/fixtures/` (4 files total, not 3). Tests should account for 4 artifacts or explicitly filter to the desired subset.

The test also verifies dedup behavior by re-running ingestion on the same documents and confirming that artifact-level dedup (file hash check) prevents duplicate artifacts, and that atom-level dedup correctly handles any duplicate atoms produced across overlapping document content.

**Covers PRD goals:** G-1 (full pipeline integration test), G-2 (existing tests still pass), SM-3 (ingestion through atomization), SM-10 (cold clone pass).

## Acceptance Criteria

### AC1: All artifacts stored with correct hashes and types

- **Given** a temporary inbox containing `sample_resume.pdf`, `sample_cover.docx`, `sample_plain.txt`, and `sample_resume.txt`
- **When** `run_ingestion(inbox_path, db_path)` completes
- **Then** the `artifacts` table contains exactly 4 rows, each with a non-empty `file_hash` (64-character lowercase hex SHA-256), non-empty `text_raw` and `text_clean`, correct `artifact_type` inference (`resume` for the PDF and resume TXT, `cover_letter` for the DOCX, `other` for the plain TXT), and `source_path` matching the fixture file path

### AC2: Segments correctly typed, boilerplate classified, and full provenance chain intact

- **Given** artifacts have been ingested and boilerplate detection has run
- **When** the `segments` table is queried
- **Then** every artifact has at least one segment, each segment has a valid `segment_type` (one of `bullet`, `paragraph`, `header`, `contact_block`, `signature`, `boilerplate_candidate`), non-overlapping `start_offset`/`end_offset` within its artifact, and `boilerplate_status` set to one of `unique_claim`, `boilerplate_generic`, or `boilerplate_reusable`; every `segment.artifact_id` references a valid row in `artifacts`

### AC3: Atoms created with valid types, provenance, and atom_sources linkage

- **Given** atomization has run on eligible segments via the claude shim
- **When** the `atoms` and `atom_sources` tables are queried
- **Then** at least one atom exists with `atom_type` from the `AtomType` enum, non-empty `text_canonical`, `review_status` in a valid state, and `evidence_refs` JSON containing at least one entry with valid `artifact_id`, `segment_id`, non-negative `char_offset_start`, positive `char_offset_end` (end > start), and non-empty `quote`; for every atom, at least one corresponding row exists in `atom_sources` with matching `atom_id` and valid `segment_id` referencing a real segment

### AC4: No orphaned records across any table

- **Given** the full pipeline (ingest, boilerplate, atomize, dedup) has completed
- **When** referential integrity is checked across all tables
- **Then** every `segments.artifact_id` exists in `artifacts.id`, every `atom_sources.atom_id` exists in `atoms.id`, every `atom_sources.segment_id` exists in `segments.id`, every `artifact_id` and `segment_id` in any atom's `evidence_refs` JSON references existing rows, and no rows exist in `failed_atomization` (all shim responses in default mode are valid)

### AC5: Re-running ingestion on the same documents triggers dedup and produces no new artifacts

- **Given** the full pipeline has completed once on the three fixture documents
- **When** `run_ingestion(inbox_path, db_path)` is called again with the same inbox
- **Then** the `artifacts` table still contains exactly 4 rows (no duplicates), the return summary indicates all files were skipped as already processed, and no new segments or atoms are created

## Test Definition

### Unit Tests

Not applicable — this story is purely an integration-level smoke test.

### Integration/E2E Tests

File: `tests/integration/test_smoke.py`

- `test_smoke_ingest_creates_artifacts_with_hashes` — Runs `run_ingestion()` on the fixture inbox, asserts 4 artifact rows with correct `file_hash` format, non-empty `text_raw`/`text_clean`, and correct `artifact_type` inference. **(AC1)**

- `test_smoke_segments_typed_and_boilerplate_classified` — After ingestion and `classify_segments()` + `apply_classification_to_db()`, asserts every artifact has >= 1 segment, each segment has valid `segment_type`, non-overlapping offsets, and a `boilerplate_status` value from the expected set. **(AC2)**

- `test_smoke_atoms_created_with_provenance` — After atomization via shim, asserts >= 1 atom with valid `atom_type`, non-empty `text_canonical`, valid `evidence_refs` JSON structure, and matching `atom_sources` rows. **(AC3)**

- `test_smoke_no_orphaned_records` — After full pipeline, runs foreign key integrity queries: segments reference valid artifacts, atom_sources reference valid atoms and segments, evidence_refs JSON references valid artifact_id and segment_id values, and `failed_atomization` table is empty. **(AC4)**

- `test_smoke_reingestion_is_noop` — Runs `run_ingestion()` a second time on the same inbox, asserts artifact count remains 4, no new segments created, and the summary string indicates all 4 files were skipped. **(AC5)**

## Prerequisites (from premortem analysis)

### P1: DB connection management
`run_ingestion()` creates and closes its own connection. Do NOT use the `temp_db` fixture for the ingestion step. Derive `db_path` from `tmp_path`, then open separate connections for subsequent pipeline stages (boilerplate, atomize, dedup) and assertions.

### P2: Depends on shim fix from story 3.1
Story 3.1 P2 updates the shim to echo back real artifact/segment IDs. This smoke test depends on that fix.

## Files to Create/Modify

- `tests/integration/test_smoke.py` — New integration test file with 5 smoke tests exercising the full pipeline end-to-end: ingestion, boilerplate classification, atomization via shim, deduplication, provenance chain validation, orphan detection, and re-ingestion dedup (create)
