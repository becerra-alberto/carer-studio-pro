---
id: "12.2"
epic: 12
title: "Regression Server Endpoints"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: medium
depends_on: ["11.1", "12.1"]
---

# Story 12.2 — Regression Server Endpoints

## User Story
As a future UI consumer, I want HTTP endpoints to trigger regression runs, list their results, view full reports, and diff two runs so that regression testing can be managed through the API without requiring CLI access.

## Technical Context

The FastAPI server (`server/main.py`) already exposes Phase 1-2 endpoints (`POST /capture`, `GET /status`, `POST /analyze`, `GET /analysis/{id}`, `GET /runs`, `GET /runs/{id}`, `POST /runs/{id}/abort`) plus the Phase 3 background task infrastructure from Story 12.1 (`POST /embeddings/build`, `GET /embeddings/status`, `GET /tasks/{task_id}`).

Story 12.1 established the background task pattern in `server/tasks.py`: `create_task()` inserts a pending task record, the background function updates status to `running`/`completed`/`failed`, and `GET /tasks/{task_id}` polls progress. This story reuses that same pattern for regression runs.

The regression runner (`pipeline/regression.py`, Story 11.1) provides:
- `run_regressions(fixture_names=None, live=False, db_path=None) -> dict` -- runs regression against golden fixtures, returns a structured report.
- `diff_regression_reports(baseline_id, current_id, conn) -> dict` -- compares two regression runs.

The regression data is stored in two tables created by migration `010_regression_tables.sql`:
- `regression_runs` -- one row per regression run with `regression_run_id`, `overall_status`, `report_json`, etc.
- `regression_fixture_results` -- per-fixture results joined to the parent run.

This story adds four new endpoints:

- `POST /regressions/run` -- triggers `run_regressions` as a background task. Accepts optional `{fixture, live}` params. Returns `{task_id, status: "pending"}`.
- `GET /regressions/runs` -- lists regression runs from `regression_runs` table ordered by `started_at` descending.
- `GET /regressions/runs/{regression_run_id}` -- returns the full regression report for a specific run.
- `GET /regressions/diff?baseline={id}&current={id}` -- returns a structured diff between two regression runs.

### Key References

- `server/main.py` -- existing endpoints, `_get_db_connection()`, `lifespan` context manager.
- `server/models.py` -- existing Pydantic models.
- `server/tasks.py` -- `create_task()`, `update_task_status()`, `get_task()` (Story 12.1).
- `pipeline/regression.py` -- `run_regressions()`, `diff_regression_reports()` (Story 11.1).
- `db/migrations/010_regression_tables.sql` -- `regression_runs` and `regression_fixture_results` tables.
- `db/migrations/009_background_tasks.sql` -- `background_tasks` table.

## Acceptance Criteria

### AC1: Pre-flight -- Regression Tables Exist
- **Given** the server has started and migrations have been applied
- **When** I query `sqlite_master` for tables `regression_runs` and `regression_fixture_results`
- **Then** both tables exist with the expected columns per `010_regression_tables.sql`

### AC2: POST /regressions/run Returns Task ID
- **Given** the server is running and golden fixtures exist in `tests/golden/`
- **When** I send `POST /regressions/run` with body `{}` (mock mode, all fixtures)
- **Then** I receive HTTP 202 with `{"task_id": "<uuid>", "status": "pending"}`
- **And** a `background_tasks` row exists with `task_type="run_regressions"` and `status="pending"`

### AC3: POST /regressions/run Accepts Optional Parameters
- **Given** the server is running
- **When** I send `POST /regressions/run` with body `{"fixture": "senior_data_engineer", "live": false}`
- **Then** I receive HTTP 202 with a `task_id`
- **And** the `background_tasks` row has `params_json` containing the fixture and live values

### AC4: GET /regressions/runs Lists Runs
- **Given** the DB contains 3 regression runs with different statuses and timestamps
- **When** I send `GET /regressions/runs`
- **Then** I receive HTTP 200 with a list of runs ordered by `started_at` descending
- **And** each run includes `regression_run_id`, `started_at`, `ended_at`, `overall_status`, `mode`, and `fixture_names`

### AC5: GET /regressions/runs/{id} Returns Full Report
- **Given** a regression run with `regression_run_id="abc"` exists with completed fixture results
- **When** I send `GET /regressions/runs/abc`
- **Then** I receive HTTP 200 with the full report including per-fixture analysis_status, selection_status, lint_status, overall_status, and score details

### AC6: GET /regressions/runs/{id} Returns 404 for Missing Run
- **Given** no regression run with `regression_run_id="nonexistent"` exists
- **When** I send `GET /regressions/runs/nonexistent`
- **Then** I receive HTTP 404 with `{"detail": "Regression run not found"}`

### AC7: GET /regressions/diff Returns Structured Diff
- **Given** two completed regression runs with IDs `run-a` and `run-b`
- **When** I send `GET /regressions/diff?baseline=run-a&current=run-b`
- **Then** I receive HTTP 200 with a structured diff including: changed prompts, per-fixture selection changes, metric changes with direction (improved/regressed/unchanged), and a net summary

### AC8: GET /regressions/diff Returns 404 for Missing Baseline or Current
- **Given** `run-a` exists but `run-b` does not
- **When** I send `GET /regressions/diff?baseline=run-a&current=run-b`
- **Then** I receive HTTP 404 with a detail message identifying the missing run

### AC9: All Responses Validated via Pydantic
- **Given** any of the new regression endpoints is called
- **When** the response is returned
- **Then** the response body conforms to its declared Pydantic `response_model`

## Test Definition

### Unit Tests
- `test_regression_run_trigger` -- Use FastAPI `TestClient`, send `POST /regressions/run` with `{}`, assert 202 response with `task_id` and `status="pending"`. Verify `background_tasks` row has `task_type="run_regressions"`.
- `test_regression_run_with_params` -- Send `POST /regressions/run` with `{"fixture": "senior_data_engineer", "live": false}`, assert 202 and `params_json` stored correctly.
- `test_list_runs` -- Seed `regression_runs` with 3 rows, send `GET /regressions/runs`, assert list length and ordering by `started_at` descending.
- `test_get_report` -- Seed a `regression_runs` row and 2 `regression_fixture_results` rows, send `GET /regressions/runs/{id}`, assert full report structure matches seeded data.
- `test_get_report_404` -- Send `GET /regressions/runs/nonexistent`, assert 404.
- `test_get_diff` -- Seed two complete regression runs with different results, send `GET /regressions/diff?baseline={id1}&current={id2}`, assert diff structure with correct direction indicators.
- `test_get_diff_404_missing` -- Send `GET /regressions/diff?baseline=exists&current=missing`, assert 404.

## Files to Create/Modify
- `server/main.py` -- Add `POST /regressions/run`, `GET /regressions/runs`, `GET /regressions/runs/{id}`, `GET /regressions/diff` endpoints (modify)
- `server/models.py` -- Add `RegressionRunRequest`, `RegressionRunResponse`, `RegressionRunListResponse`, `RegressionRunSummary`, `RegressionReportResponse`, `RegressionFixtureResult`, `RegressionDiffResponse`, `RegressionDiffFixture` Pydantic models (modify)
- `tests/unit/test_server.py` -- Add unit tests for all regression endpoints (modify)
