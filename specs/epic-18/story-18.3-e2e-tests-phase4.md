---
id: "18.3"
epic: 18
title: "Playwright E2E Tests for Phase 4 Endpoints"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["18.1", "18.2"]
---

# Story 18.3 --- Playwright E2E Tests for Phase 4 Endpoints

## User Story
As a developer, I want Playwright end-to-end tests covering all six new Phase 4 server endpoints so that the API contract is verified from the outside through real HTTP requests, matching the existing e2e test patterns established in Phase 1.

## Technical Context

The existing Playwright e2e tests live in `tests/e2e/server.spec.ts` and `tests/e2e/capture.spec.ts`. They follow a consistent pattern:

1. **Test runner:** Playwright Test (`@playwright/test`).
2. **Server management:** The test suite spins up the FastAPI server as a subprocess on a non-default port (`CARER_TEST_PORT`, default 18099) and tears it down after the suite completes. This is configured in `playwright.config.ts` via `webServer`.
3. **Request pattern:** Tests use Playwright's built-in `request` fixture (`APIRequestContext`) to make direct HTTP requests to the server.
4. **Helpers:** A `validPayload()` function generates minimal valid payloads. A `UUID_V4_RE` regex validates UUID responses.
5. **Assertions:** Direct property assertions on the JSON response body using `expect()`.

The test port is read from `process.env.CARER_TEST_PORT ?? "18099"` and the base URL is constructed as `http://localhost:${TEST_PORT}`.

This story creates `tests/e2e/test_phase4_endpoints.spec.ts` with tests for all six new endpoints added in Stories 18.1 and 18.2. The tests use the same server subprocess and port configuration as existing e2e tests.

### Test Data Strategy

Since e2e tests run against a real (but temporary) SQLite database:
- **Seeding data:** Tests seed data by calling `POST /capture` to create applications, then use the returned `application_id` for subsequent operations. For atom-related tests, `POST /atoms` seeds atoms.
- **Ordering:** Tests within a `describe` block may depend on each other for data setup. Use `test.describe.serial()` where ordering matters.
- **Isolation:** Each test file gets a fresh database because the server subprocess starts with `CARER_DB_PATH` set to a temp directory. Tests should not assume any pre-existing data beyond what the server's migration startup provides.

### Key References

- `tests/e2e/server.spec.ts` -- existing e2e test patterns: helpers, request fixtures, assertion patterns.
- `tests/e2e/capture.spec.ts` -- additional e2e test patterns for capture flow.
- `playwright.config.ts` -- Playwright configuration with `webServer` subprocess config.
- `server/main.py` -- all endpoint definitions (existing + new from Stories 18.1 and 18.2).
- `server/models.py` -- Pydantic models defining request/response contracts.
- PRD FR-21 -- Module J endpoint specifications (dashboard, status update, search).
- PRD FR-22 -- Module K endpoint specifications (atom health, atom create, atom retire).
- PRD Section 9 (Testing Strategy) -- Playwright e2e test table for Phase 4.

## Acceptance Criteria

### AC1: Test File Created and Runnable
- **Given** the test file `tests/e2e/test_phase4_endpoints.spec.ts` exists
- **When** I run `npm run test:e2e`
- **Then** the Phase 4 endpoint tests execute alongside existing e2e tests without conflicts

### AC2: GET /dashboard Tested
- **Given** the server is running with a temp DB
- **When** the test creates applications via `POST /capture` and then sends `GET /dashboard`
- **Then** the test verifies: HTTP 200, correct structure (all required keys), `applications_by_status.captured` count matches the number of captured applications

### AC3: POST /applications/{id}/status Happy Path Tested
- **Given** the test has created an application via `POST /capture`
- **When** the test sends `POST /applications/{id}/status` with `{"status": "drafted"}`
- **Then** the test verifies: HTTP 200, `old_status = "captured"`, `new_status = "drafted"`

### AC4: POST /applications/{id}/status Invalid Transition Tested
- **Given** the test has an application in `drafted` status
- **When** the test sends `POST /applications/{id}/status` with `{"status": "captured"}`
- **Then** the test verifies: HTTP 422, error detail contains "Invalid transition"

### AC5: POST /applications/{id}/status Not Found Tested
- **Given** the test uses a fabricated UUID that does not exist
- **When** the test sends `POST /applications/<fake-uuid>/status` with `{"status": "drafted"}`
- **Then** the test verifies: HTTP 404

### AC6: GET /applications/search Tested
- **Given** the test has created applications for different companies
- **When** the test sends `GET /applications/search?company=<known-company>`
- **Then** the test verifies: HTTP 200, results contain only the matching applications, `total` is correct

### AC7: GET /atoms/health Tested
- **Given** the server is running with a temp DB (possibly with atoms created via `POST /atoms`)
- **When** the test sends `GET /atoms/health`
- **Then** the test verifies: HTTP 200, correct structure (all required keys), counts are internally consistent

### AC8: POST /atoms Happy Path Tested
- **Given** the server is running
- **When** the test sends `POST /atoms` with `{"atom_type": "achievement", "text_canonical": "Increased revenue by 40%"}`
- **Then** the test verifies: HTTP 201, `atom_id` matches UUID pattern, `review_status = "pending"`

### AC9: POST /atoms Validation Errors Tested
- **Given** the server is running
- **When** the test sends `POST /atoms` with an invalid atom_type
- **Then** the test verifies: HTTP 422
- **When** the test sends `POST /atoms` with empty `text_canonical`
- **Then** the test verifies: HTTP 422

### AC10: PATCH /atoms/{id}/retire Tested
- **Given** the test has created an atom via `POST /atoms`
- **When** the test sends `PATCH /atoms/{atom_id}/retire` with `{"reason": "No longer relevant"}`
- **Then** the test verifies: HTTP 200, `retirement_status = "retired"`, `retirement_reason = "No longer relevant"`

### AC11: PATCH /atoms/{id}/retire Not Found Tested
- **Given** a fabricated atom_id that does not exist
- **When** the test sends `PATCH /atoms/<fake-id>/retire`
- **Then** the test verifies: HTTP 404

### AC12: Health Report Reflects Retirement
- **Given** the test has created atoms and retired one
- **When** the test sends `GET /atoms/health`
- **Then** `retired_count` reflects the retired atom

## Test Definition

### Playwright Tests (`tests/e2e/test_phase4_endpoints.spec.ts` -- create)

```
describe("GET /dashboard")
  - test_dashboard_returns_correct_structure
  - test_dashboard_counts_captured_applications
  - test_dashboard_empty_database

describe("POST /applications/{id}/status")
  - test_valid_transition_captured_to_drafted
  - test_valid_transition_with_note
  - test_invalid_transition_returns_422
  - test_not_found_returns_404

describe("GET /applications/search")
  - test_search_by_company
  - test_search_by_status
  - test_search_combined_filters
  - test_search_no_results

describe("GET /atoms/health")
  - test_atom_health_returns_correct_structure
  - test_atom_health_empty_database
  - test_atom_health_reflects_created_atoms

describe("POST /atoms")
  - test_create_atom_valid
  - test_create_atom_invalid_type_returns_422
  - test_create_atom_empty_text_returns_422

describe("PATCH /atoms/{id}/retire")
  - test_retire_atom_with_reason
  - test_retire_atom_without_reason
  - test_retire_atom_not_found_returns_404
  - test_retire_reflects_in_health_report
```

Each test follows the pattern:
1. Seed data if needed (via `POST /capture` or `POST /atoms`).
2. Make the request under test.
3. Assert status code and response body structure/values.

## Files to Create/Modify
- `tests/e2e/test_phase4_endpoints.spec.ts` -- Playwright e2e tests for all 6 new endpoints (create)
