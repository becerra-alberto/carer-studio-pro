---
id: "12.3"
epic: 12
title: "E2E Tests for Phase 3 Server Endpoints"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: medium
estimation: medium
depends_on: ["12.1", "12.2"]
---

# Story 12.3 — E2E Tests for Phase 3 Server Endpoints

## User Story
As a developer, I want end-to-end tests that exercise the Phase 3 server endpoints against a real running server subprocess so that I can verify the full HTTP stack works correctly including background task lifecycle, without mocking the FastAPI application.

## Technical Context

Phase 2 established the e2e test pattern in `tests/e2e/test_phase2_endpoints.py`:

1. A `session`-scoped pytest fixture (`server_state`) starts the FastAPI server as a subprocess using `uvicorn`.
2. The server runs against an isolated temp SQLite DB with all migrations applied.
3. `CLAUDE_CLI_PATH` is set to a deterministic shim script so no real `claude -p` calls are made.
4. Tests use `httpx` as the HTTP client (not Playwright, since these are pure API tests).
5. Each test seeds data directly into the temp DB using sqlite3, then sends HTTP requests and validates responses.
6. The server process is terminated after all tests complete.

Key patterns from the existing e2e test file:
- `_wait_for_health(url)` polls `GET /status` until the server is ready.
- `_insert_application()`, `_insert_run()`, etc. seed fixture data directly into the DB.
- Each test uses `uuid.uuid4()` for unique IDs to avoid collisions in the shared DB.
- Pydantic model validation is applied to response bodies.
- The server runs on `TEST_PORT = 18100` to avoid conflicts with the default (8099) and Playwright TS tests (18099).

This story adds a new e2e test file `tests/e2e/test_phase3_endpoints.py` that covers all Phase 3 server endpoints:
- `POST /embeddings/build` -- trigger and poll to completion
- `GET /embeddings/status` -- verify counts after seeding
- `GET /tasks/{task_id}` -- poll background task status
- `POST /regressions/run` -- trigger and poll to completion
- `GET /regressions/runs` -- list regression runs
- `GET /regressions/runs/{id}` -- retrieve full report
- `GET /regressions/diff?baseline={id}&current={id}` -- compare runs

Since background tasks are asynchronous, tests must poll `GET /tasks/{task_id}` until the task completes (or times out) before asserting on the final state. No real LLM calls or real embedding model calls -- `CLAUDE_CLI_PATH` points to a shim, and if needed, the embedding model can be patched to a lightweight mock.

### Key References

- `tests/e2e/test_phase2_endpoints.py` -- established e2e pattern: server subprocess, httpx, direct DB seeding, session-scoped fixture.
- `server/main.py` -- all endpoints including Phase 3 additions from Stories 12.1 and 12.2.
- `server/models.py` -- Pydantic response models for schema validation.
- `db/migrations/` -- migration files 001 through 010.
- `tests/golden/` -- golden fixture directories used by regression runner.

## Acceptance Criteria

### AC1: Pre-flight -- Server Starts with Phase 3 Migrations
- **Given** the test infrastructure applies all migrations (001-010) to a temp DB
- **When** the server subprocess starts
- **Then** `GET /status` returns `200` and `db_connected=true`

### AC2: POST /embeddings/build Triggers and Completes
- **Given** the server is running with accepted atoms seeded in the DB
- **When** I send `POST /embeddings/build`
- **Then** I receive HTTP 202 with a `task_id`
- **And** polling `GET /tasks/{task_id}` eventually returns `status="completed"`
- **And** the `result_json` contains the build summary with correct counts

### AC3: GET /embeddings/status Returns Correct Counts
- **Given** the DB has accepted atoms with a mix of current, stale, and missing embeddings
- **When** I send `GET /embeddings/status`
- **Then** I receive HTTP 200 with correct `total_atoms`, `current`, `stale`, `missing` counts

### AC4: POST /regressions/run Triggers and Completes
- **Given** the server is running with golden fixtures available and the shim configured
- **When** I send `POST /regressions/run` with `{"live": false}`
- **Then** I receive HTTP 202 with a `task_id`
- **And** polling `GET /tasks/{task_id}` eventually returns `status="completed"`

### AC5: GET /regressions/runs Lists Completed Runs
- **Given** at least one regression run has completed (from AC4 or seeded directly)
- **When** I send `GET /regressions/runs`
- **Then** I receive HTTP 200 with a non-empty list of regression runs

### AC6: GET /regressions/runs/{id} Returns Report
- **Given** a completed regression run exists (seeded directly into `regression_runs` and `regression_fixture_results`)
- **When** I send `GET /regressions/runs/{regression_run_id}`
- **Then** I receive HTTP 200 with the full report including per-fixture results

### AC7: GET /regressions/diff Returns Structured Diff
- **Given** two completed regression runs exist in the DB
- **When** I send `GET /regressions/diff?baseline={id1}&current={id2}`
- **Then** I receive HTTP 200 with a structured diff

### AC8: Error Cases Return 4xx
- **Given** the server is running
- **When** I send `GET /tasks/nonexistent-uuid` or `GET /regressions/runs/nonexistent`
- **Then** I receive HTTP 404

### AC9: No Real LLM or Embedding Model Calls
- **Given** all tests run with `CLAUDE_CLI_PATH` pointing to the deterministic shim
- **When** the full test suite executes
- **Then** no real `claude -p` subprocess calls are made and no calls to the sentence-transformers model are made (embedding operations are either mocked or use precomputed fixture data)

## Test Definition

### E2E Tests
- `test_embeddings_build_e2e` -- Seed 5 accepted atoms (with `text_canonical` values), send `POST /embeddings/build`, poll `GET /tasks/{task_id}` until `completed` (timeout 30s), assert `result_json` shows `new=5`. Validate response against `BuildEmbeddingsResponse` Pydantic model.
- `test_embeddings_status_e2e` -- After the build test, send `GET /embeddings/status`, assert `total_atoms >= 5`, `current >= 5`, `stale == 0`, `missing == 0`. Validate against `EmbeddingsStatusResponse`.
- `test_regression_run_e2e` -- Seed the DB with golden fixture data (atoms, applications, analyses), send `POST /regressions/run` with `{"live": false}`, poll `GET /tasks/{task_id}` until `completed` (timeout 60s). Assert task completed successfully.
- `test_regression_report_e2e` -- Seed a `regression_runs` row and `regression_fixture_results` rows directly, send `GET /regressions/runs/{id}`, assert 200 with per-fixture results. Validate against `RegressionReportResponse`.
- `test_regression_diff_e2e` -- Seed two `regression_runs` rows with different fixture results, send `GET /regressions/diff?baseline={id1}&current={id2}`, assert 200 with diff structure. Validate against `RegressionDiffResponse`.
- `test_task_404_e2e` -- Send `GET /tasks/{random-uuid}`, assert 404. Send `GET /regressions/runs/{random-uuid}`, assert 404.

### Shared Fixtures
- `conftest.py` (or inline in test file) -- session-scoped `server_state` fixture following the Phase 2 pattern: starts server subprocess with isolated temp DB, applies migrations, configures `CLAUDE_CLI_PATH` to shim, waits for health check, yields `(base_url, db_path)`, terminates on teardown.
- `_poll_task_completion(base_url, task_id, timeout_sec)` -- helper that polls `GET /tasks/{task_id}` until status is `completed` or `failed`, raises on timeout.
- DB seeder helpers: `_insert_atom()`, `_insert_embedding()`, `_insert_regression_run()`, `_insert_fixture_result()`.

## Files to Create/Modify
- `tests/e2e/test_phase3_endpoints.py` -- All e2e tests for Phase 3 endpoints using httpx (create)
- `tests/e2e/conftest.py` -- Shared e2e fixtures if server_state is extracted from test_phase2_endpoints.py, otherwise inline in test file (create if needed)
