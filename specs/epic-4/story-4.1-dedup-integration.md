---
id: "4.1"
epic: 4
title: "Integration test: exact and near-duplicate detection across multiple ingested documents"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: high
estimation: medium
depends_on: ["3.1"]
batch: 3
---

# Story 4.1 — Integration test: exact and near-duplicate detection across multiple ingested documents

## User Story

As a developer validating the ingestion pipeline end-to-end,
I want integration tests that verify deduplication at both the artifact level (same file ingested twice) and the atom level (overlapping content across different documents),
so that I can confirm the pipeline correctly prevents duplicate artifacts from being stored and flags duplicate or near-duplicate atoms for review.

## Technical Context

Deduplication in Carer-Studio-Pro operates at two distinct layers:

**Artifact-level dedup** is handled by `pipeline/ingest.py`. When `run_ingestion()` processes a file, it computes a SHA-256 hash via `compute_sha256()` and checks the `artifacts.file_hash` column via `_hash_exists()`. If a matching hash is found, the file is skipped entirely -- no new artifact or segment rows are created.

**Atom-level dedup** is handled by `pipeline/dedup.py`. After atomization, `run_dedup()` processes all atoms with `review_status='pending'` in two phases:

1. **Exact dedup** -- SHA-256 hash of `text_canonical`. Atoms sharing the same hash are grouped. The earliest-created atom (by `created_at`) survives; later duplicates are marked `review_status='duplicate'` and their `evidence_refs` are merged into the survivor via `_merge_evidence_refs()`, which deduplicates by `(artifact_id, segment_id)`.

2. **Near-dedup** -- 64-bit SimHash on `text_canonical` using word unigrams (`_tokenize()` + `simhash()`). Pairs with `hamming_distance() <= simhash_threshold` (default 3) and `> 0` are flagged with `review_status='near_duplicate'` and `suggested_merge_target` set to the paired atom. Atoms already marked as exact duplicates are excluded from near-dedup processing.

The integration tests in this story exercise both layers together using fixture documents, the `claude_shim.py` test shim (for atomization), and isolated temporary SQLite databases. No real `claude -p` calls or network requests are made.

**Key files:**
- `pipeline/ingest.py` -- `run_ingestion()`, `compute_sha256()`, `_hash_exists()`, `_store_artifact_and_segments()`
- `pipeline/dedup.py` -- `run_dedup()`, `simhash()`, `hamming_distance()`, `_merge_evidence_refs()`
- `pipeline/atomizer.py` -- `atomize()` (invoked between ingestion and dedup)
- `pipeline/models/atom.py` -- `AtomizerOutput`, `AtomCandidate`, `EvidenceRef`
- `tests/fixtures/claude_shim.py` -- test shim for `claude -p` (returns valid `AtomizerOutput` JSON)
- `db/migrations/001_initial_schema.sql` -- schema for `artifacts`, `segments`, `atoms`, `atom_sources`

**PRD references:** FR-21, FR-22, FR-23, G-8, SM-5

## Acceptance Criteria

### AC1: Artifact-level exact duplicate is skipped on re-ingestion

**Given** a temporary inbox directory containing a single fixture PDF (e.g., `resume.pdf`) and a fresh temporary SQLite database with migrations applied,
**When** `run_ingestion()` is called twice on the same inbox directory without modifying the file between runs,
**Then** the first call creates exactly 1 artifact row and 1+ segment rows, the second call creates 0 new artifact rows and 0 new segment rows, and the total count of rows in `artifacts` remains 1.

### AC2: Exact-duplicate atoms are merged across different documents

**Given** two distinct fixture documents (e.g., `resume.pdf` and `resume_v2.txt`) that contain overlapping text segments producing atoms with identical `text_canonical` values (via the shim),
**When** both documents are ingested, atomized (using `claude_shim.py`), and `run_dedup()` is called,
**Then** the earliest-created atom retains `review_status='pending'`, the later duplicate is marked `review_status='duplicate'`, the survivor's `evidence_refs` JSON contains references from both source documents (deduplicated by `(artifact_id, segment_id)`), and no atoms are deleted from the database.

### AC3: Near-duplicate atoms are flagged with suggested merge targets

**Given** two fixture documents producing atoms with `text_canonical` values that differ by only 1-2 words (SimHash Hamming distance <= 3 and > 0),
**When** both documents are ingested, atomized, and `run_dedup()` is called,
**Then** both atoms are marked `review_status='near_duplicate'`, each atom's `suggested_merge_target` field points to the other atom's `atom_id`, and neither atom is deleted or auto-merged.

### AC4: Exact duplicates are excluded from near-duplicate processing

**Given** three atoms where atoms A and B have identical `text_canonical` (exact duplicates) and atom B's text is also similar to atom C (within SimHash threshold),
**When** `run_dedup()` is called,
**Then** atom B is marked `review_status='duplicate'` (exact dedup), and atom B is NOT also flagged as `near_duplicate` of atom C. Only atoms still with `review_status='pending'` after exact dedup enter the near-dedup phase (per FR-23).

### AC5: Dedup status fields are persisted correctly in the database

**Given** a completed dedup pass that has produced both exact and near-duplicate matches,
**When** the `atoms` table is queried directly via SQL,
**Then** each duplicate atom has `review_status='duplicate'` and a non-null `updated_at` timestamp, each near-duplicate atom has `review_status='near_duplicate'`, a non-null `suggested_merge_target` containing a valid `atom_id` that exists in the table, and a non-null `updated_at` timestamp, and unaffected atoms retain `review_status='pending'` with no `suggested_merge_target`.

## Test Definition

### Integration Tests

File: `tests/integration/test_dedup_integration.py`

- `test_artifact_level_exact_duplicate_skipped` -- Creates a fixture PDF in a temp inbox, calls `run_ingestion()` twice, asserts artifact count remains 1 and segment count does not increase on the second run. Verifies the summary string from the second call indicates 0 new files processed and 1 skipped. **(AC1)**

- `test_exact_duplicate_atoms_merged_across_documents` -- Ingests two fixture documents whose shim-produced atoms share identical `text_canonical`. Runs `atomize()` for each, then `run_dedup()`. Asserts the survivor atom has `review_status='pending'`, the duplicate has `review_status='duplicate'`, and the survivor's `evidence_refs` contains refs from both artifacts. Verifies total atom count is unchanged (no deletions). **(AC2)**

- `test_near_duplicate_atoms_flagged_with_merge_targets` -- Ingests two fixture documents whose shim-produced atoms have `text_canonical` values differing by 1-2 words (pre-verified to have SimHash Hamming distance <= 3). Runs `atomize()` then `run_dedup()`. Asserts both atoms have `review_status='near_duplicate'` and each has `suggested_merge_target` pointing to the other. **(AC3)**

- `test_exact_duplicates_excluded_from_near_dedup` -- Directly inserts 3 atoms into the database: A and B with identical `text_canonical`, B and C with similar (but not identical) `text_canonical` within SimHash threshold. Runs `run_dedup()`. Asserts B is `review_status='duplicate'` (not `near_duplicate`), and only A and C are considered for near-dedup. **(AC4)**

- `test_dedup_status_fields_persisted_correctly` -- After a full ingestion + atomization + dedup cycle with multiple documents, queries the `atoms` table and asserts: duplicates have correct `review_status` and `updated_at`, near-duplicates have valid `suggested_merge_target` referencing existing `atom_id` values, and unaffected atoms remain `pending` with null `suggested_merge_target`. **(AC5)**

## Prerequisites (from premortem analysis)

### P1: Near-dedup tests require direct SQL INSERT, not the shim
The claude shim always returns the same hardcoded `text_canonical` values regardless of input. This makes exact-dedup trivially testable (all atoms have identical text), but makes near-dedup testing impossible via the shim (all atoms would be exact duplicates, Hamming distance = 0). Tests for AC3 (near-duplicate flagging) and AC4 (exact duplicates excluded from near-dedup) must directly INSERT atoms with controlled `text_canonical` values that differ by 1-2 words, bypassing the shim entirely. Only AC1 (artifact-level dedup) and AC2 (exact atom dedup) can use the full pipeline with the shim.

### P2: Depends on shim fix from story 3.1
Story 3.1 P2 updates the shim to echo back real IDs. Tests in this story that run atomization via the shim depend on that fix being applied.

## Files to Create/Modify

- `tests/integration/test_dedup_integration.py` -- New integration test file with 5 tests covering artifact-level and atom-level deduplication across multiple ingested documents (create)
