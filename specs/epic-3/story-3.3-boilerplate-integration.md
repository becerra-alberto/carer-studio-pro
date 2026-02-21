---
id: "3.3"
epic: 3
title: "Integration test: boilerplate classification updates segments and gates atomization"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: medium
depends_on: ["1.1", "1.2", "3.1"]
batch: 2
covers: ["FR-24", "FR-25", "FR-26", "G-8", "SM-6", "AC-7.1", "AC-7.2", "AC-7.3"]
---

# Story 3.3 — Integration test: boilerplate classification updates segments and gates atomization

## User Story

As a developer validating the ingestion pipeline end-to-end,
I want an integration test that proves boilerplate detection correctly classifies segments and that atomization respects those classifications,
so that I can be confident that generic boilerplate text (e.g., "I am writing to express my interest") never reaches the LLM and only substantive segments (e.g., "Increased throughput by 40%") are atomized.

## Technical Context

The boilerplate detection module (`pipeline/boilerplate.py`) uses MinHash/LSH clustering via `datasketch` to identify segments that repeat across multiple documents. It exposes two key functions:

1. **`classify_segments(segments, config)`** -- Takes a sequence of `SegmentInfo` objects (each with `segment_id`, `artifact_id`, `text`) and a `BoilerplateConfig`. Uses MinHash signatures and LSH indexing to cluster similar segments, then classifies each cluster based on cross-document frequency:
   - `boilerplate_generic` -- cluster appears in >= `generic_pct` (default 70%) of documents OR >= `generic_abs` (default 5) documents absolute.
   - `boilerplate_reusable` -- cluster appears in >= `reusable_pct` (default 20%) of documents but below the generic threshold.
   - `unique_claim` -- cluster appears in fewer than `reusable_pct` of documents, or in only a single document.

2. **`apply_classification_to_db(conn, results)`** -- Writes `ClassificationResult` entries to `segments.boilerplate_status` and `segments.similarity_group_id`. If a segment previously classified as `unique_claim` is reclassified to boilerplate and has accepted atoms linked via `atom_sources`, it sets `boilerplate_reclassified=1` instead of deleting atoms.

The atomizer (`pipeline/atomizer.py`) gates segment eligibility in `_fetch_segments()`:
- Only `segment_type IN ('bullet', 'paragraph')` are eligible.
- Segments with `boilerplate_status IN ('boilerplate_generic')` are excluded via the `SKIP_BOILERPLATE` tuple.

This integration test validates the cross-module boundary: boilerplate classification writes to the `segments` table, and atomization reads from it, ensuring the two modules compose correctly in a real SQLite database.

**Key files:**
- `pipeline/boilerplate.py` -- `classify_segments()`, `apply_classification_to_db()`, `SegmentInfo`, `BoilerplateConfig`, `ClassificationResult`
- `pipeline/atomizer.py` -- `atomize()`, `_fetch_segments()`, `SKIP_BOILERPLATE`
- `pipeline/segmenter.py` -- `segment_text()` produces typed segments
- `pipeline/ingest.py` -- `run_ingestion()` orchestrates extraction through storage
- `pipeline/db/migrator.py` -- applies schema migrations for test database setup
- `tests/fixtures/claude_shim.py` -- mock `claude -p` returning valid `AtomizerOutput` JSON
- `tests/fixtures/__init__.py` -- exports `CLAUDE_SHIM_PATH`
- `db/migrations/001_initial_schema.sql` -- defines `segments`, `atoms`, `atom_sources`, `failed_atomization` tables

**Test isolation:** Each test uses a temporary SQLite database (via `temp_db` fixture) and a temporary inbox directory (via `sample_artifacts_dir` fixture). The `mock_claude` fixture patches `CLAUDE_CLI_PATH` to the shim. No real LLM calls or user directories are accessed.

## Acceptance Criteria

### AC1: Boilerplate segments are classified correctly in the database

**Given** a temporary database with segments from at least 3 ingested documents, where some segments share identical or near-identical boilerplate text (e.g., "I am writing to express my interest in the position" appearing in all documents),
**When** `classify_segments()` is called with those segments and the results are applied via `apply_classification_to_db()`,
**Then** segments containing the repeated boilerplate text have `boilerplate_status='boilerplate_generic'` in the `segments` table, and their `similarity_group_id` is non-null.

### AC2: Substantive segments remain classified as unique_claim

**Given** the same database from AC1, where some segments contain unique career claims (e.g., "Increased throughput by 40% through pipeline optimization"),
**When** `classify_segments()` and `apply_classification_to_db()` have been applied,
**Then** those substantive segments retain `boilerplate_status='unique_claim'` in the `segments` table.

### AC3: Atomization skips boilerplate_generic segments

**Given** the database from AC1/AC2 with both `boilerplate_generic` and `unique_claim` segments,
**When** `atomize(conn, claude_cli=CLAUDE_SHIM_PATH)` is called,
**Then** `_fetch_segments()` returns only segments where `boilerplate_status` is NOT `'boilerplate_generic'`, and the atomizer's returned stats show `segments_processed` equals the count of eligible (non-boilerplate, atomizable type) segments only.

### AC4: Atoms are created only for substantive segments

**Given** atomization has completed on the database from AC3,
**When** the `atoms` and `atom_sources` tables are queried,
**Then** every `atom_sources.segment_id` references a segment whose `boilerplate_status` is NOT `'boilerplate_generic'`, and no atom is linked to a boilerplate segment.

### AC5: Reclassifying a segment with accepted atoms sets boilerplate_reclassified flag

**Given** a segment initially classified as `unique_claim` that has been atomized and its atom manually set to `review_status='accepted'`,
**When** the segment is reclassified to `boilerplate_generic` via `apply_classification_to_db()`,
**Then** the segment row has `boilerplate_reclassified=1` in the database, and the accepted atom still exists in the `atoms` table (it is not deleted).

## Test Definition

### Integration Tests

File: `tests/integration/test_boilerplate_integration.py`

- `test_boilerplate_segments_classified_as_generic` -- Inserts segments from 3+ mock documents into a temp database. At least one segment text is duplicated verbatim across all documents. Calls `classify_segments()` with lowered thresholds (`generic_pct=0.5`, `generic_abs=2`) to ensure classification triggers. Applies results via `apply_classification_to_db()`. Queries `segments` table and asserts duplicated segments have `boilerplate_status='boilerplate_generic'` and `similarity_group_id IS NOT NULL`. **(AC1)**

- `test_substantive_segments_remain_unique_claim` -- Using the same setup as above, inserts segments with unique text appearing in only one document (e.g., "Increased throughput by 40% through pipeline optimization"). After classification, asserts those segments retain `boilerplate_status='unique_claim'`. **(AC2)**

- `test_atomizer_skips_boilerplate_generic_segments` -- Sets up a database with segments already classified (some `boilerplate_generic`, some `unique_claim`, mixed `segment_type` values). Runs `atomize()` with the claude shim. Asserts `stats['segments_processed']` equals the count of segments with `segment_type IN ('bullet', 'paragraph') AND boilerplate_status NOT IN ('boilerplate_generic')`. Asserts `stats['atoms_created'] > 0` (shim returns valid atoms). **(AC3)**

- `test_no_atoms_linked_to_boilerplate_segments` -- After atomization from the previous test, queries `atom_sources` joined with `segments`. Asserts zero rows where `segments.boilerplate_status = 'boilerplate_generic'`. **(AC4)**

- `test_reclassification_sets_flag_preserves_atoms` -- Inserts a segment as `unique_claim`. Runs atomization to create atoms. Manually updates the atom's `review_status` to `'accepted'`. Then calls `apply_classification_to_db()` with a `ClassificationResult` reclassifying the segment to `boilerplate_generic`. Asserts `segments.boilerplate_reclassified = 1`. Asserts the atom still exists in `atoms` with `review_status='accepted'`. **(AC5)**

## Files to Create/Modify

- `tests/integration/test_boilerplate_integration.py` -- New test file with 5 integration tests validating boilerplate classification, atomization gating, and reclassification safety (create)
