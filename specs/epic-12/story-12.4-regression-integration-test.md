---
id: "12.4"
epic: 12
title: "Regression Integration Test (CI-Ready)"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: medium
depends_on: ["11.1", "10.1", "9.3"]
---

# Story 12.4 — Regression Integration Test (CI-Ready)

## User Story
As a developer modifying prompts, templates, or ranking logic, I want a CI-integrated regression test that runs the full regression harness in mock mode against all golden fixtures so that I am immediately alerted when a change degrades output quality.

## Technical Context

The project has two existing integration tests in `tests/integration/`:
- `test_golden_run.py` -- Phase 2 golden run integration test that exercises the full pipeline (analyze, retrieve, compose, lint) against a single golden fixture.
- `test_smoke.py` -- Cross-module smoke test.

Both use isolated temp SQLite databases and deterministic shims (no real LLM calls). Tests are discovered by pytest from the project root.

This story adds `test_regression_harness_full` as a new integration test that exercises the Phase 3 regression harness (`pipeline/regression.py`, Story 11.1) in mock mode against all 3 golden fixtures:
- `tests/golden/senior_data_engineer/`
- `tests/golden/engineering_manager/`
- `tests/golden/staff_consultant/`

Each golden fixture directory contains: `jd.txt`, `atoms.json`, `expected_analysis.json`, `expected_selection.json`, `thresholds.json`, and `metadata.json`.

The regression runner in mock mode (`run_regressions(fixture_names=None, live=False, db_path=temp_db)`):
1. Loads each fixture's JD and atom set into an isolated temp SQLite database (never touches the real DB).
2. Uses `expected_analysis.json` as the LLM response (no real `claude -p` calls).
3. Runs retrieval, reranking, composition, and linting.
4. Compares results against expected outputs and thresholds.
5. Produces per-fixture status: pass, warn, or fail.
6. Produces an overall status: pass only if all fixtures pass.

The `run_regressions` function passes `--skip-hitl` to all pipeline invocations to avoid hanging.

### Key References

- `pipeline/regression.py` -- `run_regressions(fixture_names=None, live=False, db_path=None)` (Story 11.1).
- `tests/golden/` -- golden fixture subdirectories with expected outputs (Story 10.1).
- `tests/integration/test_golden_run.py` -- existing integration test pattern: temp DB, migrations, shim, no real LLM calls.
- `tests/integration/test_smoke.py` -- smoke test pattern.
- PRD FR-19 -- "This test must pass before Phase 3 is considered complete."

## Acceptance Criteria

### AC1: Pre-flight -- Golden Fixtures Exist
- **Given** the test starts
- **When** it scans `tests/golden/` for fixture subdirectories
- **Then** at least 3 fixture directories exist, each containing `jd.txt`, `atoms.json`, `expected_analysis.json`, `expected_selection.json`, `thresholds.json`, and `metadata.json`

### AC2: All Fixtures Pass in Mock Mode
- **Given** the regression harness is run in mock mode (no real LLM calls)
- **When** `run_regressions` executes against all 3 golden fixtures
- **Then** every fixture produces `overall_status = "pass"`
- **And** the overall run status is `"pass"`

### AC3: Per-Fixture Validation
- **Given** the regression run completes
- **When** I inspect the per-fixture results
- **Then** each fixture has `analysis_status = "pass"` (mock analysis matches expected), `selection_status = "pass"` (atom selection matches expected order), and `lint_status = "pass"` (all thresholds met)

### AC4: No Real LLM Calls
- **Given** the test runs in mock mode
- **When** the full regression harness executes
- **Then** zero `claude -p` subprocess calls are made (the regression runner uses `expected_analysis.json` as the mock LLM response, and composition uses fixture mock outputs)

### AC5: Completes in Under 60 Seconds
- **Given** the test starts
- **When** all 3 fixtures are processed
- **Then** the total wall-clock time is under 60 seconds

### AC6: Pytest Discovers the Test
- **Given** a developer runs `pytest` from the project root
- **When** pytest collects tests
- **Then** `tests/integration/test_regression.py::test_regression_harness_full` is discovered and collected

### AC7: Isolated from Real Database
- **Given** the test creates its own temp SQLite database
- **When** the regression harness runs
- **Then** no reads from or writes to `data/pipeline.db` occur
- **And** `CARER_DB_PATH` is set to the temp path for the duration of the test

## Test Definition

### Integration Tests
- `test_regression_harness_full` -- The test IS the deliverable. Steps:
  1. Create a temp directory and temp DB path.
  2. Apply all migrations (001-010) to the temp DB.
  3. Set `CARER_DB_PATH` to the temp DB path.
  4. Set `CLAUDE_CLI_PATH` to the golden shim (reuse from `tests/integration/test_golden_run.py` or `tests/fixtures/golden_shim.py`).
  5. Call `run_regressions(fixture_names=None, live=False, db_path=temp_db)` -- mock mode, all fixtures.
  6. Assert the returned report has `overall_status == "pass"`.
  7. Assert every fixture in the report has `overall_status == "pass"`.
  8. Assert the total fixture count is >= 3.
  9. Assert wall-clock time < 60 seconds.
  10. Clean up temp DB.

## Files to Create/Modify
- `tests/integration/test_regression.py` -- `test_regression_harness_full` integration test (create)
