---
id: "6.3"
epic: 6
title: "Static File Serving"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: small
depends_on: ["6.2"]
---

# Story 6.3 — Static File Serving

## User Story
As a user, I want the FastAPI server to serve the React SPA in production so that I can access the GUI at `http://localhost:8099/` without a separate dev server.

## Technical Context

The React SPA (to be built in later epics) will compile to `gui/dist/` with an `index.html` entry point, JS bundles, and static assets. FastAPI must serve these files in production while allowing the SPA's client-side router to handle arbitrary URL paths.

Implementation in `server/main.py`:

1. After all API route registrations (both `v1_router` and `compat_router` are included), mount the static files:
   ```python
   from starlette.staticfiles import StaticFiles

   gui_dist = Path(__file__).resolve().parent.parent / "gui" / "dist"
   if gui_dist.is_dir():
       app.mount("/", StaticFiles(directory=str(gui_dist), html=True), name="gui")
   else:
       logger.warning("gui/dist/ not found — skipping static file mount")
   ```

2. The `html=True` parameter enables SPA routing: any path not matching a static file returns `index.html`, letting React Router handle client-side routes.

3. The mount comes AFTER all API routes. FastAPI checks routes in registration order, so `/api/v1/` endpoints and root compat endpoints take priority over the static catch-all.

4. During development, the SPA runs on Vite's dev server (port 5173) with a proxy to the FastAPI server. The static mount is only relevant in production builds.

5. Create the `gui/` directory at the repo root as the SPA source root. The `gui/dist/` build output directory is gitignored. If `gui/dist/` does not exist at startup, the mount is skipped with a warning log — the server starts normally for extension-only and API-only usage.

Decision 7: GUI SPA is served at `http://localhost:8099/` in production. Same-origin with the API.

## Acceptance Criteria

### AC1: SPA served when gui/dist exists
- **Given** `gui/dist/index.html` exists with content `<html><body>SPA</body></html>`
- **When** a GET request is sent to `/`
- **Then** the response is 200 with the contents of `index.html`

### AC2: SPA routing fallback
- **Given** `gui/dist/index.html` exists
- **When** a GET request is sent to `/dashboard` (a client-side route, no matching static file)
- **Then** the response is 200 with the contents of `index.html` (SPA catch-all)

### AC3: Static assets served
- **Given** `gui/dist/assets/main.js` exists
- **When** a GET request is sent to `/assets/main.js`
- **Then** the response is 200 with the JS file contents

### AC4: API routes take priority
- **Given** `gui/dist/index.html` exists and the API is running
- **When** a GET request is sent to `/api/v1/status`
- **Then** the response is the JSON `StatusResponse`, NOT `index.html`

### AC5: Root compat routes take priority
- **Given** `gui/dist/index.html` exists and the API is running
- **When** a GET request is sent to `/status`
- **Then** the response is the JSON `StatusResponse`, NOT `index.html`

### AC6: Server starts without gui/dist
- **Given** the `gui/dist/` directory does not exist
- **When** the server starts
- **Then** the server starts normally without error, a WARNING log is emitted, and API endpoints are fully functional

### AC7: gui directory created
- **Given** the repo has been cloned fresh
- **When** checking the repository structure
- **Then** a `gui/` directory exists at the repo root (may be empty or contain a placeholder)

## Test Definition

### Unit Tests
- `test_static_mount_skipped_when_dist_missing` — When `gui/dist/` does not exist, the app has no StaticFiles mount and API endpoints work
- `test_static_mount_present_when_dist_exists` — When `gui/dist/` exists with `index.html`, the mount is registered
- `test_api_routes_take_priority_over_static` — `GET /api/v1/status` returns JSON even when `gui/dist/index.html` exists

### Integration/E2E Tests
- A test that starts the server with a temporary `gui/dist/index.html`, sends `GET /`, and verifies HTML is returned. Then sends `GET /api/v1/status` and verifies JSON is returned. This confirms priority ordering.

## Files to Create/Modify
- `server/main.py` — Add conditional `StaticFiles` mount after all router inclusions (modify)
- `gui/` — Create directory at repo root for SPA source (create)
- `.gitignore` — Add `gui/dist/` entry if not already present (modify)
