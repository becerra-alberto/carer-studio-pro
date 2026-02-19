---
id: "5.3"
epic: 5
title: "Unit Tests for Schema Validation, Atomizer Fail-Closed, and Deduplication"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["3.5", "3.6", "4.1", "4.2"]
---

# Story 5.3 — Unit Tests for Schema Validation, Atomizer Fail-Closed, and Deduplication

## User Story
As a developer, I want unit tests that verify the atomizer correctly validates LLM output, writes valid atoms with provenance, rejects invalid output without writing bad data, and that deduplication correctly handles exact and near-duplicate atoms — so that the fail-closed guarantee and data integrity invariants are provably maintained.

## Technical Context
These tests validate the atomizer (Story 3.5) and deduplication logic (Story 3.6). The atomizer invokes `claude -p` (mocked via the shim from Story 4.1), parses the JSON response against the atom schema, and either writes valid atoms to the DB or logs failures and continues. The deduplication pass runs after atomization to merge exact duplicates (by `text_canonical` hash) and flag near-duplicates (by simhash similarity) for manual review.

Test strategy:
- The `mock_claude` fixture from `conftest.py` ensures all `claude -p` calls go to the shim. The shim supports multiple response modes: valid atoms, malformed JSON, and empty-field JSON.
- Valid response tests verify atoms are written to `atoms` and `atom_sources` tables with correct `evidence_refs` linking back to source segments.
- Invalid response tests verify that no data is written to any table and the failure is logged to the `failed_atomization` queue.
- Deduplication tests insert controlled atom data and verify merge/flag behavior.
- All tests use the `temp_db` fixture for an isolated database per test.

## Acceptance Criteria

### AC1: Valid LLM Output Produces Correct Atom with Evidence Refs
- **Given** the claude shim returns valid atom JSON for a known segment
- **When** the atomizer processes the segment
- **Then** one row is inserted into `atoms` with correct `atom_type`, `text_canonical`, `review_status="pending"`, and `evidence_refs` containing the source `artifact_id`, `segment_id`, `start_offset`, `end_offset`, and `quote`; a corresponding row exists in `atom_sources`

### AC2: Malformed JSON Triggers Fail-Closed — No DB Write
- **Given** the claude shim returns invalid JSON (triggered by `__TEST_INVALID__`)
- **When** the atomizer processes the segment
- **Then** zero rows are inserted into `atoms` or `atom_sources`, the failure is recorded in the `failed_atomization` queue with the raw output and error details, and processing continues to the next segment

### AC3: Empty Required Fields Trigger Validation Failure
- **Given** the claude shim returns structurally valid JSON with empty strings for required fields (triggered by `__TEST_EMPTY_FIELDS__`)
- **When** the atomizer validates the response
- **Then** validation fails (empty strings treated as missing), no DB write occurs, and the failure is logged with a schema error mentioning the empty field

### AC4: Exact Duplicate Atoms Are Merged
- **Given** two segments that produce atoms with identical `text_canonical` values
- **When** the deduplication pass runs
- **Then** only one atom remains in the `atoms` table, its `evidence_refs` contains entries from both source segments, and the `atom_sources` table has rows for both original segments pointing to the surviving atom

### AC5: Near-Duplicate Atoms Are Flagged for Review
- **Given** two atoms with similar but not identical `text_canonical` (simhash Hamming distance <= 3)
- **When** the deduplication pass runs
- **Then** both atoms remain in the `atoms` table, both are flagged with `review_status="pending"` and a near-duplicate marker, and neither is automatically merged or deleted

## Test Definition

### Unit Tests
- `test_atomizer_valid_response_writes_atom`: Process segment with valid shim response, query `atoms` table, assert one row with expected `atom_type` and `text_canonical`.
- `test_atomizer_valid_response_writes_evidence_refs`: Assert `evidence_refs` JSON contains `artifact_id`, `segment_id`, `start_offset`, `end_offset`, and non-empty `quote`.
- `test_atomizer_valid_response_writes_atom_sources`: Query `atom_sources` table, assert one row linking the atom to its source segment with correct offsets and quote.
- `test_atomizer_valid_response_sets_pending_review`: Assert new atom has `review_status="pending"`.
- `test_atomizer_zero_atoms_response_is_valid`: Shim returns `{"atoms": []}`, assert no atom row written and no error logged (zero atoms is a valid response).
- `test_atomizer_malformed_json_no_db_write`: Trigger `__TEST_INVALID__`, assert `atoms` table has zero rows.
- `test_atomizer_malformed_json_logs_failure`: Assert `failed_atomization` queue contains an entry with the raw LLM output.
- `test_atomizer_empty_fields_no_db_write`: Trigger `__TEST_EMPTY_FIELDS__`, assert `atoms` table has zero rows.
- `test_atomizer_empty_fields_logs_schema_error`: Assert failure log mentions the specific empty required field.
- `test_atomizer_continues_after_failure`: Process two segments: first triggers `__TEST_INVALID__`, second is valid. Assert one atom exists (from the second segment) and one failure is logged (from the first).
- `test_dedup_exact_merges_to_one_atom`: Insert two atoms with identical `text_canonical`, run dedup, assert `atoms` table count is 1.
- `test_dedup_exact_merges_evidence_refs`: After merge, surviving atom's `evidence_refs` contains entries from both original sources.
- `test_dedup_exact_updates_atom_sources`: After merge, `atom_sources` rows for both segments point to the surviving `atom_id`.
- `test_dedup_near_duplicate_flags_both`: Insert two atoms with simhash distance <= 3, run dedup, assert both remain with near-duplicate flag.
- `test_dedup_dissimilar_atoms_unchanged`: Insert two atoms with very different `text_canonical`, run dedup, assert both remain unchanged with no flags.
- `test_dedup_idempotent`: Run dedup twice on the same data, assert same result both times.

### Integration/E2E Tests (if applicable)
- Not applicable — atomizer and dedup logic are fully tested at the unit level with mocked LLM responses.

## Files to Create/Modify
- `tests/unit/test_atomizer.py` — Unit tests for atomizer: valid writes, fail-closed on malformed/empty JSON, continuation after failure, evidence_refs correctness (create)
- `tests/unit/test_dedup.py` — Unit tests for deduplication: exact merge, near-duplicate flagging, evidence_refs consolidation, idempotency (create)
