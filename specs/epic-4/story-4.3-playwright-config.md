---
id: "4.3"
epic: 4
title: "Create Playwright Test Configuration with Server Subprocess Lifecycle"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.2", "2.1"]
---

# Story 4.3 — Create Playwright Test Configuration with Server Subprocess Lifecycle

## User Story
As a developer, I want a Playwright test configuration that automatically starts the FastAPI server before tests and tears it down after so that e2e tests are self-contained and runnable from a cold clone without manual server management.

## Technical Context
Playwright e2e tests need a running FastAPI server and a loaded Chrome extension. This story creates the lifecycle infrastructure:

**Global setup** (`tests/e2e/global-setup.ts`): Before any test runs, the setup script:
1. Creates a temp SQLite database file in `os.tmpdir()`.
2. Spawns the FastAPI server as a child process (`python -m server.main`) with environment variables: `CARER_DB_PATH` pointing to the temp DB, `CARER_SERVER_PORT` set to a test-specific port (e.g., 18099 to avoid conflicts with a running dev server).
3. Polls `GET http://localhost:{port}/status` with exponential backoff until it returns HTTP 200 (max 15 seconds).
4. Stores the server process PID and temp DB path in a shared state file (`tests/e2e/.test-state.json`) for teardown to read.

**Global teardown** (`tests/e2e/global-teardown.ts`): After all tests complete:
1. Reads the PID from `.test-state.json`.
2. Sends SIGTERM to the server process and waits for exit (max 5 seconds, then SIGKILL).
3. Deletes the temp SQLite database file.
4. Removes the `.test-state.json` state file.

**Playwright config** (`tests/e2e/playwright.config.ts`):
- Uses Chromium with the extension loaded as an unpacked extension from `extension/dist/`.
- Headless by default. Headed mode via `--headed` flag or `HEADED=1` env var.
- Sets `globalSetup` and `globalTeardown` paths.
- Configures base URL to `http://localhost:{test_port}`.
- Sets reasonable timeouts (30s per test, 60s global).
- Single worker to avoid port conflicts.

**Root package.json**: Contains the `test:e2e` script that runs `npx playwright test --config tests/e2e/playwright.config.ts`. Also includes Playwright as a devDependency.

## Acceptance Criteria

### AC1: Global Setup Starts Server and Waits for Health
- **Given** no server is running on the test port
- **When** Playwright's global setup executes
- **Then** a FastAPI server process is spawned on port 18099 (or configured test port) with a temp SQLite database, and the setup waits until `GET /status` returns HTTP 200 before allowing tests to proceed

### AC2: Global Teardown Kills Server and Cleans Up
- **Given** the server is running from global setup
- **When** Playwright's global teardown executes
- **Then** the server process receives SIGTERM and exits, the temp SQLite database file is deleted, and no orphaned processes remain

### AC3: Extension Loads as Unpacked in Chromium
- **Given** the Playwright config specifies the extension path
- **When** a Chromium browser context is created for a test
- **Then** the Chrome extension is loaded from `extension/dist/` and its popup is accessible

### AC4: Headless and Headed Modes Work
- **Given** the Playwright config defaults to headless mode
- **When** running `npm run test:e2e`
- **Then** tests run headless without a visible browser window
- **When** running `HEADED=1 npm run test:e2e`
- **Then** tests run with a visible browser window for debugging

### AC5: Test Script Runnable from Project Root
- **Given** `package.json` exists at the project root with the `test:e2e` script
- **When** running `npm run test:e2e` from the project root
- **Then** Playwright executes with the correct config path and all e2e tests are discovered and run

## Test Definition

### Unit Tests
- Not applicable — this story is infrastructure configuration. Validation is performed by the e2e tests in Stories 6.1 and 6.2 successfully running.

### Integration/E2E Tests (if applicable)
- `test_server_starts_on_test_port`: Global setup completes without timeout; `GET /status` returns 200 on the test port.
- `test_server_stops_on_teardown`: After teardown, `GET /status` on the test port returns connection refused.
- `test_temp_db_created_and_cleaned`: After setup, the temp DB file exists; after teardown, it does not.
- `test_extension_loaded`: A Playwright test can access `chrome.runtime.id` from the extension context.

## Files to Create/Modify
- `tests/e2e/playwright.config.ts` — Playwright configuration: Chromium with extension, headless default, global setup/teardown paths, base URL, timeouts, single worker (create)
- `tests/e2e/global-setup.ts` — Server subprocess lifecycle: create temp DB, spawn FastAPI, poll /status until healthy, write state file (create)
- `tests/e2e/global-teardown.ts` — Server cleanup: read state file, kill server process, delete temp DB and state file (create)
- `package.json` — Root-level package.json with `test:e2e` script, Playwright devDependency, and project metadata (create)
