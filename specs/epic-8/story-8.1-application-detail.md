---
id: "8.1"
epic: 8
title: "Application Detail"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2"]
---

# Story 8.1 — Application Detail

## User Story
As a GUI developer, I want a single endpoint that returns a full application record with its analysis, runs, status history, and feedback so that the Application Detail view can render everything in one request without client-side joins.

## Technical Context

New endpoint: `GET /api/v1/applications/{id}`

This is the primary data source for the GUI's Application Detail view. It aggregates data from four tables (`applications`, `jd_analysis`, `runs`, `application_status_history`, `application_feedback`) into a single response, avoiding N+1 queries from the frontend.

The handler uses `_get_db_connection()` with try/finally cleanup. Each sub-query (analysis, runs, status_history, feedback) is a separate SQL statement to keep queries readable and independently testable.

Key implementation details:
- The `analysis` field is the full `jd_analysis` row as a JSON object, or `null` if no analysis exists. The `analysis_json` column stores the analysis as serialized JSON; it must be parsed with `json.loads()` before returning.
- The `runs` array includes a computed `has_outputs` boolean (true if any `run_outputs` row exists for that run) and `quality_passed` (from the run's quality gate result, null if not yet evaluated).
- `lint_score` must be explicitly cast to `float` before Pydantic serialization (Decision 3 — strict type stability). Use `float(row["lint_score"]) if row["lint_score"] is not None else None`.
- The `status_history` array is ordered by `changed_at` ascending.
- The `feedback` array is ordered by `created_at` descending (newest first).

Response shape:
```json
{
  "application_id": "uuid",
  "company": "Stripe",
  "job_title": "Senior Backend Engineer",
  "source_url": "https://...",
  "status": "drafted",
  "captured_at": "2026-02-20T...",
  "description": "...",
  "location": "San Francisco, CA",
  "work_arrangement": "hybrid",
  "employment_type": "full-time",
  "seniority_level": "senior",
  "analysis": { ... } | null,
  "runs": [
    {
      "run_id": "uuid",
      "status": "completed",
      "created_at": "...",
      "lint_score": 0.82,
      "quality_passed": true,
      "has_outputs": true
    }
  ],
  "status_history": [
    { "from_status": "captured", "to_status": "drafted", "changed_at": "...", "actor": "system", "notes": null }
  ],
  "feedback": [
    { "id": "uuid", "feedback_type": "rejection", "content": "...", "created_at": "..." }
  ]
}
```

Pydantic models needed: `ApplicationDetailRunSummary`, `StatusHistoryEntry`, `FeedbackEntry`, `ApplicationDetailResponse`.

## Acceptance Criteria

### AC1: Full application with analysis and runs
- **Given** an application with id="app-1" that has a JD analysis, two completed runs with lint scores, status history entries, and feedback records
- **When** I call `GET /api/v1/applications/app-1`
- **Then** the response is 200 with an `ApplicationDetailResponse` containing all fields populated, `analysis` as a non-null object, `runs` as a 2-element array, and `status_history` and `feedback` as non-empty arrays

### AC2: Application with no analysis
- **Given** an application with id="app-2" that has been captured but not analyzed (no `jd_analysis` row)
- **When** I call `GET /api/v1/applications/app-2`
- **Then** the response is 200 with `analysis: null`, and all other fields (company, job_title, etc.) populated from the `applications` table

### AC3: Application with no runs
- **Given** an application with id="app-3" that has an analysis but no runs
- **When** I call `GET /api/v1/applications/app-3`
- **Then** the response is 200 with `runs: []` (empty array), `analysis` populated

### AC4: Nonexistent application
- **Given** no application with id="nonexistent" exists
- **When** I call `GET /api/v1/applications/nonexistent`
- **Then** the response is 404 with a descriptive error message

### AC5: lint_score is float, not string (Decision 3)
- **Given** an application with a run whose `lint_score` column stores `0.82` as an integer-like value in SQLite
- **When** I call `GET /api/v1/applications/{id}`
- **Then** `runs[0].lint_score` in the JSON response is a float (`0.82`), verified with `isinstance(value, float)`

### AC6: Status history ordering
- **Given** an application with 3 status transitions (captured -> drafted -> applied)
- **When** I call `GET /api/v1/applications/{id}`
- **Then** `status_history` is ordered by `changed_at` ascending (oldest first)

### AC7: Feedback ordering
- **Given** an application with 2 feedback entries at different timestamps
- **When** I call `GET /api/v1/applications/{id}`
- **Then** `feedback` is ordered by `created_at` descending (newest first)

## Test Definition

### Unit Tests
- `test_application_detail_full_shape` — Create app with analysis, runs, status history, and feedback; verify all nested objects and their fields match the response schema
- `test_application_detail_no_analysis` — Create app without analysis row; verify `analysis` is `null` and other fields present
- `test_application_detail_no_runs` — Create app with analysis but no runs; verify `runs` is empty array
- `test_application_detail_not_found` — Request nonexistent app; verify 404 with error detail
- `test_application_detail_lint_score_is_float` — Insert run with integer-like lint_score; verify response field is `isinstance(float)`
- `test_application_detail_status_history_ordered` — Insert 3 status transitions; verify ascending `changed_at` order
- `test_application_detail_feedback_ordered` — Insert 2 feedback entries; verify descending `created_at` order

### Integration/E2E Tests
- Playwright test: start server, create application via `POST /api/v1/capture`, then `GET /api/v1/applications/{id}` and verify 200 with correct shape. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `GET /api/v1/applications/{id}` handler with aggregation queries (modify)
- `server/models.py` — Add `ApplicationDetailRunSummary`, `StatusHistoryEntry`, `FeedbackEntry`, `ApplicationDetailResponse` Pydantic models (modify)
