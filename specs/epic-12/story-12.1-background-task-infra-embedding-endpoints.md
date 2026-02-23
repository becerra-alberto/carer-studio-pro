---
id: "12.1"
epic: 12
title: "Background Task Infrastructure and Embedding Server Endpoints"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: high
estimation: medium
depends_on: ["8.3", "10.2"]
---

# Story 12.1 — Background Task Infrastructure and Embedding Server Endpoints

## User Story
As a future UI consumer, I want HTTP endpoints to trigger embedding builds and poll their progress so that long-running embedding operations can be managed asynchronously without blocking the server.

## Technical Context

The FastAPI server (`server/main.py`) currently exposes synchronous endpoints: `POST /capture`, `GET /status`, `POST /analyze`, `GET /analysis/{id}`, `GET /runs`, `GET /runs/{id}`, and `POST /runs/{id}/abort`. All request/response bodies are validated via Pydantic models defined in `server/models.py`. The server uses a module-level `_get_db_connection()` helper for SQLite access and applies migrations on startup via the `lifespan` context manager.

Phase 3 introduces long-running operations (embedding builds, regression runs) that cannot complete within a typical HTTP request timeout. Per PRD FR-18 (DD-4), these use FastAPI's built-in `BackgroundTasks` with a `background_tasks` SQLite table for state tracking. The `background_tasks` table is created by migration `009_background_tasks.sql` (Story 10.2 dependency).

This story creates `server/tasks.py` with reusable background task helpers and adds three new endpoints:

- `POST /embeddings/build` -- triggers `build_embeddings` (from `pipeline/embeddings.py`, Story 8.3) as a background task. Returns `{task_id, status: "pending"}` immediately.
- `GET /embeddings/status` -- returns embedding index status: total accepted atoms, atoms with current embeddings, atoms with stale embeddings, last build timestamp.
- `GET /tasks/{task_id}` -- generic task polling endpoint; reads from `background_tasks` table.

### server/tasks.py

Reusable helpers for the background task pattern:

- `create_task(conn, task_type, params) -> str` -- inserts a `background_tasks` row with `status="pending"`, returns the `task_id` (UUID).
- `update_task_status(conn, task_id, status, result=None)` -- updates `status` and optionally `result_json` and `completed_at`.
- `get_task(conn, task_id) -> dict | None` -- reads the task row and returns it as a dict, or `None` if not found.

### Key References

- `server/main.py` lines 24, 104-118 -- FastAPI app setup, lifespan, `_get_db_connection()` helper.
- `server/models.py` -- existing Pydantic models (CaptureRequest, StatusResponse, RunDetailResponse, etc.).
- `server/config.py` -- `ServerConfig` dataclass with env-var-backed fields.
- `pipeline/embeddings.py` -- `build_embeddings(conn, rebuild_all=False)` function (Story 8.3).
- `db/migrations/009_background_tasks.sql` -- `background_tasks` table schema (Story 10.2).
- `db/migrations/007_atom_embeddings.sql` -- `atom_embeddings` table schema (Story 8.1).

## Acceptance Criteria

### AC1: Pre-flight -- Background Tasks Table Exists
- **Given** the server has started and migrations have been applied
- **When** I query `SELECT name FROM sqlite_master WHERE type='table' AND name='background_tasks'`
- **Then** the table exists with columns: `task_id`, `task_type`, `status`, `started_at`, `completed_at`, `result_json`, `params_json`

### AC2: POST /embeddings/build Returns Task ID
- **Given** the server is running with a valid DB containing accepted atoms
- **When** I send `POST /embeddings/build` (empty body or `{}`)
- **Then** I receive HTTP 202 with `{"task_id": "<uuid>", "status": "pending"}`
- **And** a row exists in `background_tasks` with `task_type="build_embeddings"` and `status="pending"`

### AC3: GET /embeddings/status Returns Correct Counts
- **Given** the DB has 10 accepted atoms, 7 with current embeddings, 2 with stale embeddings (hash mismatch), 1 with no embedding
- **When** I send `GET /embeddings/status`
- **Then** I receive HTTP 200 with `{"total_atoms": 10, "current": 7, "stale": 2, "missing": 1, "last_build_at": "<timestamp or null>"}`

### AC4: GET /tasks/{task_id} Returns Task Status
- **Given** a background task with `task_id="abc"` exists in the DB with `status="running"`
- **When** I send `GET /tasks/abc`
- **Then** I receive HTTP 200 with the full task record including `task_id`, `task_type`, `status`, `started_at`, `completed_at`, `result_json`, `params_json`

### AC5: GET /tasks/{task_id} Returns 404 for Missing Task
- **Given** no task with `task_id="nonexistent"` exists
- **When** I send `GET /tasks/nonexistent`
- **Then** I receive HTTP 404

### AC6: Background Task Completes and Updates DB
- **Given** `POST /embeddings/build` has been called and returned `task_id`
- **When** the background task finishes executing `build_embeddings`
- **Then** the `background_tasks` row is updated to `status="completed"`, `completed_at` is set, and `result_json` contains the build summary (total, new, refreshed, skipped)

### AC7: Background Task Failure Recorded
- **Given** `build_embeddings` raises an exception during execution
- **When** the background task catches the error
- **Then** the `background_tasks` row is updated to `status="failed"` and `result_json` contains the error message

### AC8: All Responses Validated via Pydantic
- **Given** any of the new endpoints is called
- **When** the response is returned
- **Then** the response body conforms to its declared Pydantic `response_model`

## Test Definition

### Unit Tests
- `test_create_task` -- Call `create_task(conn, "build_embeddings", {})`, assert a row exists in `background_tasks` with `status="pending"` and a valid UUID `task_id`.
- `test_update_task_status` -- Create a task, call `update_task_status(conn, task_id, "completed", {"result": "ok"})`, assert row has `status="completed"` and `result_json` is populated.
- `test_get_task` -- Create a task, call `get_task(conn, task_id)`, assert returned dict matches inserted values.
- `test_get_task_missing` -- Call `get_task(conn, "nonexistent")`, assert returns `None`.
- `test_build_endpoint_returns_task_id` -- Use FastAPI `TestClient`, send `POST /embeddings/build`, assert 202 response with `task_id` and `status="pending"`.
- `test_status_endpoint_counts` -- Seed DB with atoms and embeddings (current, stale, missing), send `GET /embeddings/status`, assert correct counts.
- `test_task_polling` -- Seed a `background_tasks` row, send `GET /tasks/{task_id}`, assert correct response. Send `GET /tasks/missing` and assert 404.
- `test_background_task_completion` -- Use `TestClient` with FastAPI's `BackgroundTasks` test support; trigger `POST /embeddings/build`, wait for background task, assert DB row updated to `completed`.

## Files to Create/Modify
- `server/tasks.py` -- Background task helpers: `create_task`, `update_task_status`, `get_task` (create)
- `server/main.py` -- Add `POST /embeddings/build`, `GET /embeddings/status`, `GET /tasks/{task_id}` endpoints; import `server.tasks` and `pipeline.embeddings` (modify)
- `server/models.py` -- Add `BuildEmbeddingsResponse`, `EmbeddingsStatusResponse`, `TaskResponse` Pydantic models (modify)
- `tests/unit/test_server.py` -- Add unit tests for new endpoints and task helpers (modify)
