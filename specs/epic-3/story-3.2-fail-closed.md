---
id: "3.2"
epic: 3
title: "Integration test: fail-closed behavior — invalid LLM output quarantined, no partial atoms"
status: pending
source_prd: "tasks/prd-pipeline-testing-ingestion.md"
priority: critical
estimation: medium
depends_on: ["1.1", "3.1"]
batch: 2
---

# Story 3.2 — Integration test: fail-closed behavior — invalid LLM output quarantined, no partial atoms

## User Story
As a developer, I want an integration test that proves the fail-closed rule works end-to-end across the full pipeline — so that when the LLM returns invalid JSON, empty required fields, or semantically invalid output, the pipeline quarantines the failure in `failed_atomization`, never writes partial atoms, continues processing remaining segments, and logs actionable failure details.

## Technical Context
This story validates the fail-closed guarantee (FR-19, FR-20, G-6/SM-4) at the integration level, exercising the real pipeline code path from pre-seeded database state through atomization and failure handling. Unlike the unit tests in Story 5.3, these tests run the full `atomize()` function against a migrated temp database with realistic multi-segment data, verifying that the atomizer, LLM invocation layer, Pydantic validation, and SQLite transaction handling all compose correctly under failure conditions.

The test file exercises three distinct failure modes via the `claude_shim.py` fixture:

- **Invalid JSON** (`__TEST_INVALID__` trigger): The shim returns malformed JSON that cannot be parsed. The `invoke()` function raises `LLMParseError`, which the atomizer catches, quarantines, and continues.
- **Empty required fields** (`__TEST_EMPTY_FIELDS__` trigger): The shim returns structurally valid JSON with empty strings for `text_canonical`, `quote`, and other required fields. Pydantic validation raises `ValidationError`, which the atomizer catches, quarantines, and continues.
- **Mixed valid and invalid segments**: Multiple segments are seeded where some trigger failures and others succeed. The test verifies that valid segments produce atoms while failed segments are quarantined, proving the atomizer does not halt the pipeline on individual failures.

Key integration boundaries tested:
- `atomize()` -> `invoke()` -> `claude_shim.py` (LLM invocation with shim)
- `atomize()` -> `AtomizerOutput.model_validate()` (Pydantic schema validation)
- `atomize()` -> `_store_failure()` -> SQLite `failed_atomization` table (quarantine writes)
- `atomize()` -> `_store_atom()` -> SQLite `atoms` + `atom_sources` tables (valid atom writes)
- Transaction isolation: a failed segment's transaction does not corrupt valid segment data

Test fixtures required:
- `temp_db`: Isolated SQLite database with migrations applied (from Story 1.1 / conftest.py)
- `mock_claude`: Patches `CLAUDE_CLI_PATH` to point to `tests/fixtures/claude_shim.py`
- Seed data: Pre-inserted artifact and segment rows with controlled `segment_text` values that trigger specific shim response modes

## Acceptance Criteria

### AC1: Invalid JSON Is Quarantined with Raw Output and Error Details
- **Given** a migrated temp database with an artifact and a segment whose `segment_text` contains `__TEST_INVALID__`
- **When** `atomize(conn)` is called with the mock claude shim
- **Then** zero rows exist in `atoms` and `atom_sources` for that segment; one row exists in `failed_atomization` with `segment_id` matching the input segment, `raw_output` containing the malformed JSON string, `schema_error` containing a parse error description, and `prompt_file` and `prompt_version` populated

### AC2: Empty Required Fields Are Quarantined as Validation Failures
- **Given** a migrated temp database with an artifact and a segment whose `segment_text` contains `__TEST_EMPTY_FIELDS__`
- **When** `atomize(conn)` is called with the mock claude shim
- **Then** zero rows exist in `atoms` and `atom_sources` for that segment; one row exists in `failed_atomization` with `segment_id` matching the input segment, `raw_output` containing the structurally valid JSON, and `schema_error` mentioning the empty field validation failure

### AC3: No Partial Atoms Written for Any Failure Mode
- **Given** a migrated temp database with segments triggering both `__TEST_INVALID__` and `__TEST_EMPTY_FIELDS__` failure modes
- **When** `atomize(conn)` completes
- **Then** the total row count in `atoms` is zero for the failed segments, the total row count in `atom_sources` is zero for the failed segments, and no orphaned or partially written records exist in any table

### AC4: Pipeline Continues After Failures and Processes Valid Segments
- **Given** a migrated temp database with three segments: one triggering `__TEST_INVALID__`, one triggering `__TEST_EMPTY_FIELDS__`, and one with normal text (triggering the valid shim response)
- **When** `atomize(conn)` completes
- **Then** the valid segment produces atoms in the `atoms` table and corresponding rows in `atom_sources`; the two failed segments each have a row in `failed_atomization`; the returned stats dict shows `atoms_created >= 1`, `failures == 2`, and `segments_processed == 3`

### AC5: Failure Details Are Logged with Actionable Context
- **Given** a segment that triggers any failure mode
- **When** `atomize(conn)` processes it
- **Then** the `failed_atomization` row includes non-null values for `segment_id`, `artifact_id`, `prompt_file`, `prompt_version`, `raw_output`, `schema_error`, and `failed_at`; the `failed_at` timestamp is a valid ISO 8601 string

## Test Definition

### Integration Tests
- `test_invalid_json_quarantined_in_failed_atomization`: Seed one segment with `__TEST_INVALID__` text. Run `atomize()`. Assert `failed_atomization` has one row with the segment's ID, non-empty `raw_output`, and non-empty `schema_error`. Assert `atoms` and `atom_sources` have zero rows.
- `test_empty_fields_quarantined_in_failed_atomization`: Seed one segment with `__TEST_EMPTY_FIELDS__` text. Run `atomize()`. Assert `failed_atomization` has one row referencing the segment. Assert `atoms` and `atom_sources` have zero rows. Assert `schema_error` contains a validation error string (e.g., references empty field).
- `test_no_partial_atoms_on_failure`: Seed two failing segments (one invalid JSON, one empty fields). Run `atomize()`. Assert `atoms` count is 0. Assert `atom_sources` count is 0. Assert `failed_atomization` count is 2.
- `test_pipeline_continues_after_invalid_json`: Seed two segments: first with `__TEST_INVALID__` text, second with normal text. Run `atomize()`. Assert `atoms` has rows from the second segment only. Assert `failed_atomization` has one row from the first segment. Assert returned stats: `failures == 1`, `atoms_created >= 1`.
- `test_pipeline_continues_after_empty_fields`: Seed two segments: first with `__TEST_EMPTY_FIELDS__` text, second with normal text. Run `atomize()`. Assert `atoms` has rows from the second segment. Assert `failed_atomization` has one row from the first.
- `test_mixed_valid_and_invalid_segments`: Seed three segments: `__TEST_INVALID__`, `__TEST_EMPTY_FIELDS__`, and normal text. Run `atomize()`. Assert stats: `segments_processed == 3`, `failures == 2`, `atoms_created >= 1`. Assert `failed_atomization` count is 2. Assert `atoms` count matches `atoms_created`.
- `test_failed_atomization_row_has_complete_metadata`: Seed one failing segment. Run `atomize()`. Query `failed_atomization`. Assert all columns are non-null: `segment_id`, `artifact_id`, `prompt_file`, `prompt_version`, `raw_output`, `schema_error`, `failed_at`. Assert `failed_at` is a valid ISO 8601 timestamp.
- `test_failed_atomization_prompt_metadata_matches_atomizer`: Seed one failing segment. Run `atomize()`. Query `failed_atomization`. Assert `prompt_file` contains the atomizer prompt path and `prompt_version` is a non-empty hash string.

## Files to Create/Modify
- `tests/integration/test_fail_closed.py` — Integration tests for fail-closed behavior: invalid JSON quarantine, empty fields quarantine, no partial atoms, pipeline continuation after failures, failure metadata completeness (create)
