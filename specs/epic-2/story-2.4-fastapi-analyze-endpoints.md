---
id: "2.4"
epic: 2
title: "FastAPI /analyze and /analysis Endpoints"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["2.1"]
batch: 3
---

# Story 2.4 --- FastAPI /analyze and /analysis Endpoints

## User Story
As a developer or extension user, I want to trigger JD analysis and retrieve analysis results via HTTP endpoints so that the Chrome extension or other clients can initiate analysis without the CLI.

## Technical Context

### POST /analyze Endpoint
Triggers JD analysis for a given `application_id`. Non-interactive -- always auto-confirms (equivalent to `--skip-hitl`). This is appropriate for API-driven workflows where no terminal is available.

Request body:
```json
{
  "application_id": "uuid-string"
}
```

Flow:
1. Validate request via Pydantic model (`AnalyzeRequest`).
2. Get DB connection.
3. Call `analyzer.analyze_jd(conn, application_id)`.
4. Auto-confirm the analysis (set `status = 'confirmed'`).
5. Return the full `application_analysis` record as the response.

Error handling:
- 404: `application_id` not found in `applications` table. Return `{"detail": "Application not found"}`.
- 409: `application_analysis` already exists for this `application_id`. Return `{"detail": "Analysis already exists. Use GET /analysis/{application_id} to retrieve it."}`.
- 500: LLM invocation or validation failure. Return `{"detail": "Analysis failed: {error_message}"}`.

### GET /analysis/{application_id} Endpoint
Retrieves the existing `application_analysis` record for the given application.

Response: Full analysis record as JSON, including all fields from the `application_analysis` table.

Error handling:
- 404: No analysis found for the application_id. Return `{"detail": "Analysis not found for application {application_id}"}`.

### Pydantic Models
Add to `server/models.py`:
- `AnalyzeRequest(BaseModel)`: `application_id: str` (required, min_length=1)
- `ApplicationAnalysisResponse(BaseModel)`: All fields from the `application_analysis` table: `application_id`, `must_haves`, `nice_to_haves`, `keywords`, `responsibilities`, `role_archetype`, `seniority_level`, `rubric`, `dealbreakers`, `analysis_version`, `status`, `created_at`, `updated_at`
- `ErrorResponse(BaseModel)`: `detail: str`

### Concurrency Note
The `/analyze` endpoint runs an LLM subprocess which may take 30-60 seconds. FastAPI's async support means other requests are not blocked, but this endpoint itself is synchronous in its LLM call. Consider adding a timeout or noting this in the response if it becomes an issue (Phase 2 scope does not require background task queues).

## Acceptance Criteria

### AC1: POST /analyze Returns Valid Analysis
- **Given** a captured application with a non-empty description exists in the DB
- **When** `POST /analyze` is called with that application_id
- **Then** the response has status 200, contains a valid `ApplicationAnalysisResponse` with `status = 'confirmed'`, and a matching record exists in the DB

### AC2: POST /analyze Returns 404 for Unknown Application
- **Given** no application exists with the provided ID
- **When** `POST /analyze` is called
- **Then** the response has status 404 with `{"detail": "Application not found"}`

### AC3: POST /analyze Returns 409 for Existing Analysis
- **Given** an `application_analysis` record already exists for the application_id
- **When** `POST /analyze` is called with the same application_id
- **Then** the response has status 409 with the conflict detail message

### AC4: GET /analysis/{application_id} Returns Existing Record
- **Given** a confirmed `application_analysis` record exists
- **When** `GET /analysis/{application_id}` is called
- **Then** the response has status 200 with the full analysis record

### AC5: GET /analysis/{application_id} Returns 404 When Missing
- **Given** no analysis exists for the application_id
- **When** `GET /analysis/{application_id}` is called
- **Then** the response has status 404

### AC6: POST /analyze Returns 500 on LLM Failure
- **Given** the `claude -p` subprocess fails
- **When** `POST /analyze` is called
- **Then** the response has status 500 with the error detail, and no analysis record is written to the DB

## Test Definition

### Unit Tests
- `test_post_analyze_valid`: Insert a fixture application. Mock `analyzer.analyze_jd` to return valid analysis. Call `POST /analyze`. Assert 200 response with `status = 'confirmed'`.
- `test_post_analyze_404`: Call `POST /analyze` with nonexistent application_id. Assert 404 response.
- `test_post_analyze_409_existing`: Insert application and analysis record. Call `POST /analyze`. Assert 409 response.
- `test_post_analyze_500_llm_failure`: Mock `analyzer.analyze_jd` to raise `LLMInvocationError`. Assert 500 response. Assert no `application_analysis` record in DB.
- `test_get_analysis_existing`: Insert application and analysis record. Call `GET /analysis/{id}`. Assert 200 with correct fields.
- `test_get_analysis_404`: Call `GET /analysis/{nonexistent-id}`. Assert 404.
- `test_analyze_request_model_validation`: Assert `AnalyzeRequest` rejects empty `application_id`.
- `test_analysis_response_model_fields`: Construct `ApplicationAnalysisResponse` from valid data. Assert all fields serialized correctly, rubric as dict.

## Files to Create/Modify
- `server/main.py` -- Add `POST /analyze` and `GET /analysis/{application_id}` route handlers (modify)
- `server/models.py` -- Add `AnalyzeRequest`, `ApplicationAnalysisResponse`, `ErrorResponse` Pydantic models (modify)
- `tests/unit/test_server.py` -- Add endpoint tests for /analyze and /analysis (modify)
