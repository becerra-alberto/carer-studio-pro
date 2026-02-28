---
id: "5.2"
epic: 5
title: "Enrichment API E2E Tests"
status: done
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["5.1"]
---

# Story 5.2 — Enrichment API E2E Tests

## User Story
As a developer, I want end-to-end tests covering all enrichment and scoring API endpoints so that I can verify the HTTP surface works correctly against a real FastAPI server with a seeded database.

## Technical Context

Create `tests/e2e/test_enrichment_api.py` following the existing e2e test patterns:

- **Server lifecycle:** Use the existing `conftest.py` fixtures that spin up a FastAPI server subprocess and tear it down after the test module.
- **HTTP client:** Use the `requests` library, consistent with other e2e tests.
- **Database seeding:** Before each test (or once per module), seed the test database with atoms in various states:
  - Atoms with enrichment rows and score rows (fully processed)
  - Atoms with enrichment but no scores (partially processed)
  - Atoms with neither enrichment nor scores (pending)
  - At least one flagged atom (review_status or quality flag set)
- **LLM mocking for batch endpoints:** The batch enrich/score endpoints trigger background tasks that call the enrichment/scoring pipelines, which ultimately invoke `claude -p` through the intelligence provider layer. **Important:** Patching `subprocess.run` in the test process does NOT affect the server subprocess (they are separate processes). Instead, mock LLM calls by configuring the server subprocess to use a test-compatible provider via environment variables. Set `CAREER_SCORING_PROVIDER=claude_subprocess`, `CAREER_SCORING_MODEL=haiku`, and `CAREER_ENRICHMENT_PROVIDER=claude_subprocess`, `CAREER_ENRICHMENT_MODEL=haiku` in the server subprocess environment, then intercept at the subprocess level within the server process. The recommended approach is to set `CAREER_TEST_MODE=1` (or equivalent) which causes the server startup to register a MockProvider that returns pre-canned JSON responses instead of calling `claude -p`. This test fixture must be defined in `server/__init__.py` or `server/main.py` startup path and check for the env var.
- **Polling pattern:** For POST /atoms/enrich and POST /atoms/score, the test must poll `GET /tasks/{task_id}` until the task completes or a timeout is hit. Use a retry loop with a short sleep (e.g., 0.5s intervals, 30s max).

The test file should be self-contained: it seeds its own data, runs assertions, and cleans up. No dependency on user_docs or real career data.

## Acceptance Criteria

### AC1: Enriched atom retrieval
- **Given** the test database contains atom id=1 with an enrichment row
- **When** the test calls `GET /atoms/1/enrichment`
- **Then** the response status is 200 and the body contains `enrichment` with non-null enriched text, quality scores, and provider metadata

### AC2: Unenriched atom retrieval
- **Given** the test database contains atom id=2 with no enrichment row
- **When** the test calls `GET /atoms/2/enrichment`
- **Then** the response status is 200, `enrichment` is null, and the raw atom fields (text, type, review_status) are present

### AC3: Nonexistent atom enrichment
- **Given** no atom with id=9999 exists
- **When** the test calls `GET /atoms/9999/enrichment`
- **Then** the response status is 404

### AC4: Score vector retrieval
- **Given** the test database contains atom id=1 with a scores row
- **When** the test calls `GET /atoms/1/scores`
- **Then** the response status is 200 and the body contains a score vector with all expected dimensions

### AC5: Missing score vector
- **Given** the test database contains atom id=2 with no scores row
- **When** the test calls `GET /atoms/2/scores`
- **Then** the response status is 404

### AC6: Enrichment status summary accuracy
- **Given** the test database contains known counts of enriched, pending, and flagged atoms
- **When** the test calls `GET /atoms/enrichment/status`
- **Then** the response status is 200 and enriched_count, pending_count, and flagged_count match the seeded data

### AC7: Batch enrichment trigger and completion
- **Given** atoms exist that need enrichment and LLM calls are mocked
- **When** the test calls `POST /atoms/enrich`
- **Then** the response status is 202 with a task_id
- **And** polling `GET /tasks/{task_id}` eventually returns `status: completed` within timeout

### AC8: Batch scoring trigger and completion
- **Given** enriched atoms exist that need scoring and LLM calls are mocked
- **When** the test calls `POST /atoms/score`
- **Then** the response status is 202 with a task_id
- **And** polling `GET /tasks/{task_id}` eventually returns `status: completed` within timeout

### AC9: All tests pass from cold clone
- **Given** a fresh clone with dependencies installed
- **When** `npm run test:e2e` (or the pytest e2e runner) is executed
- **Then** all tests in `test_enrichment_api.py` pass without manual setup, real LLM calls, or access to user_docs

## Test Definition

### E2E Tests
All tests below are implemented in `tests/e2e/test_enrichment_api.py`:

1. `test_get_enrichment_with_data` — Seed enriched atom, GET enrichment, assert 200 with full enrichment payload
2. `test_get_enrichment_without_data` — Seed raw atom (no enrichment), GET enrichment, assert 200 with enrichment=null
3. `test_get_enrichment_nonexistent_atom` — GET enrichment for missing atom id, assert 404
4. `test_get_scores_with_data` — Seed scored atom, GET scores, assert 200 with score vector
5. `test_get_scores_without_data` — Seed atom without scores, GET scores, assert 404
6. `test_enrichment_status_counts` — Seed known atom distribution, GET status, assert counts match
7. `test_batch_enrich_creates_task` — POST /atoms/enrich, assert 202 with task_id, poll until completed
8. `test_batch_score_creates_task` — POST /atoms/score, assert 202 with task_id, poll until completed

### Database Seeding Strategy
- Use direct SQLite inserts into the test database (path from CAREER_DB_PATH env var)
- Insert into `atoms`, enrichment table, and scores table as needed per test
- Each test function or fixture ensures the required rows exist before making HTTP calls
- Cleanup is handled by test database teardown (temp database per test run)

## Files to Create/Modify
- `tests/e2e/test_enrichment_api.py` — all enrichment/scoring API e2e tests (create)
