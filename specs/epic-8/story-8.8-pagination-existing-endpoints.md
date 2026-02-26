---
id: "8.8"
epic: 8
title: "Pagination on Existing List Endpoints"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: small
depends_on: ["6.2"]
---

# Story 8.8 — Pagination on Existing List Endpoints

## User Story
As a GUI developer, I want consistent offset/limit pagination on all list endpoints so that the frontend can implement infinite scroll or paginated tables without loading entire result sets.

## Technical Context

Three existing endpoints need pagination improvements:

### 1. `GET /api/v1/applications/search`
Currently accepts `limit` (default 50) but has no `offset` parameter. The query in `pipeline/search.py:search_applications()` appends `LIMIT ?` but no `OFFSET`.

Changes:
- Add `offset: int = Query(default=0, ge=0)` query parameter to the endpoint.
- Pass `offset` to `search_applications()` — add an `offset` parameter to the function signature.
- Add `OFFSET ?` to the SQL query in `pipeline/search.py`.
- Add a parallel `COUNT(*)` query (without LIMIT/OFFSET) for the `total` field.
- Update `ApplicationSearchResponse` to include `limit` and `offset` fields alongside `total`.

### 2. `GET /api/v1/runs`
Currently returns all runs with no pagination. The handler queries all runs and returns them in a `RunListResponse` with only a `total` count.

Changes:
- Add `limit: int = Query(default=50, ge=1, le=200)` and `offset: int = Query(default=0, ge=0)` query parameters.
- Add `LIMIT ? OFFSET ?` to the runs query.
- Add a parallel `COUNT(*)` query for the `total` field.
- Update `RunListResponse` to include `limit` and `offset` fields.

### 3. `GET /api/v1/regressions/runs`
Currently returns all regression runs with no pagination. The handler queries all regression runs and returns them in a `RegressionRunListResponse`.

Changes:
- Add `limit: int = Query(default=50, ge=1, le=200)` and `offset: int = Query(default=0, ge=0)` query parameters.
- Add `LIMIT ? OFFSET ?` to the regression runs query.
- Add a parallel `COUNT(*)` query for the `total` field.
- Update `RegressionRunListResponse` to include `total`, `limit`, and `offset` fields.

All three endpoints must have consistent pagination metadata: `{total, limit, offset}`. The `total` reflects the count before pagination (matching any applied filters).

Backward compatibility: existing callers that omit `offset` and `limit` get the defaults, which match current behavior (limit=50 for search, all results for runs/regressions now capped at 50 by default).

## Acceptance Criteria

### AC1: Search endpoint with offset
- **Given** 60 applications in the database
- **When** I call `GET /api/v1/applications/search?limit=10&offset=20`
- **Then** the response contains 10 results starting from the 21st application, with `total: 60`, `limit: 10`, `offset: 20`

### AC2: Search endpoint default offset
- **Given** 60 applications
- **When** I call `GET /api/v1/applications/search` with no offset parameter
- **Then** `offset: 0` in the response, and results start from the first application

### AC3: Runs endpoint pagination
- **Given** 80 runs in the database
- **When** I call `GET /api/v1/runs?limit=20&offset=40`
- **Then** the response contains 20 runs at offset 40, with `total: 80`, `limit: 20`, `offset: 40`

### AC4: Runs endpoint default pagination
- **Given** 80 runs
- **When** I call `GET /api/v1/runs` with no parameters
- **Then** the response has `limit: 50`, `offset: 0`, `total: 80`, and 50 results

### AC5: Regression runs endpoint pagination
- **Given** 30 regression runs
- **When** I call `GET /api/v1/regressions/runs?limit=10&offset=10`
- **Then** the response contains 10 regression runs at offset 10, with `total: 30`

### AC6: Total count with filters
- **Given** 60 applications, 20 from "Stripe"
- **When** I call `GET /api/v1/applications/search?company=Stripe&limit=5&offset=0`
- **Then** `total: 20` (filtered count), not 60

### AC7: Offset beyond total
- **Given** 10 applications
- **When** I call `GET /api/v1/applications/search?offset=50`
- **Then** the response is 200 with `results: []`, `total: 10`, `offset: 50`

### AC8: Backward compatibility
- **Given** existing callers that omit `offset`
- **When** calling any of the three endpoints without `offset`
- **Then** behavior is identical to pre-change behavior (offset defaults to 0)

## Test Definition

### Unit Tests
- `test_search_with_offset` — Create 60 apps; search with offset=20, limit=10; verify 10 results at correct offset
- `test_search_default_offset` — Search without offset param; verify offset=0 in response
- `test_search_total_with_filters` — Create 60 apps, 20 from Stripe; search Stripe; verify total=20
- `test_runs_pagination` — Create 80 runs; paginate with limit=20, offset=40; verify correct slice
- `test_runs_default_pagination` — List runs without params; verify limit=50, offset=0
- `test_regression_runs_pagination` — Create 30 regression runs; paginate; verify correct slice
- `test_offset_beyond_total` — Offset exceeds total count; verify empty results with correct total
- `test_search_backward_compat` — Omit offset; verify same behavior as before

### Integration/E2E Tests
- Extend existing Playwright API tests to verify pagination metadata fields (`total`, `limit`, `offset`) on at least one of the three endpoints. Port 18104.

## Files to Create/Modify
- `pipeline/search.py` — Add `offset` parameter to `search_applications()`, add `OFFSET ?` to query, add count query (modify)
- `server/main.py` — Add `offset` query param to search handler; add `limit`/`offset` to runs and regression runs handlers (modify)
- `server/models.py` — Add `limit` and `offset` fields to `ApplicationSearchResponse`, `RunListResponse`, `RegressionRunListResponse` (modify)
