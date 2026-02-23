---
id: "18.1"
epic: 18
title: "Server Endpoints for Module J (Application Tracker)"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: ["15.1", "15.2", "15.6"]
---

# Story 18.1 --- Server Endpoints for Module J (Application Tracker)

## User Story
As a future UI consumer, I want HTTP endpoints for the application tracker dashboard, status updates, and search so that a browser-based or extension-based frontend can access Module J functionality without invoking CLI commands.

## Technical Context

The FastAPI server (`server/main.py`) currently exposes endpoints for capture (`POST /capture`), health check (`GET /status`), JD analysis (`POST /analyze`, `GET /analysis/{id}`), runs (`GET /runs`, `GET /runs/{id}`, `POST /runs/{id}/abort`), embeddings (`POST /embeddings/build`, `GET /embeddings/status`), task polling (`GET /tasks/{task_id}`), and regressions (`POST /regressions/run`, `GET /regressions/runs`, `GET /regressions/runs/{id}`, `GET /regressions/diff`). All request/response bodies are validated via Pydantic models in `server/models.py`. The server uses a module-level `_get_db_connection()` helper for SQLite access and applies migrations on startup via the `lifespan` context manager.

This story adds three new endpoints that expose Module J pipeline functions as HTTP APIs per PRD FR-21:

### Endpoint 1: `GET /dashboard`

Returns the status dashboard data as JSON by calling `dashboard_summary(conn)` from `pipeline/dashboard.py` (created in Story 15.1). The function returns a dict with keys: `applications_by_status`, `last_application_at`, `this_week_count`, `this_month_count`, `avg_lint_score`, `intermediate_state_applications`.

Response model: `DashboardResponse` -- a Pydantic model that mirrors the dict structure:
- `applications_by_status: dict[str, int]` -- status keys mapped to counts.
- `last_application_at: Optional[str]` -- ISO timestamp of most recent application, or null.
- `this_week_count: int` -- applications captured in the current calendar week.
- `this_month_count: int` -- applications captured in the current calendar month.
- `avg_lint_score: Optional[float]` -- average across last 10 completed runs, or null if no runs.
- `intermediate_state_applications: list[dict]` -- list of application summaries in intermediate states (captured with no runs, drafted with no outputs).

### Endpoint 2: `POST /applications/{application_id}/status`

Updates an application's status by calling `update_application_status(conn, application_id, new_status, note)` from `pipeline/status.py` (created in Story 15.2). The function validates the transition against the state machine, performs the UPDATE + INSERT in a transaction, and returns a summary dict.

Request model: `UpdateStatusRequest`:
- `status: str` -- the new status value (validated against the state machine).
- `note: Optional[str] = None` -- optional note for the status history record.

Response model: `UpdateStatusResponse`:
- `application_id: str`
- `old_status: str`
- `new_status: str`
- `changed_at: str` -- ISO timestamp of the transition.
- `note: Optional[str]`

Error handling:
- 404 if `application_id` not found (the pipeline function raises `ValueError` with "not found").
- 422 if the status transition is invalid (the pipeline function raises `ValueError` with "Invalid transition").

### Endpoint 3: `GET /applications/search`

Searches applications by calling `search_applications(conn, **filters)` from `pipeline/search.py` (created in Story 15.6). The function builds a dynamic SQL query with optional AND-combined WHERE clauses.

Query parameters (all optional):
- `company: Optional[str]` -- case-insensitive LIKE match.
- `role: Optional[str]` -- case-insensitive LIKE match on `job_title`.
- `status: Optional[str]` -- exact status match.
- `since: Optional[str]` -- ISO date lower bound on `captured_at`.
- `until: Optional[str]` -- ISO date upper bound on `captured_at`.
- `atom_id: Optional[str]` -- filters to applications whose runs selected this atom.
- `limit: int = 50` -- maximum results.

Response model: `ApplicationSearchResponse`:
- `results: list[ApplicationSearchResult]` -- list of matching application summaries.
- `total: int` -- number of results returned.

`ApplicationSearchResult`:
- `application_id: str`
- `company: str`
- `role_title: str`
- `status: str`
- `captured_at: str`
- `lint_score: Optional[float]` -- latest lint score if available.

### Key References

- `server/main.py` lines 24--59 -- imports, module-level state, `_get_db_connection()` helper.
- `server/main.py` lines 120--134 -- lifespan context manager (migrations on startup).
- `server/main.py` lines 140--147 -- FastAPI app setup with CORS middleware.
- `server/models.py` -- existing Pydantic models (CaptureRequest, StatusResponse, TaskResponse, etc.).
- `pipeline/dashboard.py` -- `dashboard_summary(conn) -> dict` (Story 15.1).
- `pipeline/status.py` -- `update_application_status(conn, application_id, new_status, note) -> dict`, `VALID_TRANSITIONS` (Story 15.2).
- `pipeline/search.py` -- `search_applications(conn, **filters) -> list[dict]` (Story 15.6).
- `tests/unit/test_server.py` -- existing TestClient-based test patterns (fixtures, `client`, `tmp_db`).
- PRD FR-21 -- full specification of Module J server endpoints.

## Acceptance Criteria

### AC1: GET /dashboard Returns Correct Structure
- **Given** the server is running with a database containing applications, runs, and run_outputs
- **When** I send `GET /dashboard`
- **Then** I receive HTTP 200 with a JSON body containing `applications_by_status`, `last_application_at`, `this_week_count`, `this_month_count`, `avg_lint_score`, `intermediate_state_applications`

### AC2: GET /dashboard Returns Correct Counts
- **Given** a database with 3 captured, 2 drafted, 1 applied applications
- **When** I send `GET /dashboard`
- **Then** `applications_by_status` contains `{"captured": 3, "drafted": 2, "applied": 1, "interviewing": 0, "rejected": 0, "offer": 0}`

### AC3: GET /dashboard Empty Database
- **Given** a freshly migrated database with zero applications
- **When** I send `GET /dashboard`
- **Then** I receive HTTP 200 with all counts as 0, `last_application_at` as null, and empty `intermediate_state_applications`

### AC4: POST /applications/{id}/status Valid Transition
- **Given** an application with `status = 'captured'`
- **When** I send `POST /applications/{id}/status` with body `{"status": "drafted"}`
- **Then** I receive HTTP 200 with `old_status = "captured"` and `new_status = "drafted"`
- **And** the application's status is updated in the database
- **And** a row exists in `application_status_history`

### AC5: POST /applications/{id}/status With Note
- **Given** an application with `status = 'applied'`
- **When** I send `POST /applications/{id}/status` with body `{"status": "interviewing", "note": "Phone screen scheduled"}`
- **Then** I receive HTTP 200 and the history record has `note = "Phone screen scheduled"`

### AC6: POST /applications/{id}/status Invalid Transition
- **Given** an application with `status = 'offer'`
- **When** I send `POST /applications/{id}/status` with body `{"status": "captured"}`
- **Then** I receive HTTP 422 with a detail message containing "Invalid transition"

### AC7: POST /applications/{id}/status Not Found
- **Given** no application with `application_id = 'nonexistent'`
- **When** I send `POST /applications/nonexistent/status` with body `{"status": "drafted"}`
- **Then** I receive HTTP 404

### AC8: GET /applications/search Returns Results
- **Given** applications for "Acme Corp" and "Beta Inc"
- **When** I send `GET /applications/search?company=acme`
- **Then** I receive HTTP 200 with only "Acme Corp" applications in the results

### AC9: GET /applications/search Combined Filters
- **Given** 3 "Acme Corp" applications: 1 applied, 1 drafted, 1 captured
- **When** I send `GET /applications/search?company=acme&status=applied`
- **Then** I receive HTTP 200 with only the 1 applied "Acme Corp" application

### AC10: GET /applications/search No Results
- **Given** no applications match the filters
- **When** I send `GET /applications/search?company=nonexistent`
- **Then** I receive HTTP 200 with `results: []` and `total: 0`

### AC11: All Responses Validated via Pydantic
- **Given** any of the three new endpoints is called
- **When** the response is returned
- **Then** the response body conforms to its declared Pydantic `response_model`

## Test Definition

### Unit Tests (`tests/unit/test_server.py` -- modify)

- `test_dashboard_endpoint_structure` -- Use `client` fixture. Seed DB with applications in multiple statuses. Send `GET /dashboard`. Assert 200 response with all required keys present. Assert `applications_by_status` has correct counts.

- `test_dashboard_endpoint_empty_db` -- Use `client` fixture with empty DB. Send `GET /dashboard`. Assert 200 with all counts at 0 and `last_application_at` is null.

- `test_dashboard_endpoint_avg_lint_score` -- Seed 10 completed runs with known lint scores. Send `GET /dashboard`. Assert `avg_lint_score` matches expected average.

- `test_update_status_valid_transition` -- Seed an application with `status = 'captured'`. Send `POST /applications/{id}/status` with `{"status": "drafted"}`. Assert 200 with correct `old_status` and `new_status`. Verify DB state.

- `test_update_status_with_note` -- Seed an application. Send status update with a note. Assert the response includes the note. Verify history record in DB.

- `test_update_status_invalid_transition` -- Seed an application with `status = 'offer'`. Send `{"status": "captured"}`. Assert 422 with "Invalid transition" in detail.

- `test_update_status_not_found` -- Send status update for a nonexistent application_id. Assert 404.

- `test_search_by_company` -- Seed applications for multiple companies. Send `GET /applications/search?company=acme`. Assert only matching applications returned.

- `test_search_by_status` -- Seed applications in different statuses. Send `GET /applications/search?status=applied`. Assert only applied applications returned.

- `test_search_combined_filters` -- Seed applications. Send `GET /applications/search?company=acme&status=applied`. Assert AND logic applies.

- `test_search_by_date_range` -- Seed applications with known dates. Send `GET /applications/search?since=2026-02-01&until=2026-02-15`. Assert correct date filtering.

- `test_search_default_limit` -- Seed 60 applications. Send `GET /applications/search`. Assert at most 50 results returned.

- `test_search_no_results` -- Send `GET /applications/search?company=nonexistent`. Assert `results: []` and `total: 0`.

## Files to Create/Modify
- `server/main.py` -- Add `GET /dashboard`, `POST /applications/{application_id}/status`, `GET /applications/search` endpoints; import `pipeline.dashboard`, `pipeline.status`, `pipeline.search` (modify)
- `server/models.py` -- Add `DashboardResponse`, `UpdateStatusRequest`, `UpdateStatusResponse`, `ApplicationSearchResult`, `ApplicationSearchResponse` Pydantic models (modify)
- `tests/unit/test_server.py` -- Add unit tests for the three new endpoints using TestClient (modify)
