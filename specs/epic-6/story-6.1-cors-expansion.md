---
id: "6.1"
epic: 6
title: "CORS Expansion"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: critical
estimation: small
depends_on: []
---

# Story 6.1 — CORS Expansion

## User Story
As a GUI developer, I want the FastAPI server to accept requests from localhost origins so that the React SPA can communicate with the API during both Vite development (port 5173) and production (port 8099).

## Technical Context

The CORS middleware is configured at `server/main.py:166-171` with a regex that only allows Chrome extension origins:

```python
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^chrome-extension://.*$",
    allow_methods=["*"],
    allow_headers=["*"],
)
```

Update `allow_origin_regex` to `r"^(chrome-extension://.*|http://localhost(:\d+)?)$"`. This allows:
- `chrome-extension://*` (existing extension allowance, unchanged)
- `http://localhost` (bare, no port)
- `http://localhost:5173` (Vite dev server)
- `http://localhost:8099` (production same-origin)
- Any other localhost port for dev flexibility

No wildcard `*` origin. HTTPS origins, non-localhost hosts, and any remote origin remain rejected.

Decision 7 mandates `8099` as the fixed server port. Decision 10 confirms no auth — localhost is trusted. Decision 15 confirms SSE is GUI-only; extension CORS is unchanged.

## Acceptance Criteria

### AC1: Localhost with port accepted
- **Given** the server is running with the updated CORS middleware
- **When** a preflight OPTIONS request arrives with `Origin: http://localhost:5173`
- **Then** the response includes `Access-Control-Allow-Origin: http://localhost:5173`

### AC2: Localhost without port accepted
- **Given** the server is running with the updated CORS middleware
- **When** a request arrives with `Origin: http://localhost`
- **Then** the response includes `Access-Control-Allow-Origin: http://localhost`

### AC3: Production port accepted
- **Given** the server is running with the updated CORS middleware
- **When** a request arrives with `Origin: http://localhost:8099`
- **Then** the response includes `Access-Control-Allow-Origin: http://localhost:8099`

### AC4: Chrome extension still accepted
- **Given** the server is running with the updated CORS middleware
- **When** a request arrives with `Origin: chrome-extension://hpjkchbjidfdpinejelnnbmlgfoclgck`
- **Then** the response includes `Access-Control-Allow-Origin: chrome-extension://hpjkchbjidfdpinejelnnbmlgfoclgck`

### AC5: HTTPS localhost rejected
- **Given** the server is running with the updated CORS middleware
- **When** a preflight OPTIONS request arrives with `Origin: https://localhost:5173`
- **Then** the response does NOT include an `Access-Control-Allow-Origin` header

### AC6: Remote origin rejected
- **Given** the server is running with the updated CORS middleware
- **When** a preflight OPTIONS request arrives with `Origin: https://evil.com`
- **Then** the response does NOT include an `Access-Control-Allow-Origin` header

### AC7: Non-localhost HTTP rejected
- **Given** the server is running with the updated CORS middleware
- **When** a preflight OPTIONS request arrives with `Origin: http://example.com`
- **Then** the response does NOT include an `Access-Control-Allow-Origin` header

## Test Definition

### Unit Tests
- `test_cors_regex_accepts_localhost_5173` — Regex matches `http://localhost:5173`
- `test_cors_regex_accepts_localhost_8099` — Regex matches `http://localhost:8099`
- `test_cors_regex_accepts_localhost_bare` — Regex matches `http://localhost` (no port)
- `test_cors_regex_accepts_chrome_extension` — Regex matches `chrome-extension://hpjkchbjidfdpinejelnnbmlgfoclgck`
- `test_cors_regex_rejects_https_localhost` — Regex does NOT match `https://localhost:5173`
- `test_cors_regex_rejects_remote_origin` — Regex does NOT match `https://evil.com`
- `test_cors_regex_rejects_http_example` — Regex does NOT match `http://example.com`

### Integration/E2E Tests
- Verify CORS headers on actual preflight requests to `POST /capture` with allowed and disallowed origins. Can be covered in a dedicated e2e test or folded into Story 6.2 API prefix tests.

## Files to Create/Modify
- `server/main.py` — Update `allow_origin_regex` in `CORSMiddleware` configuration (modify)
