---
id: "12.9"
epic: 12
title: "GUI E2E Integration Tests"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: large
depends_on: ["11.5", "11.6", "12.8"]
---

# Story 12.9 — GUI E2E Integration Tests

## User Story
As a developer, I want a comprehensive Playwright E2E test suite that validates the entire GUI -- Dashboard, navigation, Pipeline flow, gate interactions, and PDF delivery -- against real FastAPI + Vite servers so that I can confidently ship GUI changes without regressions.

## Technical Context

This is the capstone testing story for the GUI. It validates all Epics 11-12 components working together against real servers. Tests run in Playwright with a dual-server fixture: FastAPI (backend) + Vite dev server (frontend).

### Dual-Server Fixture

The fixture starts both servers before tests and tears them down after:

```typescript
// fixtures/dual-server.ts
import { test as base } from '@playwright/test';

export const test = base.extend<{
  servers: { apiUrl: string; guiUrl: string };
}>({
  servers: [async ({}, use) => {
    // 1. Start FastAPI on port 18107 with CAREER_TEST_MODE=1
    //    CAREER_DB_PATH points to a temp SQLite file
    //    CAREER_TEST_MODE=1 activates MockIntelligenceProvider
    // 2. Wait for GET /api/v1/status to return 200
    // 3. Start Vite dev server on port 5173
    //    VITE_API_URL=http://localhost:18107
    // 4. Wait for Vite to be ready
    await use({ apiUrl: 'http://localhost:18107', guiUrl: 'http://localhost:5173' });
    // 5. Stop both servers
    // 6. Delete temp DB
  }, { scope: 'worker', auto: true }],
});
```

**Port assignments:**
- FastAPI: `18107` (dedicated test port, avoids conflict with dev server at 8099)
- Vite: `5173` (standard Vite dev port)

**Environment variables:**
- `CAREER_DB_PATH` -- temp file per worker, isolated between parallel runs
- `CAREER_TEST_MODE=1` -- activates `MockIntelligenceProvider` (from Phase 4.5 Module S) so no real LLM calls are made. The mock provider returns deterministic responses for scoring, enrichment, analysis, composition, and quality gate.
- `CAREER_SERVER_PORT=18107` -- non-default test port

### Data Seeding

Tests seed data via API calls at the start of each test (not via direct DB manipulation):

```typescript
async function seedApplication(apiUrl: string, data: Partial<CaptureRequest>): Promise<string> {
  const res = await fetch(`${apiUrl}/api/v1/capture`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      job_title: data.job_title ?? 'Senior Backend Engineer',
      company: data.company ?? 'Stripe',
      source_url: data.source_url ?? 'https://stripe.com/jobs/123',
      description: data.description ?? 'Build scalable payment systems...',
      ...data,
    }),
  });
  const json = await res.json();
  return json.application_id;
}
```

### MockIntelligenceProvider Behavior

With `CAREER_TEST_MODE=1`, the pipeline uses `MockIntelligenceProvider` which:
- Returns deterministic scores for atoms (predictable, reproducible values)
- Returns deterministic enrichments (adds "[enriched]" prefix to atom text)
- Returns deterministic analysis (fixed must-haves, nice-to-haves, keywords)
- Returns deterministic composition (template resume/cover letter HTML)
- Returns deterministic quality gate results (mix of passed and repaired bullets)
- Completes all stages without delay (generation completes in seconds)
- Does NOT make any `claude -p` subprocess calls

### Test Scenarios

All tests use `data-testid` selectors for reliability. Screenshots are captured on failure.

#### Dashboard Tests (`test_dashboard.spec.ts`)

**Scenario 1: Dashboard loads with real data**
1. Seed 3 applications via API
2. Navigate to `/`
3. Assert `data-testid="summary-cards"` contains: total = 3
4. Assert status breakdown bar renders
5. Assert needs attention section shows captured apps

**Scenario 2: Dashboard empty state**
1. Start with empty DB
2. Navigate to `/`
3. Assert empty state UI: "No applications yet" text visible
4. Assert all summary cards show 0

**Scenario 5: SSE real-time update**
1. Navigate to `/`
2. Capture initial application count from summary cards
3. `POST /api/v1/capture` a new application
4. Wait for summary card to update (without page refresh)
5. Assert application count incremented by 1

#### Navigation Tests (`test_navigation.spec.ts`)

**Scenario 3: Sidebar navigation**
1. Navigate to `/`
2. Click each sidebar tab: Dashboard, Pipeline, Atoms, Quality Lab, Settings
3. Assert correct view renders for each (verify data-testid of each view's container)

**Scenario 4: Sidebar health indicator**
1. Navigate to `/`
2. Assert green dot visible in sidebar (`data-testid="server-status"` with "online" state)

**Scenario 6: Keyboard shortcuts**
1. Navigate to `/`
2. Press `Cmd+2`
3. Assert Pipeline view renders

#### Pipeline Tests (`test_pipeline.spec.ts`)

**Scenario 7: Application list**
1. Seed 3 applications
2. Navigate to `/pipeline`
3. Assert 3 items in `data-testid="application-list"`
4. Assert each item shows company name and status badge

**Scenario 8: Application selection**
1. Seed 1 application
2. Navigate to `/pipeline`
3. Click the application row
4. Assert `data-testid="application-detail-header"` renders with correct company and title

**Scenario 9: Full generate flow (Gate B + Gate C)**
1. Seed 1 application with description
2. Navigate to `/pipeline/{id}`
3. Click `data-testid="generate-button"`
4. Assert `data-testid="pipeline-progress"` appears
5. Wait for `data-testid="stage-status-gate_b"` to show `gate_waiting`
6. Assert `data-testid="gate-b-atom-selection"` renders
7. Assert `data-testid="atom-selection-table"` has rows
8. Click `data-testid="gate-b-confirm"`
9. Wait for `data-testid="stage-status-gate_c"` to show `gate_waiting`
10. Assert `data-testid="gate-c-generation-review"` renders
11. Assert `data-testid="lint-dashboard"` shows metrics
12. Click `data-testid="gate-c-approve"`
13. Wait for completion (toast or download button)
14. Assert `data-testid="gate-c-download"` is visible

**Scenario 10: Gate B atom toggle**
1. Seed and generate to Gate B (same as scenario 9 steps 1-6)
2. Read initial `data-testid="coverage-percentage"` value
3. Uncheck `data-testid="atom-checkbox-{first_atom_id}"`
4. Assert coverage percentage changed
5. Re-check the atom
6. Assert coverage reverts to original

**Scenario 11: Gate C repair display**
1. Seed and generate to Gate C (same as scenario 9 steps 1-9)
2. Assert `data-testid="gate-c-generation-review"` renders
3. Look for `data-testid^="repaired-badge"` elements
4. If repaired bullets exist: expand one, assert `data-testid^="repaired-diff"` shows before/after
5. Click `data-testid^="use-original"`, assert button changes to "Use Repair"

**Scenario 12: PDF download**
1. Complete full flow (scenario 9)
2. Assert `data-testid="gate-c-download"` links present
3. Click download link
4. Assert response has `Content-Type: application/pdf`

**Scenario 13: Run history**
1. Complete two generation runs for the same application
2. Expand `data-testid="run-history"`
3. Assert 2 rows in run history (first run + second run, excluding the just-completed)
4. Verify lint scores and quality status displayed

**Scenario 14: Compare drafts**
1. After scenario 13, check 2 completed runs
2. Click `data-testid="compare-drafts-button"`
3. Assert `data-testid="draft-comparison"` renders with two panes
4. Assert each pane has an iframe with content

### Playwright Configuration

```typescript
// playwright.config.ts
import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  timeout: 120_000,  // 2 minutes per test (generation can take time even with mock)
  retries: 1,
  workers: 1,  // Sequential — shared server instances
  use: {
    baseURL: 'http://localhost:5173',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'gui-e2e',
      testMatch: '**/*.spec.ts',
    },
  ],
});
```

Key config choices:
- `workers: 1` -- tests share the same server instances; parallel execution would require per-worker DB isolation
- `timeout: 120_000` -- generous timeout for full pipeline flow with MockProvider
- Screenshots and traces captured on failure for debugging
- `retries: 1` -- single retry for flaky SSE timing

### data-testid Selector Strategy

All tests use `data-testid` selectors exclusively. No CSS class selectors, no text selectors (except for asserting content). This decouples tests from visual design changes.

Pattern:
```typescript
await page.getByTestId('generate-button').click();
await page.getByTestId('pipeline-progress').waitFor({ state: 'visible' });
await expect(page.getByTestId('stage-status-gate_b')).toHaveAttribute('data-state', 'gate_waiting');
```

### Visual Validation

For critical rendering assertions (lint dashboard layout, gate B table), tests capture screenshots and compare against baselines using Playwright's `toHaveScreenshot()`. This is opt-in per test case, not universal.

## Acceptance Criteria

### AC1: Dual-server fixture starts both servers
- **Given** the test suite starts
- **When** the fixture initializes
- **Then** FastAPI is accessible at port 18107 and Vite at port 5173

### AC2: Test isolation via temp DB
- **Given** each test worker
- **When** it runs
- **Then** it uses an isolated temp SQLite database that is deleted after tests

### AC3: Dashboard tests pass
- **Given** the Dashboard test suite
- **When** all scenarios (1, 2, 5) run
- **Then** all assertions pass

### AC4: Navigation tests pass
- **Given** the Navigation test suite
- **When** all scenarios (3, 4, 6) run
- **Then** all assertions pass

### AC5: Pipeline full flow test passes
- **Given** the Pipeline test suite
- **When** scenario 9 (full generate flow) runs
- **Then** the pipeline completes through Gate B and Gate C to PDF delivery

### AC6: Gate B interaction tests pass
- **Given** Gate B is rendered in a test
- **When** atom toggle (scenario 10) is performed
- **Then** coverage indicator updates correctly

### AC7: Gate C repair display tests pass
- **Given** Gate C is rendered in a test
- **When** repair display (scenario 11) is checked
- **Then** repaired bullets show badge and diff

### AC8: PDF download test passes
- **Given** a completed run
- **When** scenario 12 runs
- **Then** PDF download returns correct content type

### AC9: Run history and comparison tests pass
- **Given** multiple completed runs
- **When** scenarios 13-14 run
- **Then** run history renders and draft comparison works

### AC10: No real LLM calls during tests
- **Given** `CAREER_TEST_MODE=1` is set
- **When** the full test suite runs
- **Then** zero `claude -p` subprocess calls are made (MockIntelligenceProvider handles all)

## Test Definition

### Unit Tests
- N/A -- this story IS the test suite.

### Integration/E2E Tests
- `test_dashboard.spec.ts` -- Scenarios 1, 2, 5 (Dashboard populated, empty, SSE update)
- `test_navigation.spec.ts` -- Scenarios 3, 4, 6 (Sidebar navigation, health indicator, keyboard shortcuts)
- `test_pipeline.spec.ts` -- Scenarios 7-14 (Application list, selection, generate flow, gate interactions, PDF download, run history, draft comparison)

## Files to Create/Modify
- `tests/e2e/gui/playwright.config.ts` -- Playwright configuration for GUI E2E tests (create)
- `tests/e2e/gui/fixtures/dual-server.ts` -- Worker-scoped fixture that starts FastAPI + Vite, manages temp DB (create)
- `tests/e2e/gui/fixtures/seed-helpers.ts` -- Helper functions for seeding test data via API (create)
- `tests/e2e/gui/test_dashboard.spec.ts` -- Dashboard E2E tests: populated, empty state, SSE real-time update (create)
- `tests/e2e/gui/test_navigation.spec.ts` -- Navigation E2E tests: sidebar tabs, health indicator, keyboard shortcuts (create)
- `tests/e2e/gui/test_pipeline.spec.ts` -- Pipeline E2E tests: application list, selection, full flow, gate interactions, PDF download, run history, compare drafts (create)
