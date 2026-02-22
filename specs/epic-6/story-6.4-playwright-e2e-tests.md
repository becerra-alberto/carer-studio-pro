---
id: "6.4"
epic: 6
title: "Playwright E2E Tests for Phase 2 Endpoints"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["2.4", "6.3"]
batch: 7
---

# Story 6.4 --- Playwright E2E Tests for Phase 2 Endpoints

## User Story
As a developer, I want Playwright end-to-end tests for all Phase 2 server endpoints so that the API contract is verified against a running server instance with realistic request/response cycles, ensuring no integration issues between FastAPI routing, database queries, and response serialization.

## Technical Context

### Test Architecture

Create `tests/e2e/test_phase2_endpoints.py` using the existing Playwright + FastAPI subprocess pattern from Phase 1 e2e tests. The test file:

1. Starts the FastAPI server as a subprocess before the test suite.
2. Seeds the database with fixture data (applications, application_analysis, runs, run_selection, run_outputs) via direct SQLite writes before each test.
3. Sends HTTP requests to the running server using Playwright's `APIRequestContext`.
4. Validates response status codes and JSON bodies against Pydantic models.
5. Tears down the server subprocess after the test suite.

### No Real LLM Calls

All tests operate against pre-seeded database records. No test triggers actual `claude -p` invocations. The `POST /analyze` endpoint tests use a mock LLM shim or pre-seeded `application_analysis` records. If `POST /analyze` internally calls `claude -p`, the test must either:
- Mock the LLM subprocess at the server level (via environment variable pointing to a shim script), or
- Pre-seed the analysis record and test the retrieval endpoint only.

The preferred approach is to set `CLAUDE_CLI_PATH` to the test shim script (from `tests/fixtures/claude_shim.sh`) in the server subprocess environment, ensuring the shim returns deterministic JSON responses.

### Fixture Data

The test file uses a shared fixture setup that:
- Creates a temporary SQLite database.
- Applies all migrations (001 through 005+).
- Inserts a fixture application with known company, role, and JD text.
- Inserts a fixture `application_analysis` with `status=confirmed`.
- Inserts fixture `runs` records with various statuses (in_progress, success, failed, aborted).
- Inserts fixture `run_selection` rows for the successful run.
- Inserts fixture `run_outputs` for the successful run.
- Configures the server subprocess to use this temp database via `CARER_DB_PATH`.

### Endpoints Under Test

1. **POST /analyze** (from Module C / Story 2.4)
   - Valid application_id with LLM shim returning deterministic response.
   - Non-existent application_id returns 404.

2. **GET /analysis/{application_id}** (from Module C / Story 2.4)
   - Returns pre-seeded analysis record with correct schema.

3. **GET /runs** (from Story 6.3)
   - Returns list of runs with correct total count.
   - Status filter works correctly.

4. **GET /runs/{run_id}** (from Story 6.3)
   - Returns full run detail for successful run with selection and outputs.
   - Returns 404 for non-existent run_id.

5. **POST /runs/{run_id}/abort** (from Story 6.3)
   - Successfully aborts an in_progress run.
   - Returns 409 for already-completed run.

### Schema Validation

Every response body is validated against its corresponding Pydantic model by deserializing the JSON response and constructing the model. This catches any serialization mismatches between the server and the declared API schema (e.g., JSON columns returned as strings instead of objects, missing optional fields, incorrect field types).

## Acceptance Criteria

### AC1: POST /analyze Returns Valid Analysis
- **Given** a fixture application exists in the database and the LLM shim is configured
- **When** `POST /analyze` is called with the fixture `application_id`
- **Then** the response is 200/201, the body matches the analysis response schema, and a record exists in `application_analysis`

### AC2: POST /analyze Returns 404 for Missing Application
- **Given** no application exists with the given ID
- **When** `POST /analyze` is called with a non-existent `application_id`
- **Then** the response is 404

### AC3: GET /analysis/{application_id} Returns Seeded Record
- **Given** a pre-seeded `application_analysis` record exists
- **When** `GET /analysis/{application_id}` is called
- **Then** the response is 200 and contains all analysis fields matching the fixture data

### AC4: GET /runs Returns Correct List
- **Given** 4 fixture runs exist (one of each status)
- **When** `GET /runs` is called
- **Then** the response is 200, contains 4 runs, and `total` is 4

### AC5: GET /runs Filters by Status
- **Given** 4 fixture runs exist
- **When** `GET /runs?status=success` is called
- **Then** the response contains only the successful run

### AC6: GET /runs/{run_id} Returns Full Detail After Skip-HITL Run
- **Given** a pre-seeded successful run with selection and outputs
- **When** `GET /runs/{run_id}` is called
- **Then** the response includes `selection` (non-empty list), `outputs` (with file paths), `timing_breakdown` (parsed as dict), and all version fields

### AC7: GET /runs/{run_id} Returns 404 for Unknown Run
- **Given** no run with the given UUID exists
- **When** `GET /runs/{run_id}` is called
- **Then** the response is 404 with `{"detail": "Run not found"}`

### AC8: POST /runs/{run_id}/abort Succeeds
- **Given** a fixture run with `status=in_progress` exists
- **When** `POST /runs/{run_id}/abort` is called
- **Then** the response is 200 with `status=aborted`

### AC9: POST /runs/{run_id}/abort Rejects Completed Run
- **Given** a fixture run with `status=success` exists
- **When** `POST /runs/{run_id}/abort` is called
- **Then** the response is 409

### AC10: All Response Schemas Validated
- **Given** any Phase 2 endpoint response
- **When** the JSON body is deserialized into its Pydantic model
- **Then** no validation errors are raised

## Test Definition

### E2E Tests
- `test_post_analyze_valid_application`: POST /analyze with fixture app_id and LLM shim. Assert 200/201, response validates against analysis schema.
- `test_post_analyze_missing_application`: POST /analyze with random UUID. Assert 404.
- `test_get_analysis_returns_seeded_record`: Pre-seed analysis. GET /analysis/{app_id}. Assert 200, fields match fixture.
- `test_get_runs_list`: GET /runs. Assert 200, total matches fixture count, runs array non-empty.
- `test_get_runs_filter_status`: GET /runs?status=success. Assert only success runs in response.
- `test_get_runs_filter_application_id`: GET /runs?application_id=<uuid>. Assert only matching runs.
- `test_get_run_detail_success`: GET /runs/{success_run_id}. Assert 200, selection non-empty, outputs populated.
- `test_get_run_detail_404`: GET /runs/random-uuid. Assert 404.
- `test_get_run_detail_json_fields_parsed`: GET /runs/{run_id}. Assert timing_breakdown is a dict in the JSON response, not a string.
- `test_abort_in_progress_run`: POST /runs/{in_progress_run_id}/abort. Assert 200, status=aborted. GET /runs/{run_id} to verify status changed.
- `test_abort_completed_run_409`: POST /runs/{success_run_id}/abort. Assert 409.
- `test_abort_nonexistent_run_404`: POST /runs/random-uuid/abort. Assert 404.
- `test_all_responses_validate_schemas`: For each endpoint tested, deserialize the response JSON into the corresponding Pydantic model. Assert no ValidationError.

## Files to Create/Modify
- `tests/e2e/test_phase2_endpoints.py` --- Playwright e2e tests for POST /analyze, GET /analysis, GET /runs, GET /runs/{id}, POST /runs/{id}/abort with fixture data and schema validation (create)
