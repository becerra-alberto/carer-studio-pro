---
id: "1.2"
epic: 1
title: "Create FastAPI Server with /capture and /status Endpoints"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: critical
estimation: medium
depends_on: ["1.1", "1.3"]
---

# Story 1.2 — Create FastAPI Server with /capture and /status Endpoints

## User Story
As a job seeker using the Chrome extension, I want a local API server that accepts job description payloads and reports its health so that captured JDs are reliably stored and I can verify the pipeline is running.

## Technical Context
The FastAPI server is the integration point between the Chrome extension (which POSTs captured JDs) and the SQLite database. It runs locally on a configurable port (default 8099, overridable via `CARER_SERVER_PORT` env var or `--port` CLI arg).

On startup, the server imports and calls the migration runner from `pipeline.db.migrator` to ensure the schema is current before accepting requests. This is a runtime import — the server module has no build-time dependency on the migrator beyond the package being importable.

`POST /capture` accepts a JSON payload validated by a Pydantic model (`CaptureRequest`) containing fields like `company_name`, `role_title`, `jd_text`, `source_url`, and optional metadata. It generates a UUID, inserts a row into the `applications` table, and returns `{ "application_id": "<uuid>", "status": "captured" }`.

`GET /status` returns server health including SQLite connectivity (executes a `SELECT 1` probe), migration status, and uptime.

CORS middleware is configured to allow requests from Chrome extension origins (`chrome-extension://*`) so the extension popup can POST to `/capture`. Logging uses `RotatingFileHandler` writing to `logs/server.log` (max 5 MB, 3 backups). A `server/config.py` module centralizes port, log path, DB path, and debug flag — all overridable via environment variables.

## Acceptance Criteria

### AC1: Server Starts and Applies Migrations
- **Given** no running server and a fresh or existing SQLite database
- **When** the server starts via `uvicorn server.main:app` or `python -m server.main`
- **Then** it applies pending migrations on startup, binds to the configured port (default 8099), and logs a startup message to `logs/server.log`

### AC2: POST /capture Stores JD and Returns application_id
- **Given** the server is running
- **When** a POST request is sent to `/capture` with a valid JSON body containing `company_name`, `role_title`, `jd_text`, and `source_url`
- **Then** it inserts a row into the `applications` table with a generated UUID and `status = 'captured'`, and returns HTTP 201 with `{ "application_id": "<uuid>", "status": "captured" }`

### AC3: POST /capture Rejects Invalid Payloads
- **Given** the server is running
- **When** a POST request is sent to `/capture` with missing required fields or invalid types
- **Then** it returns HTTP 422 with a Pydantic validation error detailing the missing/invalid fields

### AC4: GET /status Returns Health Check
- **Given** the server is running with a connected SQLite database
- **When** a GET request is sent to `/status`
- **Then** it returns HTTP 200 with a JSON body containing `{ "status": "ok", "db_connected": true, "migrations_applied": <count>, "uptime_seconds": <float> }`

### AC5: Rotating Log File Works
- **Given** the server is running and processing requests
- **When** the log file exceeds 5 MB
- **Then** the `RotatingFileHandler` rotates the file, preserving up to 3 backup files, and continues logging to a fresh `server.log`

## Test Definition

### Unit Tests
- `test_capture_request_validation_valid` — Construct a `CaptureRequest` with all required fields; assert no validation error.
- `test_capture_request_validation_missing_fields` — Construct a `CaptureRequest` missing `jd_text`; assert `ValidationError` is raised.
- `test_capture_response_model` — Assert `CaptureResponse` model has `application_id` (str) and `status` (str) fields.
- `test_status_response_model` — Assert `StatusResponse` model includes `status`, `db_connected`, `migrations_applied`, `uptime_seconds`.
- `test_config_defaults` — Import `server.config`; assert default port is 8099, default DB path matches convention, log path is `logs/server.log`.
- `test_config_env_override` — Set `CARER_SERVER_PORT=9000` in env; assert config reads 9000.
- `test_cors_allows_extension_origin` — Send a request with `Origin: chrome-extension://abc123` header; assert CORS headers are present in the response.

### Integration/E2E Tests (if applicable)
- `test_post_capture_round_trip` — Use `TestClient` to POST a valid JD payload to `/capture`; assert 201 response with a valid UUID; query the SQLite DB to confirm the row exists.
- `test_post_capture_invalid_payload` — Use `TestClient` to POST an empty body; assert 422 response.
- `test_get_status_healthy` — Use `TestClient` to GET `/status`; assert 200 with `db_connected: true`.
- `test_startup_runs_migrations` — Start the app with a fresh DB via `TestClient`; GET `/status`; assert `migrations_applied >= 1`.
- `test_duplicate_source_url_allowed` — POST two captures with the same `source_url`; assert both succeed (no unique constraint on URL).

## Files to Create/Modify
- `server/main.py` — FastAPI app definition, startup event (migration runner call), `/capture` and `/status` route handlers, logging setup, `__main__` block for `uvicorn.run` (create)
- `server/models.py` — Pydantic models: `CaptureRequest`, `CaptureResponse`, `StatusResponse` (create)
- `server/config.py` — Server configuration: port, DB path, log path, debug flag, all env-overridable (create)
- `server/__init__.py` — Package init (create)
