---
id: "17.4"
epic: 17
title: "Module L Tests"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: small
depends_on: ["17.1", "17.2", "17.3"]
---

# Story 17.4 — Module L Tests

## User Story
As a developer, I want a comprehensive test suite covering all Module L (Quality Feedback Loop) features, so that feedback recording, low-traction detection, and cross-run diffing are verified correct before merge and remain regression-free in future phases.

## Technical Context

Stories 17.1, 17.2, and 17.3 each include their own unit test definitions as part of their specs. This story consolidates those tests into a coherent test suite, adds cross-cutting integration tests, and covers edge cases that span multiple Module L features.

The tests exercise:
- `pipeline/cli.py` — `update_status_cli` with `--feedback`/`--feedback-source` flags (Story 17.1)
- `pipeline/insights.py` — `low_traction_patterns(conn)` function (Story 17.2)
- `pipeline/diff.py` — `diff_runs(conn, baseline, current)` and `format_run_diff(diff)` functions (Story 17.3)

### Key References

- `tests/unit/test_feedback.py` — Created in Story 17.1 (feedback recording tests).
- `tests/unit/test_insights.py` — Modified in Story 17.2 (low-traction detection tests added).
- `tests/unit/test_diff_runs.py` — Created in Story 17.3 (cross-run diff tests).
- `db/migrations/006_runs_pipeline.sql` — `runs`, `run_selections`, `run_outputs` schemas.
- `db/migrations/011_expand_application_status.sql` — `application_status_history` schema.
- `db/migrations/013_cache_and_feedback.sql` — `application_feedback` schema.
- `pipeline/regression.py` — `diff_regression_reports` and `_METRIC_HIGHER_IS_BETTER` as reference patterns.

### Testing Rules (Inherited)

- No test makes real network requests.
- No test reads from or writes to the real DB at `data/pipeline.db`. Tests set `CARER_DB_PATH` to a temp path.
- Each test uses an isolated temp SQLite database with all migrations applied.
- Full suite must pass from cold clone after dependency install.

## Acceptance Criteria

### AC1: All Story 17.1 Tests Pass
- **Given** the tests defined in Story 17.1's Test Definition section
- **When** `pytest tests/unit/test_feedback.py` is run
- **Then** all tests pass with zero failures

### AC2: All Story 17.2 Tests Pass
- **Given** the tests defined in Story 17.2's Test Definition section
- **When** `pytest tests/unit/test_insights.py -k "traction"` is run
- **Then** all low-traction-related tests pass with zero failures

### AC3: All Story 17.3 Tests Pass
- **Given** the tests defined in Story 17.3's Test Definition section
- **When** `pytest tests/unit/test_diff_runs.py` is run
- **Then** all tests pass with zero failures

### AC4: Edge Case — No Feedback Exists
- **Given** an application with status transitions but no feedback recorded
- **When** the insights command includes traction analysis for that application
- **Then** the application is included in traction analysis based on its status alone (feedback is supplementary, not required)

### AC5: Edge Case — Insufficient Data for Traction
- **Given** fewer than 3 applications exist in any archetype/seniority group
- **When** `low_traction_patterns(conn)` is called
- **Then** an empty list is returned
- **And** no exceptions are raised

### AC6: Edge Case — Runs from Different Applications
- **Given** two runs belonging to different applications
- **When** `diff_runs(conn, run_a, run_b)` is called
- **Then** a `ValueError` is raised with a message identifying both application IDs

### AC7: Edge Case — Run with No Lint Report
- **Given** a successful run where `run_outputs.lint_report_json` is NULL
- **When** `diff_runs(conn, baseline, current)` is called with that run
- **Then** the diff is produced with lint score changes omitted (not an error)

### AC8: Edge Case — Application with No Analysis Record
- **Given** an application that has runs but no `application_analysis` record
- **When** `low_traction_patterns(conn)` is called
- **Then** that application is excluded from traction analysis (no archetype/seniority available)
- **And** no exception is raised

### AC9: Integration — Feedback + Traction
- **Given** 3 applications for `backend_engineer/senior`, all `rejected`, one with feedback "Need more cloud experience"
- **When** `low_traction_patterns(conn)` is called
- **Then** the pattern is detected regardless of whether feedback exists
- **And** the feedback text is not surfaced in the traction warning (it is a separate concern)

### AC10: Full Test Suite Passes
- **Given** all Module L implementation is complete (Stories 17.1, 17.2, 17.3)
- **When** `pytest tests/unit/test_feedback.py tests/unit/test_insights.py tests/unit/test_diff_runs.py` is run
- **Then** all tests pass with zero failures and no warnings

## Test Definition

### Edge Case Tests (New in This Story)
- `test_no_feedback_in_traction_analysis` — Seed applications with status transitions but no feedback records, verify traction analysis works correctly using status data alone.
- `test_empty_database_all_features` — Run `low_traction_patterns`, `diff_runs` (expect ValueError), and feedback query against an empty database, verify no crashes.
- `test_run_with_no_lint_report` — Seed a successful run with NULL `lint_report_json`, call `diff_runs`, verify partial diff produced without lint section.
- `test_application_without_analysis_excluded` — Seed applications with runs but no `application_analysis` record, verify `low_traction_patterns` skips them cleanly.
- `test_feedback_plus_traction_independence` — Seed applications with feedback records, verify `low_traction_patterns` uses status data only and does not reference feedback.
- `test_diff_runs_with_empty_selections` — Seed two runs where baseline has selections but current has none (or vice versa), verify diff shows all as added/removed.
- `test_multiple_feedback_same_transition` — Record two status updates with feedback on the same application (e.g., rejected -> updated note), verify both feedback records exist independently.

### Consolidated Test Execution
- `test_full_module_l_suite` — A marker test that runs all Module L test files together, verifying no import conflicts, fixture collisions, or cross-test state leakage.

## Files to Create/Modify
- `tests/unit/test_feedback.py` — Add edge case tests for feedback recording (modify, created in 17.1)
- `tests/unit/test_insights.py` — Add edge case tests for traction analysis (modify, low-traction tests added in 17.2)
- `tests/unit/test_diff_runs.py` — Add edge case tests for cross-run diff (modify, created in 17.3)
- `tests/unit/conftest.py` — Add shared fixtures for Module L tests if needed: `feedback_db`, `traction_db`, `diff_runs_db` with pre-seeded data (modify)
