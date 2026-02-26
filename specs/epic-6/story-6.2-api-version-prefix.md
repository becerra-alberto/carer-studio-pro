---
id: "6.2"
epic: 6
title: "API Version Prefix"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: medium
depends_on: ["6.1"]
---

# Story 6.2 — API Version Prefix

## User Story
As a GUI developer, I want all API endpoints available under `/api/v1/` so that the SPA has a clean, versioned API namespace that does not collide with static file serving, while the Chrome extension continues to work at existing root paths.

## Technical Context

Currently all 27+ endpoints in `server/main.py` are mounted directly on the `app` object at root paths (e.g., `@app.post("/capture")`, `@app.get("/status")`). The Chrome extension calls these root paths and must not be broken.

Implementation strategy:

1. Create an `APIRouter` with `prefix="/api/v1"` in `server/main.py`.
2. Move all endpoint function decorators to the versioned router: `@v1_router.post("/capture")`, `@v1_router.get("/status")`, etc.
3. Include the versioned router: `app.include_router(v1_router)`.
4. Create a second `APIRouter` with no prefix (the "compat router") that mounts the same handler functions with the same root paths: `@compat_router.post("/capture")`, `@compat_router.get("/status")`, etc.
5. Include the compat router: `app.include_router(compat_router)`.

Both routers call the same underlying handler functions. This keeps a single implementation per endpoint with two URL paths. The `response_model` and `status_code` decorators are identical on both routers.

All existing endpoints must be accessible at both `/{path}` and `/api/v1/{path}`:
- `POST /capture` and `POST /api/v1/capture`
- `GET /status` and `GET /api/v1/status`
- `POST /analyze` and `POST /api/v1/analyze`
- `GET /analysis/{application_id}` and `GET /api/v1/analysis/{application_id}`
- `GET /dashboard` and `GET /api/v1/dashboard`
- `POST /applications/{id}/status` and `POST /api/v1/applications/{id}/status`
- `GET /applications/search` and `GET /api/v1/applications/search`
- `GET /atoms/health` and `GET /api/v1/atoms/health`
- `POST /atoms` and `POST /api/v1/atoms`
- `PATCH /atoms/{id}/retire` and `PATCH /api/v1/atoms/{id}/retire`
- `GET /tasks/{task_id}` and `GET /api/v1/tasks/{task_id}`
- All other existing endpoints (embeddings, regressions, runs, enrichment, scoring, intelligence)

The versioned router is the canonical path for all new endpoints added in Phase 4.6. The compat router exists solely for the Chrome extension (Decision 15: extension is unchanged).

## Acceptance Criteria

### AC1: Versioned capture endpoint works
- **Given** the server is running with both routers
- **When** a POST request is sent to `/api/v1/capture` with a valid payload
- **Then** the response is 201 with a `CaptureResponse` containing `application_id`

### AC2: Root capture endpoint still works
- **Given** the server is running with both routers
- **When** a POST request is sent to `/capture` with a valid payload (as the Chrome extension does)
- **Then** the response is 201 with a `CaptureResponse` containing `application_id`

### AC3: Versioned status endpoint works
- **Given** the server is running
- **When** a GET request is sent to `/api/v1/status`
- **Then** the response is 200 with a `StatusResponse`

### AC4: Root status endpoint still works
- **Given** the server is running
- **When** a GET request is sent to `/status`
- **Then** the response is 200 with a `StatusResponse`

### AC5: All existing endpoints accessible at both paths
- **Given** the server is running with both routers mounted
- **When** the OpenAPI schema is inspected at `/openapi.json`
- **Then** every endpoint path appears twice: once under `/api/v1/` and once at root

### AC6: Path parameters resolve correctly under prefix
- **Given** an application with `application_id = "abc-123"` exists
- **When** a GET request is sent to `/api/v1/analysis/abc-123`
- **Then** the response is 200 with the analysis for that application (same as `GET /analysis/abc-123`)

### AC7: Error responses match between paths
- **Given** no application with `application_id = "nonexistent"` exists
- **When** GET requests are sent to both `/analysis/nonexistent` and `/api/v1/analysis/nonexistent`
- **Then** both return identical 404 responses

## Test Definition

### Unit Tests
- `test_v1_router_has_prefix` — The versioned router's prefix is `/api/v1`
- `test_compat_router_has_no_prefix` — The compat router's prefix is empty
- `test_openapi_schema_has_dual_paths` — OpenAPI JSON contains both `/capture` and `/api/v1/capture` paths
- `test_v1_capture_returns_201` — `POST /api/v1/capture` with valid body returns 201
- `test_root_capture_returns_201` — `POST /capture` with valid body returns 201 (backward compat)
- `test_v1_status_returns_200` — `GET /api/v1/status` returns 200

### Integration/E2E Tests
- Extend existing Playwright tests (`tests/e2e/test_phase1_api.py`, `tests/e2e/test_phase2_endpoints.py`) to verify at least one representative endpoint works at the `/api/v1/` path. Full dual-path coverage is a regression concern, not a blocking e2e requirement.

## Files to Create/Modify
- `server/main.py` — Extract endpoint handlers into shared functions, create `v1_router` with `/api/v1` prefix and `compat_router` with no prefix, include both in `app` (modify)
