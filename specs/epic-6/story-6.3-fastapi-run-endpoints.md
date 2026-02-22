---
id: "6.3"
epic: 6
title: "FastAPI Run Management Endpoints"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["3.3", "1.2"]
batch: 5
---

# Story 6.3 --- FastAPI Run Management Endpoints

## User Story
As a developer integrating with the pipeline via HTTP, I want REST endpoints to list runs, retrieve run details, and abort in-progress runs so that the Chrome extension or any HTTP client can display run status and manage the generation lifecycle without CLI access.

## Technical Context

### New Endpoints

Add three endpoints to `server/main.py`:

#### `GET /runs`

Query parameters:
- `status` (optional): Filter by run status. Must be one of: `in_progress`, `success`, `failed`, `aborted`. Returns 422 if invalid.
- `application_id` (optional): Filter by application UUID.
- `limit` (optional, default 20, max 100): Maximum number of results.

Response: `RunListResponse` containing a list of `RunSummary` objects.

SQL: Query `runs` joined with `applications` (for company and role_title). Order by `started_at DESC`. Apply WHERE clauses for non-None filters.

```json
{
  "runs": [
    {
      "run_id": "uuid",
      "application_id": "uuid",
      "company": "Acme Corp",
      "role_title": "Senior Engineer",
      "status": "success",
      "started_at": "2026-02-22T14:30:00Z",
      "ended_at": "2026-02-22T14:32:15Z"
    }
  ],
  "total": 1
}
```

#### `GET /runs/{run_id}`

Path parameter: `run_id` (UUID string).

Response: `RunDetailResponse` with full run information including selection, outputs, and timing.

If the run does not exist, return 404 with `{"detail": "Run not found"}`.

```json
{
  "run_id": "uuid",
  "application_id": "uuid",
  "company": "Acme Corp",
  "role_title": "Senior Engineer",
  "status": "success",
  "started_at": "2026-02-22T14:30:00Z",
  "ended_at": "2026-02-22T14:32:15Z",
  "pipeline_version": "abc123",
  "template_versions": {},
  "prompt_versions": {},
  "model_versions": {},
  "failure_reason": null,
  "hitl_overrides": {},
  "timing_breakdown": {},
  "selection": [
    {
      "atom_id": "uuid",
      "rank_score": 0.94,
      "rank_position": 1,
      "reason_codes": [],
      "keywords_covered": []
    }
  ],
  "outputs": {
    "resume_pdf_path": "/path/to/resume.pdf",
    "cover_letter_pdf_path": "/path/to/cover_letter.pdf",
    "delivery_directory": "/path/to/dir"
  }
}
```

#### `POST /runs/{run_id}/abort`

Path parameter: `run_id` (UUID string).

Behavior:
1. Look up the run. If not found, return 404 with `{"detail": "Run not found"}`.
2. If `status` is not `in_progress`, return 409 with `{"detail": "Run is not in progress (current status: {status})"}`.
3. Update `runs.status = 'aborted'` and `runs.ended_at = now()`.
4. Return 200 with `{"run_id": "uuid", "status": "aborted"}`.

### Pydantic Models

Add to `server/models.py`:

```python
class RunSummary(BaseModel):
    run_id: str
    application_id: str
    company: str
    role_title: str
    status: str
    started_at: str
    ended_at: Optional[str] = None

class RunListResponse(BaseModel):
    runs: list[RunSummary]
    total: int

class RunSelectionItem(BaseModel):
    atom_id: str
    rank_score: float
    rank_position: int
    reason_codes: list[str]
    keywords_covered: list[str]

class RunOutputs(BaseModel):
    resume_json: Optional[str] = None
    cover_letter_json: Optional[str] = None
    lint_report_json: Optional[str] = None
    resume_pdf_path: Optional[str] = None
    cover_letter_pdf_path: Optional[str] = None
    delivery_directory: Optional[str] = None

class RunDetailResponse(BaseModel):
    run_id: str
    application_id: str
    company: str
    role_title: str
    status: str
    started_at: str
    ended_at: Optional[str] = None
    pipeline_version: str
    template_versions: dict = {}
    prompt_versions: dict = {}
    model_versions: dict = {}
    failure_reason: Optional[str] = None
    hitl_overrides: dict = {}
    timing_breakdown: dict = {}
    selection: list[RunSelectionItem] = []
    outputs: Optional[RunOutputs] = None

class RunAbortResponse(BaseModel):
    run_id: str
    status: str
```

### Database Queries

All queries use the existing `_get_db_connection()` helper. JSON columns (`template_versions`, `prompt_versions`, `model_versions`, `hitl_overrides`, `timing_breakdown`, `reason_codes`, `keywords_covered`) are stored as TEXT in SQLite and must be parsed with `json.loads()` before returning in the response.

The `applications` table uses `job_title` as the column name (from Phase 1 migration 003), not `role_title`. The response model maps `job_title` to `role_title` for API consistency with the PRD.

## Acceptance Criteria

### AC1: GET /runs Returns List with Filters
- **Given** 3 runs exist in the database with different statuses
- **When** `GET /runs?status=success` is called
- **Then** the response is 200 with a `RunListResponse` containing only the successful run(s), and `total` reflects the filtered count

### AC2: GET /runs Default Limit Applied
- **Given** 30 runs exist in the database
- **When** `GET /runs` is called without a limit parameter
- **Then** the response contains at most 20 runs (the default limit)

### AC3: GET /runs Empty Result
- **Given** no runs exist or no runs match the filter
- **When** `GET /runs` is called
- **Then** the response is 200 with `{"runs": [], "total": 0}`

### AC4: GET /runs/{run_id} Returns Full Detail
- **Given** a completed run with selection and outputs exists
- **When** `GET /runs/{run_id}` is called
- **Then** the response is 200 with all run fields populated, `selection` list contains the atom selections, and `outputs` contains file paths

### AC5: GET /runs/{run_id} Returns 404 for Unknown Run
- **Given** no run with the given ID exists
- **When** `GET /runs/{run_id}` is called
- **Then** the response is 404 with `{"detail": "Run not found"}`

### AC6: POST /runs/{run_id}/abort Succeeds for In-Progress Run
- **Given** a run with `status = 'in_progress'` exists
- **When** `POST /runs/{run_id}/abort` is called
- **Then** the response is 200 with `status = 'aborted'`, and the database record is updated to `status = 'aborted'` with `ended_at` set

### AC7: POST /runs/{run_id}/abort Returns 409 for Non-In-Progress Run
- **Given** a run with `status = 'success'` exists
- **When** `POST /runs/{run_id}/abort` is called
- **Then** the response is 409 with detail message including the current status

### AC8: POST /runs/{run_id}/abort Returns 404 for Unknown Run
- **Given** no run with the given ID exists
- **When** `POST /runs/{run_id}/abort` is called
- **Then** the response is 404 with `{"detail": "Run not found"}`

### AC9: All Responses Match Pydantic Schemas
- **Given** any of the three endpoints
- **When** a response is returned
- **Then** it validates against its declared Pydantic response model without errors

### AC10: JSON Columns Properly Deserialized
- **Given** a run with `timing_breakdown` stored as JSON text in SQLite
- **When** `GET /runs/{run_id}` is called
- **Then** `timing_breakdown` is returned as a JSON object in the response (not a string)

## Test Definition

### Unit Tests
- `test_get_runs_returns_list`: Insert 3 runs via fixture. Call GET /runs. Assert 200, 3 items in runs array, total=3.
- `test_get_runs_filter_status`: Insert runs with mixed statuses. Call GET /runs?status=failed. Assert only failed runs returned.
- `test_get_runs_filter_application_id`: Insert runs for 2 applications. Call GET /runs?application_id=<uuid>. Assert only matching runs.
- `test_get_runs_limit`: Insert 5 runs. Call GET /runs?limit=2. Assert exactly 2 runs returned.
- `test_get_runs_max_limit_enforced`: Call GET /runs?limit=200. Assert at most 100 runs returned (capped).
- `test_get_runs_empty`: Empty runs table. Assert 200, runs=[], total=0.
- `test_get_runs_ordered_by_started_at_desc`: Insert runs with different timestamps. Assert first run in response has the latest started_at.
- `test_get_run_detail_full`: Insert complete run with selection and outputs. Call GET /runs/{run_id}. Assert all fields present, selection list populated, outputs populated.
- `test_get_run_detail_404`: Call GET /runs/nonexistent-uuid. Assert 404.
- `test_get_run_detail_json_columns_parsed`: Insert run with JSON string in timing_breakdown column. Assert response timing_breakdown is a dict, not a string.
- `test_get_run_detail_failed_includes_reason`: Insert failed run with failure_reason. Assert failure_reason in response.
- `test_abort_run_success`: Insert in_progress run. Call POST /runs/{run_id}/abort. Assert 200, status=aborted. Query DB to verify status and ended_at updated.
- `test_abort_run_not_in_progress`: Insert success run. Call POST /runs/{run_id}/abort. Assert 409.
- `test_abort_run_404`: Call POST /runs/nonexistent-uuid/abort. Assert 404.
- `test_response_models_validate`: For each endpoint, validate the raw JSON response against the corresponding Pydantic model. Assert no validation errors.

## Files to Create/Modify
- `server/main.py` --- Add GET /runs, GET /runs/{run_id}, POST /runs/{run_id}/abort endpoints (modify)
- `server/models.py` --- Add RunSummary, RunListResponse, RunSelectionItem, RunOutputs, RunDetailResponse, RunAbortResponse Pydantic models (modify)
- `tests/unit/test_server.py` --- Unit tests for all three endpoints with fixture data (modify)
