---
id: "8.7"
epic: 8
title: "Analysis Edit"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: small
depends_on: ["6.2"]
---

# Story 8.7 — Analysis Edit

## User Story
As a GUI user, I want to edit the JD analysis before confirming it in Gate A so that I can correct the role level, adjust key requirements, or tune rubric weights without re-running the full analysis.

## Technical Context

New endpoint: `PATCH /api/v1/analysis/{application_id}`

This endpoint supports partial updates to an existing JD analysis. It is used by Gate A in the pipeline flow when the user reviews the analysis and wants to make adjustments before proceeding.

The analysis is stored in the `jd_analysis` table with the analysis payload serialized as JSON in the `analysis_json` column. The endpoint:

1. Loads the existing analysis row for the given `application_id`.
2. Deserializes `analysis_json` to a Python dict.
3. Merges the request body fields into the existing dict (shallow merge — provided keys overwrite, omitted keys are preserved).
4. Re-serializes to JSON and writes back to `analysis_json`.
5. Updates `updated_at` to the current timestamp.
6. Returns the full updated analysis.

Editable fields (all optional in the request body):
- `role_level` (str) — e.g., "senior", "staff", "principal"
- `key_requirements` (list[str]) — skills/requirements extracted from JD
- `nice_to_haves` (list[str]) — non-essential preferences
- `rubric_weights` (dict[str, float]) — weights for scoring dimensions
- `company_context` (str) — notes about the company
- `role_summary` (str) — summary of the role
- `keywords` (list[str]) — extracted keywords for matching

The endpoint must reject requests with no editable fields provided (empty body or body with only unknown keys). Returns 404 if no analysis exists for the given application.

All database access uses `_get_db_connection()` with try/finally cleanup. The update is wrapped in a transaction.

## Acceptance Criteria

### AC1: Partial update preserves unchanged fields
- **Given** an analysis for app-1 with `role_level="mid"`, `key_requirements=["Python", "SQL"]`, `company_context="Fintech startup"`
- **When** I call `PATCH /api/v1/analysis/app-1` with `{"role_level": "senior"}`
- **Then** the response is 200, `role_level` is `"senior"`, `key_requirements` is still `["Python", "SQL"]`, `company_context` is still `"Fintech startup"`

### AC2: Update multiple fields
- **Given** an analysis for app-2
- **When** I call `PATCH /api/v1/analysis/app-2` with `{"role_level": "senior", "key_requirements": ["Python", "distributed systems", "AWS"]}`
- **Then** both fields are updated and the response includes the merged analysis

### AC3: Update rubric weights
- **Given** an analysis for app-3 with `rubric_weights={"keyword": 0.3, "quantification": 0.2}`
- **When** I call `PATCH /api/v1/analysis/app-3` with `{"rubric_weights": {"keyword": 0.35, "quantification": 0.15}}`
- **Then** `rubric_weights` is replaced with the new values

### AC4: Nonexistent analysis
- **Given** no analysis exists for application id="nonexistent"
- **When** I call `PATCH /api/v1/analysis/nonexistent` with valid fields
- **Then** the response is 404 with a descriptive error message

### AC5: updated_at timestamp refreshed
- **Given** an analysis for app-4 with `updated_at="2026-02-20T10:00:00"`
- **When** I call `PATCH /api/v1/analysis/app-4` with `{"role_level": "staff"}`
- **Then** the returned `updated_at` is later than `"2026-02-20T10:00:00"`

### AC6: Invalid field types
- **Given** an analysis for app-5
- **When** I call `PATCH /api/v1/analysis/app-5` with `{"key_requirements": "not a list"}`
- **Then** the response is 422 (validation error)

### AC7: Empty body rejected
- **Given** an analysis for app-6
- **When** I call `PATCH /api/v1/analysis/app-6` with `{}`
- **Then** the response is 422 indicating no editable fields were provided

## Test Definition

### Unit Tests
- `test_analysis_edit_partial_preserves_unchanged` — Update one field; verify others unchanged
- `test_analysis_edit_multiple_fields` — Update two fields simultaneously; verify both applied
- `test_analysis_edit_rubric_weights` — Update rubric weights; verify replaced (not merged)
- `test_analysis_edit_not_found` — Patch nonexistent analysis; verify 404
- `test_analysis_edit_updated_at_refreshed` — Verify `updated_at` timestamp advances after edit
- `test_analysis_edit_invalid_type` — Send wrong type for a field; verify 422
- `test_analysis_edit_empty_body` — Send empty object; verify 422

### Integration/E2E Tests
- Playwright test: start server, create application and analysis via `POST /api/v1/capture` + `POST /api/v1/analyze`, then `PATCH /api/v1/analysis/{id}` and verify fields updated. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `PATCH /api/v1/analysis/{application_id}` handler with JSON merge logic (modify)
- `server/models.py` — Add `AnalysisEditRequest` Pydantic model with all optional fields (modify)
