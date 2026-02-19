---
id: "6.2"
epic: 6
title: "Playwright Tests for Error States, Port Config, Server Endpoints, and Duplicate Capture"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.2", "2.3", "4.3"]
---

# Story 6.2 — Playwright Tests for Error States, Port Config, Server Endpoints, and Duplicate Capture

## User Story
As a developer, I want Playwright e2e tests that verify error handling, port configurability, server endpoint behavior, and duplicate capture handling so that I can be confident the system behaves correctly under failure conditions, respects configuration, and handles edge cases predictably.

## Technical Context
These tests validate the error paths, server API contract, and configuration behavior that are not covered by the happy-path capture tests in Story 6.1. They test the system from the outside — through the extension UI and direct HTTP requests to the server.

Test approach:
- **Error states**: Tests verify that the extension shows specific, human-readable error messages when the server is unreachable or returns validation errors. The "server unreachable" test requires either stopping the test server temporarily or pointing the extension at a port where nothing is listening.
- **Port configuration**: Tests verify that the server binds to a non-default port when configured and that the extension correctly targets that port.
- **Server endpoints**: Direct HTTP tests (via Playwright's `request` API) against `POST /capture` and `GET /status` to verify the API contract independently of the extension UI.
- **Duplicate capture**: Submitting the same JD twice should create two separate `applications` records (per FR-18), each with a unique `application_id`.

All tests use the Playwright infrastructure from Story 4.3 (server lifecycle, temp DB, extension loading).

## Acceptance Criteria

### AC1: Server Unreachable Shows Specific Error
- **Given** the extension is loaded and no server is running on the target port (or the server has been stopped)
- **When** the user attempts to capture a job
- **Then** the popup displays "Local pipeline server not reachable. Please start the server." and no crash or generic error occurs

### AC2: Validation Error Shows Server Error Message
- **Given** the server is running
- **When** a POST to `/capture` is sent with a missing required field (e.g., no `jd_text`)
- **Then** the server returns HTTP 422 with a descriptive error body, and if triggered via the extension UI, the popup displays the specific validation error message

### AC3: Valid POST /capture Returns 200 with UUID
- **Given** the server is running with a healthy database
- **When** a valid JSON payload is POSTed to `/capture` with all required fields
- **Then** the server returns HTTP 200 (or 201) with `{ "application_id": "<valid-uuid>", "status": "captured" }`

### AC4: GET /status Returns Health Information
- **Given** the server is running
- **When** a GET request is sent to `/status`
- **Then** the server returns HTTP 200 with a JSON body containing `status: "ok"`, `db_connected: true`, and `migrations_applied` as a positive integer

### AC5: Duplicate Capture Creates Two Separate Records
- **Given** the server is running
- **When** the same capture payload (identical company, title, JD text, URL) is POSTed twice
- **Then** two separate rows exist in the `applications` table, each with a unique `application_id`, and both POST responses return distinct UUIDs

## Test Definition

### Unit Tests
- Not applicable — these are e2e tests.

### Integration/E2E Tests (if applicable)
- `test_server_unreachable_error_message`: Stop or bypass the test server, attempt capture from extension, assert popup shows "Local pipeline server not reachable. Please start the server."
- `test_validation_error_missing_jd_text`: POST to `/capture` with `jd_text` omitted, assert HTTP 422 response with error describing the missing field.
- `test_validation_error_missing_company`: POST with `company` omitted, assert 422 with descriptive error.
- `test_validation_error_displayed_in_popup`: Trigger a validation error via the extension (e.g., empty required field), assert the popup displays the server's error message.
- `test_valid_capture_returns_uuid`: POST valid payload, assert 200/201, parse `application_id`, assert it is a valid UUID v4 format.
- `test_capture_response_has_status_captured`: Assert response body contains `"status": "captured"`.
- `test_get_status_returns_ok`: GET `/status`, assert 200 with `"status": "ok"`.
- `test_get_status_db_connected`: Assert response contains `"db_connected": true`.
- `test_get_status_migrations_applied`: Assert `"migrations_applied"` is >= 1.
- `test_duplicate_capture_creates_two_records`: POST identical payload twice, assert two different `application_id` values returned, query DB and assert two rows.
- `test_duplicate_capture_both_status_captured`: Assert both records have `status: "captured"`.
- `test_non_default_port_respected`: Start server on a non-default port (e.g., 19099), send GET `/status`, assert 200 response on that port.
- `test_invalid_json_body_returns_422`: POST a non-JSON body (plain text), assert 422 response.

## Files to Create/Modify
- `tests/e2e/server.spec.ts` — Playwright e2e tests for error states, validation errors, server endpoint contract, duplicate captures, and port configuration (create)
